from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    Candidate,
    Mark,
    MarkStatus,
    MixSet,
    SetTracklistCue,
    Track,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

TAB_SCHEMAS: dict[str, tuple[str, ...]] = {
    "Sets": MixSet.HEADERS,
    "Marks": Mark.HEADERS,
    "Candidates": Candidate.HEADERS,
    "Tracks": Track.HEADERS,
    "SetTracklists": SetTracklistCue.HEADERS,
}


def load_or_login_google_credentials(cfg: AppConfig, interactive: bool = False) -> Credentials | None:
    """Load cached OAuth credentials, refresh if expired, or run loopback login when interactive."""
    creds: Credentials | None = None
    if cfg.token_path.exists():
        creds = Credentials.from_authorized_user_file(str(cfg.token_path), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        cfg.token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    if not interactive:
        return None

    secrets_path = cfg.resolved_client_secrets_file
    if not secrets_path.exists():
        raise FileNotFoundError(
            f"OAuth client secret file not found at {secrets_path}. "
            "Download a Desktop App OAuth JSON from Google Cloud Console."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=180)
    cfg.token_path.write_text(creds.to_json(), encoding="utf-8")
    cfg.token_path.chmod(0o600)
    return creds


def get_authenticated_email(creds: Credentials) -> str:
    """Read authenticated Google user email via Drive about endpoint (uses drive.file scope)."""
    try:
        drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        about = drive.about().get(fields="user(emailAddress,displayName)").execute()
        return str(about.get("user", {}).get("emailAddress") or "")
    except Exception:
        return ""


class OAuthFlowManager:
    """Manages non-blocking in-app browser OAuth 2.0 PKCE login for Desktop clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._attempt_id: int = 0
        self.state: str = "idle"  # idle | pending_browser | authenticated | error
        self.error: str = ""

    def start_login(self, cfg: AppConfig) -> str:
        with self._lock:
            secrets_path = cfg.resolved_client_secrets_file
            if not secrets_path.exists():
                self.state = "error"
                self.error = (
                    f"OAuth client_secret.json not found at {secrets_path}. "
                    "Pick or paste your Desktop OAuth JSON in Settings first."
                )
                return self.state
            self._attempt_id += 1
            attempt_id = self._attempt_id
            self.state = "pending_browser"
            self.error = ""

        def _worker() -> None:
            try:
                load_or_login_google_credentials(cfg, interactive=True)
                with self._lock:
                    if attempt_id == self._attempt_id:
                        self.state = "authenticated"
                        self.error = ""
            except Exception as exc:
                with self._lock:
                    if attempt_id == self._attempt_id:
                        self.state = "error"
                        self.error = str(exc)

        threading.Thread(target=_worker, daemon=True).start()
        return self.state

    def reset(self) -> None:
        with self._lock:
            self._attempt_id += 1
            self.state = "idle"
            self.error = ""


class GoogleSheetsSync:
    """Two-way batched sync between local SQLite and the 5-tab Google Sheets workbook."""

    def __init__(self, cfg: AppConfig, creds: Credentials) -> None:
        self.cfg = cfg
        self.sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
        self.drive = build("drive", "v3", credentials=creds, cache_discovery=False)

    def ensure_workbook_and_drive_folder(self) -> tuple[str, str]:
        """Create/verify the 5-tab spreadsheet and Drive Mix-ID/snippets folder."""
        spreadsheet_id = self.cfg.google.spreadsheet_id
        if not spreadsheet_id:
            created = (
                self.sheets.spreadsheets()
                .create(
                    body={
                        "properties": {"title": "Mix-ID Database"},
                        "sheets": [{"properties": {"title": name}} for name in TAB_SCHEMAS],
                    }
                )
                .execute()
            )
            spreadsheet_id = created["spreadsheetId"]
            self.cfg.google.spreadsheet_id = spreadsheet_id
            logger.info("Created Google Sheet workbook: %s", spreadsheet_id)

        meta = self.sheets.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        existing_tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
        missing_tabs = [t for t in TAB_SCHEMAS if t not in existing_tabs]
        if missing_tabs:
            self.sheets.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={
                    "requests": [
                        {"addSheet": {"properties": {"title": title}}} for title in missing_tabs
                    ]
                },
            ).execute()

        # Ensure header rows exist
        header_updates = [
            {"range": f"{tab}!A1", "values": [list(headers)]}
            for tab, headers in TAB_SCHEMAS.items()
        ]
        self.sheets.spreadsheets().values().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"valueInputOption": "RAW", "data": header_updates},
        ).execute()

        folder_id = self.cfg.google.drive_snippets_folder_id
        if not folder_id:
            resp = (
                self.drive.files()
                .create(
                    body={
                        "name": "Mix-ID-Snippets",
                        "mimeType": "application/vnd.google-apps.folder",
                    },
                    fields="id",
                )
                .execute()
            )
            folder_id = resp["id"]
            self.cfg.google.drive_snippets_folder_id = folder_id
        return spreadsheet_id, folder_id

    def sync_all(self, db: MixDatabase) -> dict[str, int]:
        """Pull remote rows (LWW merge) and push current local state in batched API calls."""
        spreadsheet_id, _ = self.ensure_workbook_and_drive_folder()

        ranges = [f"{tab}!A2:Z" for tab in TAB_SCHEMAS]
        resp = (
            self.sheets.spreadsheets()
            .values()
            .batchGet(spreadsheetId=spreadsheet_id, ranges=ranges)
            .execute()
        )
        value_ranges = resp.get("valueRanges", [])
        pulled = {"sets": 0, "marks": 0, "tracks": 0}

        for tab_name, vr in zip(TAB_SCHEMAS, value_ranges, strict=False):
            rows = vr.get("values", [])
            if tab_name == "Sets":
                for r in rows:
                    if r and r[0]:
                        db.merge_remote_set(MixSet.from_sheet_row(r))
                        pulled["sets"] += 1
            elif tab_name == "Marks":
                for r in rows:
                    if r and r[0]:
                        db.merge_remote_mark(Mark.from_sheet_row(r))
                        pulled["marks"] += 1
            elif tab_name == "Tracks":
                for r in rows:
                    if r and r[0]:
                        db.merge_remote_track(Track.from_sheet_row(r))
                        pulled["tracks"] += 1

        # Push full consistent snapshots per tab in one batchUpdate + clear tail
        sets_rows = [s.to_sheet_row() for s in db.list_sets()]
        marks_rows = [m.to_sheet_row() for m in db.list_marks()]
        tracks_rows = [t.to_sheet_row() for t in db.list_tracks()]

        cands_raw = db.conn.execute("SELECT * FROM candidates ORDER BY created_at ASC").fetchall()
        cand_rows = [
            Candidate(
                candidate_id=r["candidate_id"],
                mark_id=r["mark_id"],
                rank=r["rank"],
                confidence=r["confidence"],
                stage_source=r["stage_source"],
                raw_credit=r["raw_credit"],
                artist=r["artist"],
                title=r["title"],
                mix_name=r["mix_name"],
                track_kind=r["track_kind"],
                mashup_parts=[],
                preview_url=r["preview_url"],
                preview_provider=r["preview_provider"],
                external_url=r["external_url"],
                evidence_text=r["evidence_text"],
                created_at=r["created_at"],
            ).to_sheet_row()
            for r in cands_raw
        ]

        cues_raw = db.conn.execute(
            "SELECT * FROM set_tracklists ORDER BY set_id ASC, cue_index ASC"
        ).fetchall()
        cue_rows = [
            SetTracklistCue(
                set_id=r["set_id"],
                cue_index=r["cue_index"],
                cue_start_sec=r["cue_start_sec"],
                cue_end_sec=r["cue_end_sec"],
                raw_entry=r["raw_entry"],
                parsed_artist=r["parsed_artist"],
                parsed_title=r["parsed_title"],
                track_kind=r["track_kind"],
                is_overlay_w=bool(r["is_overlay_w"]),
                source_url=r["source_url"],
            ).to_sheet_row()
            for r in cues_raw
        ]

        payload: dict[str, list[list[Any]]] = {
            "Sets": [list(MixSet.HEADERS), *sets_rows],
            "Marks": [list(Mark.HEADERS), *marks_rows],
            "Candidates": [list(Candidate.HEADERS), *cand_rows],
            "Tracks": [list(Track.HEADERS), *tracks_rows],
            "SetTracklists": [list(SetTracklistCue.HEADERS), *cue_rows],
        }
        self.sheets.spreadsheets().values().batchClear(
            spreadsheetId=spreadsheet_id,
            body={"ranges": [f"{tab}!A1:Z" for tab in TAB_SCHEMAS]},
        ).execute()
        self.sheets.spreadsheets().values().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={
                "valueInputOption": "RAW",
                "data": [{"range": f"{tab}!A1", "values": rows} for tab, rows in payload.items()],
            },
        ).execute()

        db.mark_all_clean()
        return {
            "pulled_sets": pulled["sets"],
            "pulled_marks": pulled["marks"],
            "pulled_tracks": pulled["tracks"],
            "pushed_sets": len(sets_rows),
            "pushed_marks": len(marks_rows),
            "pushed_tracks": len(tracks_rows),
        }

    def upload_opus_snippet(self, opus_path: Path, mark_id: str) -> str:
        """Upload a tiny ~160KB Opus snippet to Google Drive for Android cellular A/B playback."""
        _, folder_id = self.ensure_workbook_and_drive_folder()
        media = MediaFileUpload(str(opus_path), mimetype="audio/ogg", resumable=False)
        created = (
            self.drive.files()
            .create(
                body={"name": f"{mark_id}.opus", "parents": [folder_id]},
                media_body=media,
                fields="id",
            )
            .execute()
        )
        return str(created["id"])

    def download_opus_snippet(self, drive_file_id: str) -> bytes:
        """Download a cached ~160KB Opus snippet from Google Drive for remote A/B playback."""
        if not drive_file_id:
            return b""
        data = self.drive.files().get_media(fileId=drive_file_id).execute()
        return bytes(data) if data else b""

    def delete_opus_snippet(self, drive_file_id: str) -> None:
        if not drive_file_id:
            return
        self.drive.files().delete(fileId=drive_file_id).execute()


def sync_with_snippet_upload(
    cfg: AppConfig, db: MixDatabase, creds: Credentials
) -> dict[str, int]:
    """Two-way Sheets sync plus Drive snippet upload/prune for cellular A/B playback.

    Shared by the CLI (`mix-id sync`) and the HTTP `/sync` endpoint so they behave identically.
    """
    syncer = GoogleSheetsSync(cfg, creds)
    uploaded = 0
    pruned = 0

    if cfg.google.upload_drive_snippets:
        for status in (MarkStatus.NEEDS_REVIEW, MarkStatus.AI_QUEUED):
            for mark in db.list_marks(status=status):
                opus_path = cfg.snippets_dir / f"{mark.mark_id}.opus"
                if mark.snippet_drive_id or not opus_path.exists():
                    continue
                try:
                    file_id = syncer.upload_opus_snippet(opus_path, mark.mark_id)
                    db.upsert_mark(
                        mark.model_copy(
                            update={"snippet_drive_id": file_id, "updated_at": utc_now_iso()}
                        )
                    )
                    uploaded += 1
                except Exception as exc:  # noqa: BLE001 - one failed upload must not abort sync
                    logger.warning("Drive snippet upload failed for %s: %s", mark.mark_id, exc)

        # Confirmed marks no longer need cloud audio; prune to keep Drive usage negligible.
        for status in (MarkStatus.CONFIRMED, MarkStatus.MASHUP_CONFIRMED):
            for mark in db.list_marks(status=status):
                if not mark.snippet_drive_id:
                    continue
                try:
                    syncer.delete_opus_snippet(mark.snippet_drive_id)
                    db.upsert_mark(
                        mark.model_copy(
                            update={"snippet_drive_id": "", "updated_at": utc_now_iso()}
                        )
                    )
                    pruned += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Drive snippet prune failed for %s: %s", mark.mark_id, exc)

    result = syncer.sync_all(db)
    result["uploaded_snippets"] = uploaded
    result["pruned_snippets"] = pruned
    return result
