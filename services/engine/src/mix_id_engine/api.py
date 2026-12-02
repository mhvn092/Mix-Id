from __future__ import annotations

import asyncio
import json
import logging
import socket
import time
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from zeroconf import ServiceInfo, Zeroconf

from mix_id_engine.config import AppConfig, load_config, save_config
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    DownloadState,
    Mark,
    MarkStatus,
    MixSet,
    PreviewProvider,
    QualityProfile,
    SetVerdict,
    Track,
    TrackKind,
    TracklistStatus,
    utc_now_iso,
)
from mix_id_engine.parser import classify_and_parse_credit, extract_youtube_id
from mix_id_engine.pipeline.ai_worker_stage import run_windows_ai_investigation
from mix_id_engine.pipeline.previews import PreviewMatch, fetch_preview
from mix_id_engine.pipeline.runner import (
    apply_cues_to_pending_marks,
    ensure_set_tracklist,
    get_batch_identify_status,
    recheck_id_watchlist,
    reslice_and_fingerprint_mark,
    resolve_all_pending_for_set,
    resolve_mark_stages_0_to_3,
    start_batch_identify,
    stop_batch_identify,
)
from mix_id_engine.pipeline.slicer import export_set_rip, slice_snippet
from mix_id_engine.pipeline.youtube_stage import (
    fetch_youtube_cues_with_status,
    fetch_youtube_metadata_for_url,
)
from mix_id_engine.scanner import import_selected_files, preview_folder, scan_watch_roots
from mix_id_engine.sheets_sync import (
    GoogleSheetsSync,
    OAuthFlowManager,
    get_authenticated_email,
    load_or_login_google_credentials,
    sync_with_snippet_upload,
)
from mix_id_engine.soulseek import (
    clean_soulseek_artist,
    clean_soulseek_artist_variants,
    clean_soulseek_title,
    export_m3u8_playlist,
    export_soulseek_csv,
    get_sldl_status,
    start_sldl_background,
    sync_downloaded_tracks,
)
from mix_id_engine.triage import move_amazing_set_to_favs, safe_trash_deleted_set

logger = logging.getLogger(__name__)


class CreateSetRequest(BaseModel):
    title: str
    artist: str = ""
    source_url: str = ""


class SetFromUrlRequest(BaseModel):
    url: str
    title: str = ""


class ScanPreviewRequest(BaseModel):
    folder: str = ""


class ScanImportRequest(BaseModel):
    root: str
    paths: list[str] = Field(default_factory=list)


class UpdateSetRequest(BaseModel):
    verdict: SetVerdict | None = None
    no_download_set: bool | None = None
    manual_done: bool | None = None
    hide_ided: bool | None = None
    hide_favs_downloaded: bool | None = None
    last_position_sec: int | None = None
    trash_file: bool = False
    force_trash: bool = False


class BatchIdentifyRequest(BaseModel):
    set_ids: list[str] = Field(default_factory=list)


class CreateMarkRequest(BaseModel):
    start_sec: int
    end_sec: int | None = None
    raw_label: str = ""
    rating: int = Field(default=0, ge=0, le=3)
    user_note: str = ""
    created_device: str = "client"


class UpdateMarkRequest(BaseModel):
    rating: int = Field(ge=0, le=3)


class ConfirmMarkRequest(BaseModel):
    artist: str
    title: str
    mix_name: str = ""
    track_kind: TrackKind = TrackKind.RELEASED
    skip_download: bool = False
    queue_download: bool = False
    cue_index: int | None = Field(default=None, ge=0)


class ResliceRequest(BaseModel):
    offset_shift_sec: int = 20


class SaveCutRequest(BaseModel):
    start_sec: int | None = None
    end_sec: int | None = None
    artist: str = ""
    title: str = ""


class UpdateTrackRequest(BaseModel):
    download_state: DownloadState | None = None
    canonical_artist: str | None = None
    canonical_title: str | None = None
    mix_or_version: str | None = None
    track_kind: TrackKind | None = None
    delete_file: bool = False


class ClientSecretsRequest(BaseModel):
    json_content: str


class UpdateSettingsRequest(BaseModel):
    device_name: str | None = None
    watch_roots: list[str] | None = None
    favs_subdir: str | None = None
    download_dir: str | None = None
    spreadsheet_id: str | None = None
    upload_drive_snippets: bool | None = None
    youtube_use_data_api: bool | None = None
    youtube_cookies_from_browser: str | None = None
    youtube_api_key: str | None = None
    soulseek_quality_profile: QualityProfile | None = None
    soulseek_transcode_flac_to_mp3_320: bool | None = None
    soulseek_username: str | None = None
    soulseek_password: str | None = None
    ai_worker_enabled: bool | None = None
    ai_worker_ollama_url: str | None = None
    ai_worker_ollama_model: str | None = None
    ai_worker_searxng_url: str | None = None
    acoustid_api_key: str | None = None
    setlist_fm_api_key: str | None = None


class SettingsResponse(BaseModel):
    device_name: str
    watch_roots: list[str] = Field(default_factory=list)
    favs_subdir: str
    download_dir: str
    spreadsheet_id: str
    drive_snippets_folder_id: str
    upload_drive_snippets: bool
    has_client_secrets: bool
    youtube_use_data_api: bool
    youtube_cookies_from_browser: str
    has_youtube_api_key: bool
    soulseek_quality_profile: QualityProfile
    soulseek_transcode_flac_to_mp3_320: bool
    soulseek_username: str
    has_soulseek_password: bool
    ai_worker_enabled: bool
    ai_worker_ollama_url: str
    ai_worker_ollama_model: str
    ai_worker_searxng_url: str
    has_acoustid_api_key: bool
    has_setlist_fm_api_key: bool


def _get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def create_app(cfg: AppConfig | None = None) -> FastAPI:
    app_cfg = cfg or load_config()
    db = MixDatabase(app_cfg.db_path)
    oauth_mgr = OAuthFlowManager()
    zc_holder: dict[str, object] = {}

    async def _scheduler_loop() -> None:
        """Advance background queues without requiring a manual button press."""
        await asyncio.sleep(max(5, app_cfg.scheduler.startup_delay_sec))
        watch_db = MixDatabase(app_cfg.db_path)
        last_watchlist = 0.0
        try:
            while True:
                if app_cfg.scheduler.check_ai_queue and app_cfg.ai_worker.enabled:
                    try:
                        await _run_ai_queue(5)
                    except Exception:  # noqa: BLE001 - keep the scheduler alive
                        logger.exception("Background AI worker pass failed")
                now = time.monotonic()
                if now - last_watchlist >= app_cfg.scheduler.watchlist_interval_sec:
                    try:
                        result = await recheck_id_watchlist(app_cfg, watch_db, limit=50)
                        logger.info("ID watchlist check: %s", result)
                    except Exception:  # noqa: BLE001
                        logger.exception("Background ID watchlist check failed")
                    last_watchlist = now
                await asyncio.sleep(60)
        except asyncio.CancelledError:
            raise
        finally:
            watch_db.close()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        import os
        import threading

        scheduler_task: asyncio.Task[None] | None = None
        if app_cfg.server.enable_mdns and not os.environ.get("PYTEST_CURRENT_TEST"):
            def _register_mdns() -> None:
                try:
                    ip = _get_lan_ip()
                    zc = Zeroconf()
                    info = ServiceInfo(
                        "_mixid._tcp.local.",
                        f"{app_cfg.device_name}._mixid._tcp.local.",
                        addresses=[socket.inet_aton(ip)],
                        port=app_cfg.server.port,
                        properties={"device": app_cfg.device_name},
                    )
                    zc.register_service(info)
                    zc_holder["zc"] = zc
                    zc_holder["info"] = info
                except Exception:
                    pass

            threading.Thread(target=_register_mdns, daemon=True).start()
        if app_cfg.scheduler.enabled:
            scheduler_task = asyncio.create_task(_scheduler_loop())
        yield
        if scheduler_task is not None:
            scheduler_task.cancel()
            with suppress(asyncio.CancelledError):
                await scheduler_task
        zc = zc_holder.get("zc")
        info = zc_holder.get("info")
        if isinstance(zc, Zeroconf) and isinstance(info, ServiceInfo):
            with suppress(Exception):
                zc.unregister_service(info)
                zc.close()
        db.close()

    app = FastAPI(title="Mix-ID Companion Engine", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/")
    def root_ui() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    @app.get("/favicon.ico")
    def favicon() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static" / "favicon.png", media_type="image/png")

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "device": app_cfg.device_name, "stats": db.stats()}

    # --- In-App Google OAuth & Sheet Provisioning ---

    @app.get("/auth/google/status")
    def google_auth_status() -> dict[str, object]:
        creds = load_or_login_google_credentials(app_cfg, interactive=False)
        signed_in = creds is not None and creds.valid
        email = get_authenticated_email(creds) if signed_in and creds else ""
        sid = app_cfg.google.spreadsheet_id
        return {
            "signed_in": signed_in,
            "flow_state": "authenticated" if signed_in else oauth_mgr.state,
            "flow_error": oauth_mgr.error,
            "has_client_secrets": app_cfg.resolved_client_secrets_file.exists(),
            "email": email,
            "spreadsheet_id": sid,
            "spreadsheet_url": f"https://docs.google.com/spreadsheets/d/{sid}/edit" if sid else "",
        }

    @app.post("/auth/google/client-secrets")
    def upload_client_secrets(req: ClientSecretsRequest) -> dict[str, object]:
        try:
            parsed = json.loads(req.json_content)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON: {exc}") from exc
        if not isinstance(parsed, dict) or not (
            "installed" in parsed or "web" in parsed
        ):
            raise HTTPException(
                status_code=400,
                detail="JSON must be a Google OAuth client_secret.json ('installed' or 'web').",
            )
        dest = app_cfg.resolved_client_secrets_file
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(req.json_content, encoding="utf-8")
        dest.chmod(0o600)
        oauth_mgr.reset()
        return {"saved": True, "path": str(dest)}

    @app.post("/auth/google/login")
    def google_auth_login() -> dict[str, str]:
        state = oauth_mgr.start_login(app_cfg)
        if state == "error":
            raise HTTPException(status_code=400, detail=oauth_mgr.error)
        return {"flow_state": state}

    @app.post("/auth/google/logout")
    def google_auth_logout() -> dict[str, bool]:
        app_cfg.token_path.unlink(missing_ok=True)
        oauth_mgr.reset()
        return {"signed_in": False}

    @app.post("/auth/google/init-sheet")
    def init_google_sheet() -> dict[str, object]:
        creds = load_or_login_google_credentials(app_cfg, interactive=False)
        if not creds:
            raise HTTPException(status_code=401, detail="Sign in with Google first.")
        syncer = GoogleSheetsSync(app_cfg, creds)
        sid, folder_id = syncer.ensure_workbook_and_drive_folder()
        save_config(app_cfg)
        sync_res = syncer.sync_all(db)
        return {
            "spreadsheet_id": sid,
            "drive_snippets_folder_id": folder_id,
            "spreadsheet_url": f"https://docs.google.com/spreadsheets/d/{sid}/edit",
            "sync": sync_res,
        }

    # --- In-App Settings ---

    def _build_settings_response() -> SettingsResponse:
        return SettingsResponse(
            device_name=app_cfg.device_name,
            watch_roots=app_cfg.watch_roots,
            favs_subdir=app_cfg.favs_subdir,
            download_dir=app_cfg.download_dir,
            spreadsheet_id=app_cfg.google.spreadsheet_id,
            drive_snippets_folder_id=app_cfg.google.drive_snippets_folder_id,
            upload_drive_snippets=app_cfg.google.upload_drive_snippets,
            has_client_secrets=app_cfg.resolved_client_secrets_file.exists(),
            youtube_use_data_api=app_cfg.youtube.use_data_api,
            youtube_cookies_from_browser=app_cfg.youtube.cookies_from_browser,
            has_youtube_api_key=bool(app_cfg.google.youtube_api_key),
            soulseek_quality_profile=app_cfg.soulseek.quality_profile,
            soulseek_transcode_flac_to_mp3_320=app_cfg.soulseek.transcode_flac_to_mp3_320,
            soulseek_username=app_cfg.soulseek.username,
            has_soulseek_password=bool(app_cfg.soulseek.password),
            ai_worker_enabled=app_cfg.ai_worker.enabled,
            ai_worker_ollama_url=app_cfg.ai_worker.ollama_url,
            ai_worker_ollama_model=app_cfg.ai_worker.ollama_model,
            ai_worker_searxng_url=app_cfg.ai_worker.searxng_url,
            has_acoustid_api_key=bool(app_cfg.apis.acoustid_api_key),
            has_setlist_fm_api_key=bool(app_cfg.apis.setlist_fm_api_key),
        )

    @app.get("/settings")
    def get_settings() -> SettingsResponse:
        return _build_settings_response()

    @app.put("/settings")
    def update_settings(req: UpdateSettingsRequest) -> SettingsResponse:
        if req.device_name is not None:
            app_cfg.device_name = req.device_name
        if req.watch_roots is not None:
            app_cfg.watch_roots = req.watch_roots
        if req.favs_subdir is not None:
            app_cfg.favs_subdir = req.favs_subdir
        if req.download_dir is not None:
            app_cfg.download_dir = req.download_dir
        if req.spreadsheet_id is not None:
            app_cfg.google.spreadsheet_id = req.spreadsheet_id.strip()
        if req.upload_drive_snippets is not None:
            app_cfg.google.upload_drive_snippets = req.upload_drive_snippets
        if req.youtube_use_data_api is not None:
            app_cfg.youtube.use_data_api = req.youtube_use_data_api
        if req.youtube_cookies_from_browser is not None:
            app_cfg.youtube.cookies_from_browser = req.youtube_cookies_from_browser
        if req.youtube_api_key is not None and req.youtube_api_key != "":
            app_cfg.google.youtube_api_key = req.youtube_api_key
        if req.soulseek_quality_profile is not None:
            app_cfg.soulseek.quality_profile = req.soulseek_quality_profile
        if req.soulseek_transcode_flac_to_mp3_320 is not None:
            app_cfg.soulseek.transcode_flac_to_mp3_320 = req.soulseek_transcode_flac_to_mp3_320
        if req.soulseek_username is not None:
            app_cfg.soulseek.username = req.soulseek_username
        if req.soulseek_password is not None and req.soulseek_password != "":
            app_cfg.soulseek.password = req.soulseek_password
        if req.ai_worker_enabled is not None:
            app_cfg.ai_worker.enabled = req.ai_worker_enabled
        if req.ai_worker_ollama_url is not None:
            app_cfg.ai_worker.ollama_url = req.ai_worker_ollama_url
        if req.ai_worker_ollama_model is not None:
            app_cfg.ai_worker.ollama_model = req.ai_worker_ollama_model
        if req.ai_worker_searxng_url is not None:
            app_cfg.ai_worker.searxng_url = req.ai_worker_searxng_url
        if req.acoustid_api_key is not None and req.acoustid_api_key != "":
            app_cfg.apis.acoustid_api_key = req.acoustid_api_key
        if req.setlist_fm_api_key is not None and req.setlist_fm_api_key != "":
            app_cfg.apis.setlist_fm_api_key = req.setlist_fm_api_key

        save_config(app_cfg)
        return _build_settings_response()

    # --- Sets & Triage ---

    @app.get("/sets")
    def list_sets(verdict: SetVerdict | None = None) -> list[MixSet]:
        return db.list_sets(verdict=verdict)

    @app.get("/sets/enriched")
    def list_sets_enriched() -> list[dict[str, object]]:
        return db.list_sets_enriched()

    @app.post("/sets/identify-batch")
    def start_sets_identify_batch(req: BatchIdentifyRequest) -> dict[str, object]:
        return start_batch_identify(app_cfg, req.set_ids)

    @app.get("/sets/identify-batch/status")
    def sets_identify_batch_status() -> dict[str, object]:
        return get_batch_identify_status()

    @app.post("/sets/identify-batch/stop")
    def stop_sets_identify_batch() -> dict[str, object]:
        return stop_batch_identify()

    @app.post("/sets")
    def create_set(req: CreateSetRequest) -> MixSet:
        yt_id = extract_youtube_id(req.source_url)
        s = MixSet(title=req.title, artist=req.artist, source_url=req.source_url, youtube_id=yt_id)
        db.upsert_set(s)
        return s

    @app.post("/sets/from-url")
    async def create_set_from_url(req: SetFromUrlRequest) -> dict[str, object]:
        yt_id = extract_youtube_id(req.url)
        meta: dict[str, object] = {}
        extract_error = ""
        try:
            meta = await asyncio.to_thread(fetch_youtube_metadata_for_url, app_cfg, req.url, yt_id)
        except Exception as exc:
            extract_error = str(exc)

        title = req.title.strip() or str(meta.get("title") or req.url)
        artist = str(meta.get("artist") or "")
        dur = int(meta.get("duration_sec") or 0)
        s = MixSet(
            title=title,
            artist=artist,
            source_url=req.url,
            youtube_id=yt_id,
            duration_sec=dur,
        )
        db.upsert_set(s)
        cues = []
        if yt_id or req.url:
            cues, _ = await asyncio.to_thread(
                fetch_youtube_cues_with_status, app_cfg, s.set_id, yt_id, req.url
            )
            if cues:
                db.replace_set_tracklist(s.set_id, cues)
                s = s.model_copy(
                    update={
                        "tracklist_status": TracklistStatus.COMPLETE,
                        "tracklist_source_url": req.url,
                    }
                )
                db.upsert_set(s)
        return {"set": s, "cues_found": len(cues), "extract_error": extract_error}

    @app.post("/sets/{set_id}/extract-tracklist")
    async def extract_set_tracklist(set_id: str, force: bool = False) -> dict[str, object]:
        s = db.get_set(set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Set not found")
        cues, yt_err = await ensure_set_tracklist(app_cfg, db, s, force=force)
        source_used = cues[0].source_url if cues and cues[0].source_url else s.source_url
        if cues:
            db.replace_set_tracklist(s.set_id, cues)
            db.upsert_set(
                s.model_copy(
                    update={
                        "tracklist_status": TracklistStatus.COMPLETE,
                        "tracklist_source_url": source_used,
                        "updated_at": utc_now_iso(),
                    }
                )
            )
        marks_matched = (
            await apply_cues_to_pending_marks(app_cfg, db, db.get_set(s.set_id) or s) if cues else 0
        )
        return {
            "cues_found": len(cues),
            "marks_matched": marks_matched,
            "youtube_error": yt_err if isinstance(yt_err, str) else "",
            "youtube_network_error": bool(yt_err),
            "has_youtube_api_key": bool(app_cfg.google.youtube_api_key),
            "tracklist": cues,
        }

    @app.get("/sets/{set_id}")
    def get_set(set_id: str) -> dict[str, object]:
        s = db.get_set(set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Set not found")
        marks = sorted(db.list_marks(set_id=set_id), key=lambda m: (m.start_sec, -m.rating))
        enriched = [
            {
                "mark": m,
                "candidates": db.list_candidates(m.mark_id),
                "confirmed_track": db.get_track(m.confirmed_track_id) if m.confirmed_track_id else None,
            }
            for m in marks
        ]
        return {
            "set": s,
            "marks": marks,
            "marks_with_candidates": enriched,
            "tracklist": db.get_set_tracklist(set_id),
        }

    @app.patch("/sets/{set_id}")
    def update_set(set_id: str, req: UpdateSetRequest) -> dict[str, object]:
        s = db.get_set(set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Set not found")
        updates: dict[str, Any] = {"updated_at": utc_now_iso()}
        if req.verdict is not None:
            updates["verdict"] = req.verdict
        if req.no_download_set is not None:
            updates["no_download_set"] = req.no_download_set
        if req.manual_done is not None:
            updates["manual_done"] = req.manual_done
            if req.manual_done:
                updates["hide_ided"] = False
                updates["hide_favs_downloaded"] = False
        if req.hide_ided is not None:
            updates["hide_ided"] = req.hide_ided
        if req.hide_favs_downloaded is not None:
            updates["hide_favs_downloaded"] = req.hide_favs_downloaded
        if req.last_position_sec is not None:
            updates["last_position_sec"] = req.last_position_sec

        updated = s.model_copy(update=updates)
        db.upsert_set(updated)

        triage_note = ""
        if req.verdict == SetVerdict.AMAZING:
            moved = move_amazing_set_to_favs(app_cfg, db, set_id)
            if moved:
                triage_note = f"Moved to {moved}"
        elif req.trash_file and (req.verdict == SetVerdict.DELETE or updated.verdict == SetVerdict.DELETE):
            ok, msg = safe_trash_deleted_set(db, set_id, force=req.force_trash)
            if not ok:
                raise HTTPException(status_code=409, detail=msg)
            triage_note = msg

        return {"set": db.get_set(set_id), "triage_note": triage_note}

    # --- Marks, Identification & A/B Snippets ---

    @app.get("/marks")
    def list_marks_enriched(status: MarkStatus | None = None) -> list[dict[str, object]]:
        marks = db.list_marks(status=status)
        set_titles = {s.set_id: s.title for s in db.list_sets()}
        return [
            {
                "mark": m,
                "set_title": set_titles.get(m.set_id, ""),
                "candidates": db.list_candidates(m.mark_id),
                "confirmed_track": db.get_track(m.confirmed_track_id) if m.confirmed_track_id else None,
            }
            for m in marks
        ]

    @app.post("/sets/{set_id}/marks")
    def add_mark(set_id: str, req: CreateMarkRequest) -> Mark:
        if not db.get_set(set_id):
            raise HTTPException(status_code=404, detail="Set not found")
        m = Mark(
            set_id=set_id,
            start_sec=req.start_sec,
            end_sec=req.end_sec,
            raw_label=req.raw_label,
            rating=req.rating,
            user_note=req.user_note,
            created_device=req.created_device,
        )
        db.upsert_mark(m)
        return m

    @app.patch("/marks/{mark_id}")
    def update_mark(mark_id: str, req: UpdateMarkRequest) -> Mark:
        mark = db.update_mark_rating(mark_id, req.rating)
        if mark is None:
            raise HTTPException(status_code=404, detail="Mark not found")
        return mark

    @app.post("/sets/{set_id}/resolve-all")
    async def resolve_all_for_set(set_id: str) -> dict[str, object]:
        s = db.get_set(set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Set not found")
        summary = await resolve_all_pending_for_set(app_cfg, db, s)
        return {"set": db.get_set(set_id), **summary}

    @app.post("/marks/{mark_id}/resolve")
    async def resolve_mark(mark_id: str, shazam_only: bool = False) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        s = db.get_set(m.set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Parent set not found")
        err = ""
        cands = []
        try:
            cands = await resolve_mark_stages_0_to_3(
                app_cfg,
                db,
                s,
                m,
                skip_tracklist=shazam_only,
                allow_shazam=True,
            )
            if shazam_only and not cands:
                err = "Shazam found no match for this timestamp snippet."
        except Exception as exc:
            err = str(exc)
        return {"mark": db.get_mark(mark_id), "candidates": cands, "error": err}

    @app.post("/marks/{mark_id}/queue-ai")
    def queue_mark_for_ai(mark_id: str) -> Mark:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        updated = m.model_copy(
            update={"status": MarkStatus.AI_QUEUED, "updated_at": utc_now_iso()}
        )
        db.upsert_mark(updated)
        return updated

    @app.post("/marks/{mark_id}/confirm")
    def confirm_mark(mark_id: str, req: ConfirmMarkRequest) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        if req.cue_index is not None:
            cue = next(
                (c for c in db.get_set_tracklist(m.set_id) if c.cue_index == req.cue_index),
                None,
            )
            if cue is None:
                raise HTTPException(status_code=404, detail="Tracklist cue not found")
            parsed = classify_and_parse_credit(cue.raw_entry)
            req = req.model_copy(update={
                "artist": parsed.artist,
                "title": parsed.title,
                "mix_name": parsed.mix_name,
                "track_kind": parsed.track_kind,
            })
        if req.queue_download and (
            req.skip_download
            or req.track_kind == TrackKind.UNRELEASED_ID
            or not req.title.strip()
        ):
            raise HTTPException(status_code=422, detail="Choose an identified track to queue")
        s = db.get_set(m.set_id)
        preview_url = next(
            (
                c.preview_url
                for c in db.list_candidates(mark_id)
                if c.preview_url
                and c.preview_provider != PreviewProvider.YOUTUBE
                and (c.artist, c.title, c.mix_name) == (req.artist, req.title, req.mix_name)
            ),
            "",
        )
        track = db.upsert_canonical_track(
            artist=req.artist,
            title=req.title,
            mix_or_version=req.mix_name,
            track_kind=req.track_kind,
            rating=m.rating,
            no_download_set=bool(s.no_download_set) if s else False,
            queue_download=req.queue_download,
            preview_url=preview_url,
        )
        if req.skip_download:
            db.update_track_download_state(track.track_id, DownloadState.SKIPPED)
        new_status = (
            MarkStatus.UNRELEASED_ID
            if req.track_kind == TrackKind.UNRELEASED_ID
            else (
                MarkStatus.MASHUP_CONFIRMED
                if req.track_kind == TrackKind.MASHUP
                else MarkStatus.CONFIRMED
            )
        )
        updated = m.model_copy(
            update={
                "status": new_status,
                "confirmed_track_id": track.track_id,
                "updated_at": utc_now_iso(),
            }
        )
        db.upsert_mark(updated)
        if m.snippet_drive_id and app_cfg.google.upload_drive_snippets:
            creds = load_or_login_google_credentials(app_cfg, interactive=False)
            if creds:
                try:
                    GoogleSheetsSync(app_cfg, creds).delete_opus_snippet(m.snippet_drive_id)
                except Exception:
                    pass
        return {"mark": updated, "track": db.get_track(track.track_id)}

    @app.post("/marks/{mark_id}/reslice")
    async def reslice_mark(mark_id: str, req: ResliceRequest | None = None) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        s = db.get_set(m.set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Parent set not found")
        shift = req.offset_shift_sec if req else 20
        cands, err = await reslice_and_fingerprint_mark(app_cfg, db, s, m, offset_shift_sec=shift)
        return {"mark": db.get_mark(mark_id), "candidates": cands, "error": err}

    @app.post("/marks/{mark_id}/save-cut")
    def save_mark_set_cut(mark_id: str, req: SaveCutRequest | None = None) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        s = db.get_set(m.set_id)
        df = db.get_device_file(m.set_id)
        if not s or not df or not Path(df.local_uri).exists():
            raise HTTPException(status_code=404, detail="Local media file unavailable for set cut")

        cut_start = max(0, req.start_sec if req and req.start_sec is not None else m.start_sec - 15)
        cut_end = req.end_sec if req and req.end_sec is not None else (m.end_sec or cut_start + 180)
        if s.duration_sec > 0:
            cut_end = min(s.duration_sec, cut_end)
        if cut_end - cut_start < 10:
            cut_end = cut_start + 30

        artist = (req.artist if req and req.artist else s.artist or s.title).strip()
        title = (req.title if req and req.title else f"Set Cut @ {m.raw_label or m.start_sec}").strip()
        safe_stem = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in f"{artist} - {title}").strip("_ ")[:100]
        dl_dir = Path(app_cfg.download_dir).expanduser()
        out_path = dl_dir / "SetCuts" / f"{safe_stem}_{mark_id[:6]}.mp3"
        export_set_rip(Path(df.local_uri), cut_start, cut_end, out_path, title=title, artist=artist)

        track = db.upsert_canonical_track(
            artist=artist,
            title=title,
            track_kind=TrackKind.UNRELEASED_ID,
            rating=m.rating,
            no_download_set=s.no_download_set,
        )
        db.update_track_download_state(track.track_id, DownloadState.SNIPPET_ARCHIVED, str(out_path.relative_to(dl_dir)))
        updated = m.model_copy(
            update={"confirmed_track_id": track.track_id, "updated_at": utc_now_iso()}
        )
        db.upsert_mark(updated)
        return {"cut_path": str(out_path), "mark": updated, "track": db.get_track(track.track_id)}

    @app.get("/marks/{mark_id}/snippet", response_model=None)
    def get_snippet(mark_id: str, offset_sec: int = 0) -> FileResponse | Response:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        opus_path = app_cfg.snippets_dir / f"{mark_id}.opus"
        if offset_sec != 0 or not opus_path.exists():
            df = db.get_device_file(m.set_id)
            if df and Path(df.local_uri).exists():
                center = max(0, m.start_sec + offset_sec)
                slice_snippet(
                    Path(df.local_uri),
                    max(0, center - 10),
                    center + 10,
                    out_opus=opus_path,
                )
            elif m.snippet_drive_id:
                creds = load_or_login_google_credentials(app_cfg, interactive=False)
                if creds:
                    data = GoogleSheetsSync(app_cfg, creds).download_opus_snippet(m.snippet_drive_id)
                    if data:
                        opus_path.parent.mkdir(parents=True, exist_ok=True)
                        opus_path.write_bytes(data)
        if not opus_path.exists():
            raise HTTPException(status_code=404, detail="Snippet and source file unavailable")
        return FileResponse(path=opus_path, media_type="audio/ogg")

    async def _audio_preview(
        artist: str,
        title: str,
        url: str,
        on_refresh: Callable[[PreviewMatch], None],
        *,
        extra_pairs: list[tuple[str, str]] | None = None,
    ) -> Response:
        import re

        def _as_audio(resp: httpx.Response) -> Response | None:
            if resp.status_code != 200 or not resp.content:
                return None
            media_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if media_type and not (
                media_type.startswith("audio/") or media_type in {"application/octet-stream", "video/mp4"}
            ):
                return None
            if not media_type.startswith("audio/") or "m4p" in media_type or "m4a" in media_type:
                media_type = "audio/mp4"
            return Response(content=resp.content, media_type=media_type)

        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            if url and "dzcdn.net" not in url:
                try:
                    cached = _as_audio(await client.get(url))
                    if cached is not None:
                        return cached
                except httpx.HTTPError:
                    pass

            clean_a = clean_soulseek_artist(artist)
            clean_t = clean_soulseek_title(title)
            var_a = clean_soulseek_artist_variants(artist, title).split(";")[0].strip()
            base_t = re.sub(r"\s*\([^)]*\)", "", clean_t).strip()
            raw_pairs = [
                (artist.strip(), title.strip()),
                (clean_a, clean_t),
                (var_a, clean_t),
                (var_a or clean_a, base_t),
                *(extra_pairs or []),
            ]
            seen_pairs: set[tuple[str, str]] = set()
            queries: list[tuple[str, str]] = []
            for a_try, t_try in raw_pairs:
                key = (a_try.lower(), t_try.lower())
                if t_try and key not in seen_pairs:
                    seen_pairs.add(key)
                    queries.append((a_try, t_try))

            fresh = PreviewMatch()
            for a_try, t_try in queries:
                candidate = await fetch_preview(a_try, t_try)
                if candidate.preview_url and candidate.provider != PreviewProvider.YOUTUBE:
                    fresh = candidate
                    break
            if not fresh.preview_url or fresh.provider == PreviewProvider.YOUTUBE:
                raise HTTPException(status_code=404, detail="No audio preview available")
            try:
                audio = _as_audio(await client.get(fresh.preview_url))
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail="Failed to fetch preview audio") from exc
            if audio is None:
                raise HTTPException(status_code=502, detail="Failed to fetch preview audio")
            on_refresh(fresh)
            return audio

    @app.get("/candidates/{candidate_id}/preview", response_model=None)
    async def get_candidate_preview(candidate_id: str) -> Response:
        cand = db.get_candidate(candidate_id)
        if not cand:
            raise HTTPException(status_code=404, detail="Candidate not found")
        extra_pairs: list[tuple[str, str]] = []
        for part in cand.mashup_parts:
            pa = clean_soulseek_artist(str(part.get("artist") or ""))
            pt = clean_soulseek_title(str(part.get("title") or ""))
            if pt:
                extra_pairs.append((pa, pt))
        return await _audio_preview(
            cand.artist,
            cand.title,
            cand.preview_url if cand.preview_provider != PreviewProvider.YOUTUBE else "",
            lambda fresh: db.update_candidate_preview(candidate_id, fresh.preview_url, fresh.provider),
            extra_pairs=extra_pairs,
        )

    def _downloaded_track_file_response(track: Track) -> FileResponse | None:
        if not track.downloaded_rel_path:
            return None
        dl_dir = Path(app_cfg.download_dir).expanduser().resolve()
        audio_path = (dl_dir / track.downloaded_rel_path).resolve()
        if audio_path.is_relative_to(dl_dir) and audio_path.is_file():
            return FileResponse(audio_path, filename=audio_path.name)
        return None

    async def _track_preview(track: Track) -> Response:
        return await _audio_preview(
            track.canonical_artist,
            track.canonical_title,
            track.preview_url,
            lambda fresh: db.update_track_preview(track.track_id, fresh.preview_url),
        )

    @app.get("/marks/{mark_id}/preview", response_model=None)
    async def get_mark_preview(mark_id: str) -> Response:
        mark = db.get_mark(mark_id)
        if mark is None:
            raise HTTPException(status_code=404, detail="Mark not found")
        if mark.status in {MarkStatus.CONFIRMED, MarkStatus.MASHUP_CONFIRMED}:
            track = db.get_track(mark.confirmed_track_id)
            if track:
                local_dl = _downloaded_track_file_response(track)
                if local_dl is not None:
                    return local_dl
                if track.track_kind != TrackKind.UNRELEASED_ID:
                    try:
                        return await _track_preview(track)
                    except HTTPException as exc:
                        if exc.status_code not in {404, 502}:
                            raise
        return await asyncio.to_thread(get_snippet, mark_id)

    # --- Tracks & Soulseek ---

    @app.get("/tracks")
    def list_tracks(download_state: DownloadState | None = None):
        return db.list_tracks(download_state=download_state)

    @app.patch("/tracks/{track_id}")
    def update_track_state(track_id: str, req: UpdateTrackRequest):
        t = db.get_track(track_id)
        if not t:
            raise HTTPException(status_code=404, detail="Track not found")
        artist = req.canonical_artist.strip() if req.canonical_artist is not None else t.canonical_artist
        title = req.canonical_title.strip() if req.canonical_title is not None else t.canonical_title
        mix_ver = req.mix_or_version.strip() if req.mix_or_version is not None else t.mix_or_version
        kind = req.track_kind if req.track_kind is not None else t.track_kind
        has_meta_edit = any(
            v is not None
            for v in (req.canonical_artist, req.canonical_title, req.mix_or_version, req.track_kind)
        )
        if has_meta_edit:
            query = (
                f"{artist} - {title}{f' ({mix_ver})' if mix_ver else ''}".strip(" -")
                if kind != TrackKind.UNRELEASED_ID and title
                else ""
            )
            t = t.model_copy(
                update={
                    "canonical_artist": artist,
                    "canonical_title": title,
                    "mix_or_version": mix_ver,
                    "track_kind": kind,
                    "soulseek_query": query,
                    "updated_at": utc_now_iso(),
                }
            )
            db.update_track_metadata(t)
        target_state = req.download_state
        if target_state is None and req.track_kind is not None:
            if kind == TrackKind.UNRELEASED_ID:
                target_state = DownloadState.WATCHLIST_ID
            elif t.download_state == DownloadState.WATCHLIST_ID:
                target_state = DownloadState.NOT_QUEUED
        rel_path = t.downloaded_rel_path
        if req.delete_file and rel_path:
            dl_dir = Path(app_cfg.download_dir).expanduser().resolve()
            bad_file = (dl_dir / rel_path).resolve()
            if bad_file.is_relative_to(dl_dir) and bad_file.is_file():
                bad_file.unlink(missing_ok=True)
            rel_path = ""
            t = t.model_copy(update={"downloaded_rel_path": ""})
        if target_state == DownloadState.QUEUED:
            if t.track_kind == TrackKind.UNRELEASED_ID or not t.canonical_title.strip():
                raise HTTPException(status_code=422, detail="Choose an identified track to queue")
            db.queue_track(t)
        elif target_state is not None:
            db.update_track_download_state(track_id, target_state, rel_path)
        return db.get_track(track_id)

    @app.post("/tracks/check-ids")
    async def check_id_watchlist(limit: int = 25) -> dict[str, object]:
        return await recheck_id_watchlist(app_cfg, db, limit=limit)

    @app.post("/ai-worker/run")
    async def run_ai_worker_endpoint(limit: int = 10) -> dict[str, object]:
        if not app_cfg.ai_worker.enabled:
            raise HTTPException(
                status_code=400,
                detail="Windows AI Worker is disabled. Enable it in Settings (Ollama + SearXNG).",
            )
        return await _run_ai_queue(limit)

    @app.post("/soulseek/export")
    def export_soulseek() -> dict[str, object]:
        out_csv = app_cfg.resolved_data_dir / "sldl_queue.csv"
        tracks = export_soulseek_csv(db, out_csv)
        return {"exported": len(tracks), "csv_path": str(out_csv)}

    @app.post("/soulseek/m3u8")
    def export_m3u8_endpoint() -> dict[str, object]:
        dl_dir = Path(app_cfg.download_dir).expanduser()
        downloaded = db.list_tracks(download_state=DownloadState.DOWNLOADED)
        out_path = export_m3u8_playlist(downloaded, dl_dir / "Mix-ID-Favorites.m3u8", base_dir=dl_dir)
        return {"exported": len(downloaded), "m3u8_path": str(out_path)}

    @app.post("/soulseek/run")
    def run_soulseek() -> dict[str, object]:
        res = start_sldl_background(app_cfg, db)
        if res.get("error") and not res.get("running"):
            raise HTTPException(status_code=400, detail=str(res["error"]))
        return res

    @app.get("/soulseek/status")
    def soulseek_status() -> dict[str, object]:
        return get_sldl_status()

    @app.post("/soulseek/sync")
    def soulseek_sync() -> dict[str, object]:
        return sync_downloaded_tracks(app_cfg, db)

    @app.get("/tracks/{track_id}/audio")
    def get_track_audio(track_id: str) -> FileResponse:
        t = db.get_track(track_id)
        if not t or not t.downloaded_rel_path:
            raise HTTPException(status_code=404, detail="Downloaded audio not found")
        dl_dir = Path(app_cfg.download_dir).expanduser().resolve()
        audio_path = (dl_dir / t.downloaded_rel_path).resolve()
        if not audio_path.is_relative_to(dl_dir) or not audio_path.is_file():
            raise HTTPException(status_code=404, detail=f"Audio file missing: {t.downloaded_rel_path}")
        return FileResponse(audio_path, filename=audio_path.name)

    @app.get("/tracks/{track_id}/preview", response_model=None)
    async def get_track_preview(track_id: str) -> Response:
        t = db.get_track(track_id)
        if not t:
            raise HTTPException(status_code=404, detail="Track not found")
        local_dl = _downloaded_track_file_response(t)
        if local_dl is not None:
            return local_dl
        if t.track_kind != TrackKind.UNRELEASED_ID and t.canonical_title.strip():
            try:
                return await _track_preview(t)
            except HTTPException as exc:
                if exc.status_code not in {404, 502}:
                    raise
        linked_mark = next(
            (m for m in db.list_marks() if m.confirmed_track_id == track_id),
            None,
        )
        if linked_mark is None:
            raise HTTPException(status_code=404, detail="No audio file, preview, or mix snippet available")
        return await asyncio.to_thread(get_snippet, linked_mark.mark_id)

    @app.post("/scan")
    def trigger_scan() -> dict[str, int]:
        return scan_watch_roots(db, app_cfg.watch_roots, app_cfg.favs_subdir)

    @app.post("/scan/preview")
    def scan_preview(req: ScanPreviewRequest) -> dict[str, object]:
        folder = req.folder.strip() or (
            app_cfg.watch_roots[0] if app_cfg.watch_roots else "/mnt/ssd/Mixes"
        )
        if not Path(folder).expanduser().exists():
            raise HTTPException(status_code=404, detail=f"Folder not found: {folder}")
        items = preview_folder(db, folder, app_cfg.favs_subdir)
        return {"folder": folder, "items": items}

    @app.post("/scan/import")
    def scan_import(req: ScanImportRequest) -> dict[str, int]:
        return import_selected_files(db, req.root, req.paths, app_cfg.favs_subdir)

    @app.post("/sync")
    def trigger_sync() -> dict[str, int]:
        creds = load_or_login_google_credentials(app_cfg, interactive=False)
        if not creds:
            raise HTTPException(status_code=401, detail="Not signed into Google OAuth")
        return sync_with_snippet_upload(app_cfg, db, creds)

    async def _run_ai_queue(limit: int) -> dict[str, object]:
        queued = db.list_marks(status=MarkStatus.AI_QUEUED)[:limit]
        resolved = 0
        for mark in queued:
            mix = db.get_set(mark.set_id)
            if not mix:
                continue
            status, cands = await run_windows_ai_investigation(app_cfg, mix, mark)
            for c in cands:
                db.add_candidate(c)
            db.upsert_mark(mark.model_copy(update={"status": status, "updated_at": utc_now_iso()}))
            if status == MarkStatus.NEEDS_REVIEW:
                resolved += 1
        return {"processed": len(queued), "resolved_to_review": resolved}

    return app
