from __future__ import annotations

import socket
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from zeroconf import ServiceInfo, Zeroconf

from mix_id_engine.config import AppConfig, load_config
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    DownloadState,
    Mark,
    MarkStatus,
    MixSet,
    SetVerdict,
    TrackKind,
    utc_now_iso,
)
from mix_id_engine.pipeline.runner import resolve_mark_stages_0_to_3
from mix_id_engine.pipeline.slicer import slice_snippet
from mix_id_engine.scanner import scan_watch_roots
from mix_id_engine.sheets_sync import GoogleSheetsSync, load_or_login_google_credentials


class CreateSetRequest(BaseModel):
    title: str
    artist: str = ""
    source_url: str = ""


class CreateMarkRequest(BaseModel):
    start_sec: int
    end_sec: int | None = None
    raw_label: str = ""
    rating: int = 0
    user_note: str = ""
    created_device: str = "client"


class ConfirmMarkRequest(BaseModel):
    artist: str
    title: str
    mix_name: str = ""
    track_kind: TrackKind = TrackKind.RELEASED
    skip_download: bool = False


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
    zc_holder: dict[str, object] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if app_cfg.server.enable_mdns:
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
        yield
        zc = zc_holder.get("zc")
        info = zc_holder.get("info")
        if isinstance(zc, Zeroconf) and isinstance(info, ServiceInfo):
            zc.unregister_service(info)
            zc.close()
        db.close()

    app = FastAPI(title="Mix-ID Companion Engine", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "device": app_cfg.device_name, "stats": db.stats()}

    @app.get("/sets")
    def list_sets(verdict: SetVerdict | None = None) -> list[MixSet]:
        return db.list_sets(verdict=verdict)

    @app.post("/sets")
    def create_set(req: CreateSetRequest) -> MixSet:
        s = MixSet(title=req.title, artist=req.artist, source_url=req.source_url)
        db.upsert_set(s)
        return s

    @app.get("/sets/{set_id}")
    def get_set(set_id: str) -> dict[str, object]:
        s = db.get_set(set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Set not found")
        return {
            "set": s,
            "marks": db.list_marks(set_id=set_id),
            "tracklist": db.get_set_tracklist(set_id),
        }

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

    @app.post("/marks/{mark_id}/resolve")
    async def resolve_mark(mark_id: str) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        s = db.get_set(m.set_id)
        if not s:
            raise HTTPException(status_code=404, detail="Parent set not found")
        cands = await resolve_mark_stages_0_to_3(app_cfg, db, s, m)
        return {"mark": db.get_mark(mark_id), "candidates": cands}

    @app.post("/marks/{mark_id}/confirm")
    def confirm_mark(mark_id: str, req: ConfirmMarkRequest) -> dict[str, object]:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        s = db.get_set(m.set_id)
        track = db.upsert_canonical_track(
            artist=req.artist,
            title=req.title,
            mix_or_version=req.mix_name,
            track_kind=req.track_kind,
            rating=m.rating,
            no_download_set=bool(s.no_download_set) if s else False,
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
        return {"mark": updated, "track": db.get_track(track.track_id)}

    @app.get("/marks/{mark_id}/snippet")
    def get_snippet(mark_id: str, offset_sec: int = 0) -> FileResponse:
        m = db.get_mark(mark_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mark not found")
        opus_path = app_cfg.snippets_dir / f"{mark_id}.opus"
        if offset_sec != 0 or not opus_path.exists():
            df = db.get_device_file(m.set_id)
            if not df or not Path(df.local_uri).exists():
                raise HTTPException(status_code=404, detail="Snippet and source file unavailable")
            center = max(0, m.start_sec + offset_sec)
            slice_snippet(
                Path(df.local_uri),
                max(0, center - 10),
                center + 10,
                out_opus=opus_path,
            )
        return FileResponse(path=opus_path, media_type="audio/ogg")

    @app.get("/tracks")
    def list_tracks(download_state: DownloadState | None = None):
        return db.list_tracks(download_state=download_state)

    @app.post("/scan")
    def trigger_scan() -> dict[str, int]:
        return scan_watch_roots(db, app_cfg.watch_roots, app_cfg.favs_subdir)

    @app.post("/sync")
    def trigger_sync() -> dict[str, int]:
        creds = load_or_login_google_credentials(app_cfg, interactive=False)
        if not creds:
            raise HTTPException(status_code=401, detail="Not signed into Google OAuth")
        syncer = GoogleSheetsSync(app_cfg, creds)
        return syncer.sync_all(db)

    return app
