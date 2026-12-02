from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from mix_id_engine.models import (
    Candidate,
    DeviceFile,
    DownloadState,
    Mark,
    MarkStatus,
    MixSet,
    PreviewProvider,
    SetTracklistCue,
    SetVerdict,
    StageSource,
    Track,
    TrackKind,
    TracklistStatus,
    utc_now_iso,
)

_TRACKLIST_CANDIDATE_SOURCES = (StageSource.YT_API_COMMENTS, StageSource.MIXES_WIKI)

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sets (
    set_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    artist TEXT NOT NULL DEFAULT '',
    event_or_series TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    youtube_id TEXT NOT NULL DEFAULT '',
    fast_hash TEXT NOT NULL DEFAULT '',
    local_rel_path TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    verdict TEXT NOT NULL DEFAULT 'LISTENING',
    no_download_set INTEGER NOT NULL DEFAULT 0,
    manual_done INTEGER NOT NULL DEFAULT 0,
    hide_ided INTEGER NOT NULL DEFAULT 0,
    hide_favs_downloaded INTEGER NOT NULL DEFAULT 0,
    tracklist_status TEXT NOT NULL DEFAULT 'NONE',
    tracklist_source_url TEXT NOT NULL DEFAULT '',
    last_position_sec INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    dirty INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS marks (
    mark_id TEXT PRIMARY KEY,
    set_id TEXT NOT NULL REFERENCES sets(set_id) ON DELETE CASCADE,
    start_sec INTEGER NOT NULL DEFAULT 0,
    end_sec INTEGER,
    raw_label TEXT NOT NULL DEFAULT '',
    rating INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'PENDING',
    confirmed_track_id TEXT NOT NULL DEFAULT '',
    snippet_drive_id TEXT NOT NULL DEFAULT '',
    user_note TEXT NOT NULL DEFAULT '',
    created_device TEXT NOT NULL DEFAULT 'linux-desk',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    dirty INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS candidates (
    candidate_id TEXT PRIMARY KEY,
    mark_id TEXT NOT NULL REFERENCES marks(mark_id) ON DELETE CASCADE,
    rank INTEGER NOT NULL DEFAULT 1,
    confidence REAL NOT NULL DEFAULT 0.0,
    stage_source TEXT NOT NULL,
    raw_credit TEXT NOT NULL DEFAULT '',
    artist TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    mix_name TEXT NOT NULL DEFAULT '',
    track_kind TEXT NOT NULL DEFAULT 'RELEASED',
    mashup_parts_json TEXT NOT NULL DEFAULT '[]',
    preview_url TEXT NOT NULL DEFAULT '',
    preview_provider TEXT NOT NULL DEFAULT 'NONE',
    external_url TEXT NOT NULL DEFAULT '',
    evidence_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    dirty INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS tracks (
    track_id TEXT PRIMARY KEY,
    canonical_key TEXT UNIQUE NOT NULL,
    canonical_artist TEXT NOT NULL,
    canonical_title TEXT NOT NULL,
    mix_or_version TEXT NOT NULL DEFAULT '',
    track_kind TEXT NOT NULL DEFAULT 'RELEASED',
    max_rating INTEGER NOT NULL DEFAULT 0,
    duration_sec INTEGER,
    isrc TEXT NOT NULL DEFAULT '',
    preview_url TEXT NOT NULL DEFAULT '',
    spotify_url TEXT NOT NULL DEFAULT '',
    beatport_url TEXT NOT NULL DEFAULT '',
    youtube_url TEXT NOT NULL DEFAULT '',
    soulseek_query TEXT NOT NULL DEFAULT '',
    download_state TEXT NOT NULL DEFAULT 'NOT_QUEUED',
    downloaded_rel_path TEXT NOT NULL DEFAULT '',
    last_id_check_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    dirty INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS set_tracklists (
    set_id TEXT NOT NULL REFERENCES sets(set_id) ON DELETE CASCADE,
    cue_index INTEGER NOT NULL,
    cue_start_sec INTEGER,
    cue_end_sec INTEGER,
    raw_entry TEXT NOT NULL,
    parsed_artist TEXT NOT NULL DEFAULT '',
    parsed_title TEXT NOT NULL DEFAULT '',
    track_kind TEXT NOT NULL DEFAULT 'RELEASED',
    is_overlay_w INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL DEFAULT '',
    dirty INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (set_id, cue_index)
);

CREATE TABLE IF NOT EXISTS device_files (
    set_id TEXT PRIMARY KEY REFERENCES sets(set_id) ON DELETE CASCADE,
    local_uri TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    fast_hash TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_marks_set ON marks(set_id);
CREATE INDEX IF NOT EXISTS idx_marks_status ON marks(status);
CREATE INDEX IF NOT EXISTS idx_tracks_dl ON tracks(download_state);
CREATE INDEX IF NOT EXISTS idx_sets_yt ON sets(youtube_id);
CREATE INDEX IF NOT EXISTS idx_sets_hash ON sets(fast_hash);
"""


def _canonical_track_key(artist: str, title: str, mix: str) -> str:
    return f"{artist.strip().lower()}|{title.strip().lower()}|{mix.strip().lower()}"


def _soulseek_query(artist: str, title: str, mix: str) -> str:
    credit = f"{artist} - {title}".strip(" -")
    return f"{credit} ({mix})" if mix else credit


def should_overwrite_lww(
    local_updated_at: str,
    remote_updated_at: str,
    local_device: str = "",
    remote_device: str = "",
) -> bool:
    """Last-write-wins comparison by ISO-8601 UTC timestamp with device tie-breaker."""
    if remote_updated_at > local_updated_at:
        return True
    if remote_updated_at == local_updated_at and remote_device > local_device:
        return True
    return False


class MixDatabase:
    """SQLite local cache & offline queue matching the 5-tab Google Sheets schema."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        set_cols = {
            r[1] for r in self.conn.execute("PRAGMA table_info(sets)").fetchall()
        }
        for col in ("manual_done", "hide_ided", "hide_favs_downloaded"):
            if col not in set_cols:
                self.conn.execute(
                    f"ALTER TABLE sets ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0"
                )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- Sets ---

    def upsert_set(self, item: MixSet, *, dirty: bool = True) -> None:
        self.conn.execute(
            """
            INSERT INTO sets (
                set_id, title, artist, event_or_series, source_url, youtube_id,
                fast_hash, local_rel_path, duration_sec, verdict, no_download_set,
                manual_done, hide_ided, hide_favs_downloaded,
                tracklist_status, tracklist_source_url, last_position_sec, notes,
                created_at, updated_at, dirty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(set_id) DO UPDATE SET
                title=excluded.title,
                artist=excluded.artist,
                event_or_series=excluded.event_or_series,
                source_url=excluded.source_url,
                youtube_id=excluded.youtube_id,
                fast_hash=excluded.fast_hash,
                local_rel_path=excluded.local_rel_path,
                duration_sec=excluded.duration_sec,
                verdict=excluded.verdict,
                no_download_set=excluded.no_download_set,
                manual_done=excluded.manual_done,
                hide_ided=excluded.hide_ided,
                hide_favs_downloaded=excluded.hide_favs_downloaded,
                tracklist_status=excluded.tracklist_status,
                tracklist_source_url=excluded.tracklist_source_url,
                last_position_sec=excluded.last_position_sec,
                notes=excluded.notes,
                updated_at=excluded.updated_at,
                dirty=excluded.dirty
            """,
            (
                item.set_id,
                item.title,
                item.artist,
                item.event_or_series,
                item.source_url,
                item.youtube_id,
                item.fast_hash,
                item.local_rel_path,
                item.duration_sec,
                item.verdict.value,
                int(item.no_download_set),
                int(item.manual_done),
                int(item.hide_ided),
                int(item.hide_favs_downloaded),
                item.tracklist_status.value,
                item.tracklist_source_url,
                item.last_position_sec,
                item.notes,
                item.created_at,
                item.updated_at,
                int(dirty),
            ),
        )
        self.conn.commit()

    def _row_to_set(self, row: sqlite3.Row) -> MixSet:
        return MixSet(
            set_id=row["set_id"],
            title=row["title"],
            artist=row["artist"],
            event_or_series=row["event_or_series"],
            source_url=row["source_url"],
            youtube_id=row["youtube_id"],
            fast_hash=row["fast_hash"],
            local_rel_path=row["local_rel_path"],
            duration_sec=row["duration_sec"],
            verdict=SetVerdict(row["verdict"]),
            no_download_set=bool(row["no_download_set"]),
            manual_done=bool(row["manual_done"]) if "manual_done" in row.keys() else False,
            hide_ided=bool(row["hide_ided"]) if "hide_ided" in row.keys() else False,
            hide_favs_downloaded=bool(row["hide_favs_downloaded"]) if "hide_favs_downloaded" in row.keys() else False,
            tracklist_status=TracklistStatus(row["tracklist_status"]),
            tracklist_source_url=row["tracklist_source_url"],
            last_position_sec=row["last_position_sec"],
            notes=row["notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_set(self, set_id: str) -> MixSet | None:
        row = self.conn.execute("SELECT * FROM sets WHERE set_id = ?", (set_id,)).fetchone()
        return self._row_to_set(row) if row else None

    def list_sets(self, verdict: SetVerdict | None = None) -> list[MixSet]:
        if verdict is not None:
            rows = self.conn.execute(
                "SELECT * FROM sets WHERE verdict = ? ORDER BY updated_at DESC",
                (verdict.value,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM sets ORDER BY updated_at DESC").fetchall()
        return [self._row_to_set(r) for r in rows]

    def find_set_by_fast_hash(self, fast_hash: str) -> MixSet | None:
        if not fast_hash:
            return None
        row = self.conn.execute(
            "SELECT * FROM sets WHERE fast_hash = ? LIMIT 1", (fast_hash,)
        ).fetchone()
        return self._row_to_set(row) if row else None

    def find_set_by_youtube_id(self, youtube_id: str) -> MixSet | None:
        if not youtube_id:
            return None
        row = self.conn.execute(
            "SELECT * FROM sets WHERE youtube_id = ? LIMIT 1", (youtube_id,)
        ).fetchone()
        return self._row_to_set(row) if row else None

    # --- Device Files ---

    def upsert_device_file(self, df: DeviceFile) -> None:
        self.conn.execute(
            """
            INSERT INTO device_files (set_id, local_uri, file_size, mtime_ns, fast_hash)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(set_id) DO UPDATE SET
                local_uri=excluded.local_uri,
                file_size=excluded.file_size,
                mtime_ns=excluded.mtime_ns,
                fast_hash=excluded.fast_hash
            """,
            (df.set_id, df.local_uri, df.file_size, df.mtime_ns, df.fast_hash),
        )
        self.conn.commit()

    def get_device_file(self, set_id: str) -> DeviceFile | None:
        row = self.conn.execute(
            "SELECT * FROM device_files WHERE set_id = ?", (set_id,)
        ).fetchone()
        return DeviceFile(**dict(row)) if row else None

    def get_device_file_by_uri(self, local_uri: str) -> DeviceFile | None:
        row = self.conn.execute(
            "SELECT * FROM device_files WHERE local_uri = ?", (local_uri,)
        ).fetchone()
        return DeviceFile(**dict(row)) if row else None

    # --- Marks ---

    def upsert_mark(self, mark: Mark, *, dirty: bool = True) -> None:
        self.conn.execute(
            """
            INSERT INTO marks (
                mark_id, set_id, start_sec, end_sec, raw_label, rating, status,
                confirmed_track_id, snippet_drive_id, user_note, created_device,
                created_at, updated_at, dirty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(mark_id) DO UPDATE SET
                start_sec=excluded.start_sec,
                end_sec=excluded.end_sec,
                raw_label=excluded.raw_label,
                rating=excluded.rating,
                status=excluded.status,
                confirmed_track_id=excluded.confirmed_track_id,
                snippet_drive_id=excluded.snippet_drive_id,
                user_note=excluded.user_note,
                updated_at=excluded.updated_at,
                dirty=excluded.dirty
            """,
            (
                mark.mark_id,
                mark.set_id,
                mark.start_sec,
                mark.end_sec,
                mark.raw_label,
                mark.rating,
                mark.status.value,
                mark.confirmed_track_id,
                mark.snippet_drive_id,
                mark.user_note,
                mark.created_device,
                mark.created_at,
                mark.updated_at,
                int(dirty),
            ),
        )
        self.conn.commit()

    def _row_to_mark(self, row: sqlite3.Row) -> Mark:
        return Mark(
            mark_id=row["mark_id"],
            set_id=row["set_id"],
            start_sec=row["start_sec"],
            end_sec=row["end_sec"],
            raw_label=row["raw_label"],
            rating=row["rating"],
            status=MarkStatus(row["status"]),
            confirmed_track_id=row["confirmed_track_id"],
            snippet_drive_id=row["snippet_drive_id"],
            user_note=row["user_note"],
            created_device=row["created_device"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_mark(self, mark_id: str) -> Mark | None:
        row = self.conn.execute("SELECT * FROM marks WHERE mark_id = ?", (mark_id,)).fetchone()
        return self._row_to_mark(row) if row else None

    def update_mark_rating(self, mark_id: str, rating: int) -> Mark | None:
        now = utc_now_iso()
        with self.conn:
            row = self.conn.execute(
                """
                UPDATE marks SET rating = ?, updated_at = ?, dirty = 1
                WHERE mark_id = ? RETURNING *
                """,
                (rating, now, mark_id),
            ).fetchone()
            if row and row["confirmed_track_id"]:
                track_id = row["confirmed_track_id"]
                self.conn.execute(
                    """
                    UPDATE tracks
                    SET max_rating = (SELECT MAX(rating) FROM marks WHERE confirmed_track_id = ?),
                        updated_at = ?, dirty = 1
                    WHERE track_id = ?
                    """,
                    (track_id, now, track_id),
                )
        return self._row_to_mark(row) if row else None

    def list_marks(
        self, set_id: str | None = None, status: MarkStatus | None = None
    ) -> list[Mark]:
        clauses: list[str] = []
        params: list[Any] = []
        if set_id is not None:
            clauses.append("set_id = ?")
            params.append(set_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"SELECT * FROM marks {where} ORDER BY rating DESC, start_sec ASC", params
        ).fetchall()
        return [self._row_to_mark(r) for r in rows]

    # --- Candidates ---

    def add_candidate(self, cand: Candidate, *, dirty: bool = True) -> None:
        self._insert_candidate(cand, dirty=dirty)
        self.conn.commit()

    def replace_tracklist_candidates(self, mark_id: str, candidates: list[Candidate]) -> int:
        """Refresh cue-derived candidates for one mark and return the count removed."""
        with self.conn:
            removed = self.conn.execute(
                "DELETE FROM candidates WHERE mark_id = ? AND stage_source IN (?, ?)",
                (mark_id, *_TRACKLIST_CANDIDATE_SOURCES),
            ).rowcount
            for cand in candidates:
                self._insert_candidate(cand, dirty=True)
        return removed

    def _insert_candidate(self, cand: Candidate, *, dirty: bool) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO candidates (
                candidate_id, mark_id, rank, confidence, stage_source, raw_credit,
                artist, title, mix_name, track_kind, mashup_parts_json,
                preview_url, preview_provider, external_url, evidence_text, created_at, dirty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cand.candidate_id,
                cand.mark_id,
                cand.rank,
                cand.confidence,
                cand.stage_source.value,
                cand.raw_credit,
                cand.artist,
                cand.title,
                cand.mix_name,
                cand.track_kind.value,
                json.dumps(cand.mashup_parts, ensure_ascii=False),
                cand.preview_url,
                cand.preview_provider.value,
                cand.external_url,
                cand.evidence_text,
                cand.created_at,
                int(dirty),
            ),
        )

    def _row_to_candidate(self, r: sqlite3.Row) -> Candidate:
        return Candidate(
            candidate_id=r["candidate_id"],
            mark_id=r["mark_id"],
            rank=r["rank"],
            confidence=r["confidence"],
            stage_source=StageSource(r["stage_source"]),
            raw_credit=r["raw_credit"],
            artist=r["artist"],
            title=r["title"],
            mix_name=r["mix_name"],
            track_kind=TrackKind(r["track_kind"]),
            mashup_parts=json.loads(r["mashup_parts_json"] or "[]"),
            preview_url=r["preview_url"],
            preview_provider=PreviewProvider(r["preview_provider"]),
            external_url=r["external_url"],
            evidence_text=r["evidence_text"],
            created_at=r["created_at"],
        )

    def get_candidate(self, candidate_id: str) -> Candidate | None:
        row = self.conn.execute(
            "SELECT * FROM candidates WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        return self._row_to_candidate(row) if row else None

    def update_candidate_preview(
        self, candidate_id: str, preview_url: str, preview_provider: PreviewProvider
    ) -> None:
        self.conn.execute(
            "UPDATE candidates SET preview_url = ?, preview_provider = ?, dirty = 1 WHERE candidate_id = ?",
            (preview_url, preview_provider.value, candidate_id),
        )
        self.conn.commit()

    def list_candidates(self, mark_id: str) -> list[Candidate]:
        rows = self.conn.execute(
            """
            SELECT * FROM candidates WHERE mark_id = ?
            ORDER BY rank ASC, confidence DESC,
                CASE WHEN stage_source IN (?, ?) THEN 0 ELSE 1 END,
                (preview_url <> '') DESC, created_at DESC, candidate_id DESC
            """,
            (mark_id, *_TRACKLIST_CANDIDATE_SOURCES),
        ).fetchall()
        candidates: list[Candidate] = []
        seen_cues: set[tuple[str, str, str]] = set()
        for row in rows:
            if row["stage_source"] in _TRACKLIST_CANDIDATE_SOURCES:
                cue = (row["stage_source"], row["raw_credit"], row["evidence_text"])
                if cue in seen_cues:
                    continue
                seen_cues.add(cue)
            candidates.append(self._row_to_candidate(row))
        return candidates

    # --- Tracks (Canonical Deduplicated) ---

    def upsert_canonical_track(
        self,
        *,
        artist: str,
        title: str,
        mix_or_version: str = "",
        track_kind: TrackKind = TrackKind.RELEASED,
        rating: int = 0,
        no_download_set: bool = False,
        queue_download: bool = False,
        soulseek_query: str = "",
        duration_sec: int | None = None,
        preview_url: str = "",
        youtube_url: str = "",
        dirty: bool = True,
    ) -> Track:
        key = _canonical_track_key(artist, title, mix_or_version)
        query = soulseek_query
        if not query and (queue_download or track_kind in {TrackKind.RELEASED, TrackKind.BOOTLEG_VIP}):
            query = _soulseek_query(artist, title, mix_or_version)
        existing_row = self.conn.execute(
            "SELECT * FROM tracks WHERE canonical_key = ?", (key,)
        ).fetchone()

        now = utc_now_iso()
        if existing_row:
            existing = self._row_to_track(existing_row)
            new_rating = max(existing.max_rating, rating)
            dl_state = existing.download_state
            if queue_download and dl_state not in {DownloadState.DOWNLOADED, DownloadState.DOWNLOADING}:
                dl_state = DownloadState.QUEUED
            elif (
                dl_state == DownloadState.NOT_QUEUED
                and not no_download_set
                and track_kind == TrackKind.RELEASED
                and new_rating >= 2
            ):
                dl_state = DownloadState.QUEUED
            elif track_kind == TrackKind.UNRELEASED_ID and dl_state == DownloadState.NOT_QUEUED:
                dl_state = DownloadState.WATCHLIST_ID

            updated = existing.model_copy(
                update={
                    "max_rating": new_rating,
                    "download_state": dl_state,
                    "duration_sec": existing.duration_sec or duration_sec,
                    "preview_url": existing.preview_url or preview_url,
                    "youtube_url": existing.youtube_url or youtube_url,
                    "soulseek_query": existing.soulseek_query or query,
                    "updated_at": now,
                }
            )
            self._save_track_row(updated, key, dirty=dirty)
            return updated

        if track_kind == TrackKind.UNRELEASED_ID:
            dl_state = DownloadState.WATCHLIST_ID
        elif queue_download or (not no_download_set and track_kind == TrackKind.RELEASED and rating >= 2):
            dl_state = DownloadState.QUEUED
        else:
            dl_state = DownloadState.NOT_QUEUED

        track = Track(
            canonical_artist=artist,
            canonical_title=title,
            mix_or_version=mix_or_version,
            track_kind=track_kind,
            max_rating=rating,
            duration_sec=duration_sec,
            preview_url=preview_url,
            youtube_url=youtube_url,
            soulseek_query=query,
            download_state=dl_state,
            updated_at=now,
        )
        self._save_track_row(track, key, dirty=dirty)
        return track

    def _save_track_row(self, t: Track, key: str, *, dirty: bool = True) -> None:
        self.conn.execute(
            """
            INSERT INTO tracks (
                track_id, canonical_key, canonical_artist, canonical_title, mix_or_version,
                track_kind, max_rating, duration_sec, isrc, preview_url, spotify_url,
                beatport_url, youtube_url, soulseek_query, download_state,
                downloaded_rel_path, last_id_check_at, updated_at, dirty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                max_rating=excluded.max_rating,
                duration_sec=excluded.duration_sec,
                isrc=excluded.isrc,
                preview_url=excluded.preview_url,
                spotify_url=excluded.spotify_url,
                beatport_url=excluded.beatport_url,
                youtube_url=excluded.youtube_url,
                soulseek_query=excluded.soulseek_query,
                download_state=excluded.download_state,
                downloaded_rel_path=excluded.downloaded_rel_path,
                last_id_check_at=excluded.last_id_check_at,
                updated_at=excluded.updated_at,
                dirty=excluded.dirty
            """,
            (
                t.track_id,
                key,
                t.canonical_artist,
                t.canonical_title,
                t.mix_or_version,
                t.track_kind.value,
                t.max_rating,
                t.duration_sec,
                t.isrc,
                t.preview_url,
                t.spotify_url,
                t.beatport_url,
                t.youtube_url,
                t.soulseek_query,
                t.download_state.value,
                t.downloaded_rel_path,
                t.last_id_check_at,
                t.updated_at,
                int(dirty),
            ),
        )
        self.conn.commit()

    def _row_to_track(self, row: sqlite3.Row) -> Track:
        return Track(
            track_id=row["track_id"],
            canonical_artist=row["canonical_artist"],
            canonical_title=row["canonical_title"],
            mix_or_version=row["mix_or_version"],
            track_kind=TrackKind(row["track_kind"]),
            max_rating=row["max_rating"],
            duration_sec=row["duration_sec"],
            isrc=row["isrc"],
            preview_url=row["preview_url"],
            spotify_url=row["spotify_url"],
            beatport_url=row["beatport_url"],
            youtube_url=row["youtube_url"],
            soulseek_query=row["soulseek_query"],
            download_state=DownloadState(row["download_state"]),
            downloaded_rel_path=row["downloaded_rel_path"],
            last_id_check_at=row["last_id_check_at"],
            updated_at=row["updated_at"],
        )

    def get_track(self, track_id: str) -> Track | None:
        row = self.conn.execute("SELECT * FROM tracks WHERE track_id = ?", (track_id,)).fetchone()
        return self._row_to_track(row) if row else None

    def update_track_preview(self, track_id: str, preview_url: str) -> None:
        self.conn.execute(
            "UPDATE tracks SET preview_url = ?, updated_at = ?, dirty = 1 WHERE track_id = ?",
            (preview_url, utc_now_iso(), track_id),
        )
        self.conn.commit()

    def update_track_metadata(self, track: Track) -> None:
        self.conn.execute(
            """
            UPDATE tracks SET canonical_artist = ?, canonical_title = ?, mix_or_version = ?,
                track_kind = ?, soulseek_query = ?, updated_at = ?, dirty = 1
            WHERE track_id = ?
            """,
            (
                track.canonical_artist,
                track.canonical_title,
                track.mix_or_version,
                track.track_kind.value,
                track.soulseek_query,
                utc_now_iso(),
                track.track_id,
            ),
        )
        self.conn.commit()

    def list_tracks(self, download_state: DownloadState | None = None) -> list[Track]:
        if download_state is not None:
            rows = self.conn.execute(
                "SELECT * FROM tracks WHERE download_state = ? ORDER BY max_rating DESC, canonical_artist ASC",
                (download_state.value,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM tracks ORDER BY max_rating DESC, canonical_artist ASC"
            ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def update_track_download_state(
        self,
        track_id: str,
        state: DownloadState,
        downloaded_rel_path: str = "",
        *,
        soulseek_query: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE tracks SET download_state = ?, downloaded_rel_path = ?,
                soulseek_query = COALESCE(?, soulseek_query), updated_at = ?, dirty = 1
            WHERE track_id = ?
            """,
            (state.value, downloaded_rel_path, soulseek_query, utc_now_iso(), track_id),
        )
        self.conn.commit()

    def queue_track(self, track: Track) -> None:
        query = track.soulseek_query or _soulseek_query(
            track.canonical_artist, track.canonical_title, track.mix_or_version
        )
        self.update_track_download_state(
            track.track_id, DownloadState.QUEUED, track.downloaded_rel_path, soulseek_query=query
        )

    # --- SetTracklists ---

    def replace_set_tracklist(
        self, set_id: str, cues: list[SetTracklistCue], *, dirty: bool = True
    ) -> None:
        self.conn.execute("DELETE FROM set_tracklists WHERE set_id = ?", (set_id,))
        for c in cues:
            self.conn.execute(
                """
                INSERT INTO set_tracklists (
                    set_id, cue_index, cue_start_sec, cue_end_sec, raw_entry,
                    parsed_artist, parsed_title, track_kind, is_overlay_w, source_url, dirty
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c.set_id,
                    c.cue_index,
                    c.cue_start_sec,
                    c.cue_end_sec,
                    c.raw_entry,
                    c.parsed_artist,
                    c.parsed_title,
                    c.track_kind.value,
                    int(c.is_overlay_w),
                    c.source_url,
                    int(dirty),
                ),
            )
        self.conn.commit()

    def get_set_tracklist(self, set_id: str) -> list[SetTracklistCue]:
        rows = self.conn.execute(
            "SELECT * FROM set_tracklists WHERE set_id = ? ORDER BY cue_index ASC",
            (set_id,),
        ).fetchall()
        return [
            SetTracklistCue(
                set_id=r["set_id"],
                cue_index=r["cue_index"],
                cue_start_sec=r["cue_start_sec"],
                cue_end_sec=r["cue_end_sec"],
                raw_entry=r["raw_entry"],
                parsed_artist=r["parsed_artist"],
                parsed_title=r["parsed_title"],
                track_kind=TrackKind(r["track_kind"]),
                is_overlay_w=bool(r["is_overlay_w"]),
                source_url=r["source_url"],
            )
            for r in rows
        ]

    # --- Safety & Sync Helpers ---

    def check_safe_delete(self, set_id: str) -> tuple[bool, list[Mark]]:
        """Ensure all ** and *** marks on a set are safely downloaded/archived/skipped before trash."""
        mix = self.get_set(set_id)
        if not mix:
            return False, []
        if mix.no_download_set:
            return True, []

        blocking: list[Mark] = []
        for mark in self.list_marks(set_id=set_id):
            if mark.rating < 2:
                continue
            if not mark.confirmed_track_id:
                blocking.append(mark)
                continue
            track = self.get_track(mark.confirmed_track_id)
            if not track:
                blocking.append(mark)
                continue
            if track.download_state not in {
                DownloadState.DOWNLOADED,
                DownloadState.SNIPPET_ARCHIVED,
                DownloadState.SKIPPED,
            }:
                blocking.append(mark)
        return (len(blocking) == 0), blocking

    def merge_remote_set(self, remote: MixSet) -> None:
        local = self.get_set(remote.set_id)
        if not local or should_overwrite_lww(local.updated_at, remote.updated_at):
            self.upsert_set(remote, dirty=False)

    def merge_remote_mark(self, remote: Mark) -> None:
        local = self.get_mark(remote.mark_id)
        if not local or should_overwrite_lww(
            local.updated_at, remote.updated_at, local.created_device, remote.created_device
        ):
            self.upsert_mark(remote, dirty=False)

    def merge_remote_track(self, remote: Track) -> None:
        local = self.get_track(remote.track_id)
        if not local or should_overwrite_lww(local.updated_at, remote.updated_at):
            key = _canonical_track_key(
                remote.canonical_artist, remote.canonical_title, remote.mix_or_version
            )
            self._save_track_row(remote, key, dirty=False)

    def mark_all_clean(self) -> None:
        for table in ("sets", "marks", "candidates", "tracks", "set_tracklists"):
            self.conn.execute(f"UPDATE {table} SET dirty = 0")
        self.conn.commit()

    def list_sets_enriched(self) -> list[dict[str, Any]]:
        """Return all sets along with mark/download progress metrics for UI tabs."""
        sets = self.list_sets()
        rows = self.conn.execute(
            """
            SELECT
                m.set_id,
                COUNT(*) AS total,
                SUM(CASE WHEN m.status IN ('CONFIRMED','MASHUP_CONFIRMED','UNRELEASED_ID') THEN 1 ELSE 0 END) AS done_cnt,
                SUM(CASE WHEN m.status IN ('PENDING','AI_QUEUED','UNIDENTIFIED') THEN 1 ELSE 0 END) AS pending_cnt,
                SUM(CASE WHEN m.status = 'NEEDS_REVIEW' THEN 1 ELSE 0 END) AS review_cnt,
                SUM(CASE WHEN m.rating >= 2 THEN 1 ELSE 0 END) AS favs_cnt,
                SUM(
                    CASE WHEN m.rating >= 2 AND t.track_id IS NOT NULL AND t.download_state = 'DOWNLOADED'
                    THEN 1 ELSE 0 END
                ) AS dl_favs_cnt,
                SUM(
                    CASE WHEN m.rating >= 2 AND (
                        t.track_id IS NULL OR t.download_state NOT IN ('DOWNLOADED','SNIPPET_ARCHIVED','SKIPPED','WATCHLIST_ID')
                    ) THEN 1 ELSE 0 END
                ) AS undownloaded_cnt
            FROM marks m
            LEFT JOIN tracks t ON t.track_id = m.confirmed_track_id
            GROUP BY m.set_id
            """
        ).fetchall()
        by_set = {r["set_id"]: dict(r) for r in rows}
        cues_rows = self.conn.execute(
            "SELECT set_id, COUNT(*) AS cnt FROM set_tracklists GROUP BY set_id"
        ).fetchall()
        cues_by_set = {r["set_id"]: r["cnt"] for r in cues_rows}

        result: list[dict[str, Any]] = []
        for s in sets:
            m = by_set.get(s.set_id, {})
            total = int(m.get("total") or 0)
            pending = int(m.get("pending_cnt") or 0)
            review = int(m.get("review_cnt") or 0)
            favs_cnt = int(m.get("favs_cnt") or 0)
            dl_favs_cnt = int(m.get("dl_favs_cnt") or 0)
            undl = int(m.get("undownloaded_cnt") or 0)
            ready = (
                s.verdict != SetVerdict.ARCHIVED
                and s.verdict != SetVerdict.DELETED
                and not s.hide_ided
                and not s.hide_favs_downloaded
                and (
                    s.manual_done
                    or (
                        (total > 0 or s.no_download_set)
                        and pending == 0
                        and review == 0
                        and (s.no_download_set or (favs_cnt > 0 and undl == 0))
                    )
                )
            )
            result.append(
                {
                    "set": s,
                    "marks_count": total,
                    "confirmed_count": int(m.get("done_cnt") or 0),
                    "pending_count": pending,
                    "needs_review_count": review,
                    "favs_count": favs_cnt,
                    "downloaded_favs_count": dl_favs_cnt,
                    "undownloaded_count": 0 if s.no_download_set else undl,
                    "cues_count": int(cues_by_set.get(s.set_id) or 0),
                    "ready_to_archive": ready,
                }
            )
        return result

    def stats(self) -> dict[str, Any]:
        c = self.conn
        return {
            "sets_total": c.execute("SELECT COUNT(*) FROM sets").fetchone()[0],
            "sets_linked_local": c.execute("SELECT COUNT(*) FROM device_files").fetchone()[0],
            "sets_by_verdict": dict(
                c.execute("SELECT verdict, COUNT(*) FROM sets GROUP BY verdict").fetchall()
            ),
            "marks_total": c.execute("SELECT COUNT(*) FROM marks").fetchone()[0],
            "marks_by_rating": dict(
                c.execute("SELECT rating, COUNT(*) FROM marks GROUP BY rating").fetchall()
            ),
            "marks_by_status": dict(
                c.execute("SELECT status, COUNT(*) FROM marks GROUP BY status").fetchall()
            ),
            "tracks_total": c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0],
            "tracks_by_download_state": dict(
                c.execute(
                    "SELECT download_state, COUNT(*) FROM tracks GROUP BY download_state"
                ).fetchall()
            ),
            "cue_rows_total": c.execute("SELECT COUNT(*) FROM set_tracklists").fetchone()[0],
        }
