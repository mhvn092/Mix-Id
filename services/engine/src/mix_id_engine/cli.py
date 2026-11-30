from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from mix_id_engine.api import create_app
from mix_id_engine.config import load_config
from mix_id_engine.db import MixDatabase
from mix_id_engine.gdoc_importer import import_gdoc_body_json
from mix_id_engine.models import DownloadState, MarkStatus, SetVerdict
from mix_id_engine.pipeline.ai_worker_stage import run_windows_ai_investigation
from mix_id_engine.pipeline.runner import recheck_id_watchlist, resolve_mark_stages_0_to_3
from mix_id_engine.pipeline.slicer import slice_snippet
from mix_id_engine.scanner import scan_watch_roots
from mix_id_engine.sheets_sync import (
    load_or_login_google_credentials,
    sync_with_snippet_upload,
)
from mix_id_engine.soulseek import export_soulseek_csv, run_sldl_batch
from mix_id_engine.triage import move_amazing_set_to_favs, safe_trash_deleted_set

app = typer.Typer(help="Mix-ID Companion Engine CLI")
console = Console()


@app.command()
def scan(
    root: Annotated[list[str] | None, typer.Option("--root", help="Watch root directory")] = None,
) -> None:
    """Scan configured Watch Roots incrementally via ffprobe + <2ms fast_hash."""
    cfg = load_config()
    roots = root or cfg.watch_roots
    db = MixDatabase(cfg.db_path)
    try:
        res = scan_watch_roots(db, roots, favs_subdir=cfg.favs_subdir)
        console.print("[green]Watch-root scan complete:[/green]", res)
    finally:
        db.close()


@app.command("import-gdoc")
def import_gdoc(body_json_path: Path) -> None:
    """Import exported Google Doc Body JSON losslessly into local SQLite."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        payload = json.loads(body_json_path.read_text(encoding="utf-8"))
        res = import_gdoc_body_json(db, payload)
        console.print("[green]Google Doc import complete:[/green]", res)
    finally:
        db.close()


@app.command()
def stats() -> None:
    """Print database summary counts."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        s = db.stats()
        table = Table(title="Mix-ID Database Stats")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="bold white")
        for k, v in s.items():
            table.add_row(k, str(v))
        console.print(table)
    finally:
        db.close()


@app.command()
def sets(
    verdict: Annotated[SetVerdict | None, typer.Option("--verdict")] = None,
) -> None:
    """List sets in the local database."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        items = db.list_sets(verdict=verdict)
        table = Table(title=f"Sets ({len(items)})")
        table.add_column("ID", style="dim")
        table.add_column("Verdict")
        table.add_column("Title")
        table.add_column("Local File")
        for item in items[:50]:
            table.add_row(
                item.set_id[:8],
                item.verdict.value,
                item.title[:55],
                item.local_rel_path[:40],
            )
        console.print(table)
    finally:
        db.close()


@app.command()
def resolve(limit: int = typer.Option(20, "--limit")) -> None:
    """Run Stages 0-3 (Metadata -> YouTube/DBs -> FFmpeg+Shazam) on PENDING marks."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)

    async def _run() -> None:
        all_pending = db.list_marks(status=MarkStatus.PENDING)
        # Prioritize marks that have a linked local file or YouTube/source URL, highest rating first
        all_pending.sort(
            key=lambda m: (
                0 if db.get_device_file(m.set_id) else 1,
                -m.rating,
                m.start_sec,
            )
        )
        for mark in all_pending[:limit]:
            mix = db.get_set(mark.set_id)
            if not mix:
                continue
            cands = await resolve_mark_stages_0_to_3(cfg, db, mix, mark)
            summary = f"{cands[0].artist} - {cands[0].title}" if cands else "AI_QUEUED"
            console.print(f"[cyan]{mix.title[:35]}[/cyan] @ {mark.raw_label}: {summary}")
            console.file.flush()

    try:
        asyncio.run(_run())
    finally:
        db.close()


@app.command("ai-worker")
def ai_worker(limit: int = typer.Option(10, "--limit")) -> None:
    """Run Stage 4 (Windows-only Ollama + SearXNG) on AI_QUEUED marks."""
    cfg = load_config()
    if not cfg.ai_worker.enabled:
        console.print("[yellow]ai_worker.enabled is false in config.toml (Windows-only).[/yellow]")
        raise typer.Exit(code=1)
    db = MixDatabase(cfg.db_path)

    async def _run() -> None:
        queued = db.list_marks(status=MarkStatus.AI_QUEUED)[:limit]
        for mark in queued:
            mix = db.get_set(mark.set_id)
            if not mix:
                continue
            status, cands = await run_windows_ai_investigation(cfg, mix, mark)
            for c in cands:
                db.add_candidate(c)
            db.upsert_mark(mark.model_copy(update={"status": status}))
            console.print(f"[cyan]{mix.title}[/cyan] @ {mark.raw_label} -> {status.value}")

    try:
        asyncio.run(_run())
    finally:
        db.close()


@app.command("slice-test")
def slice_test(
    set_id_prefix: str,
    center_sec: int = typer.Option(60, "--sec"),
) -> None:
    """Smoke-test slicing a ±10s Opus snippet from a matched local set file."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        mix = next((s for s in db.list_sets() if s.set_id.startswith(set_id_prefix)), None)
        if not mix:
            console.print(f"[red]No set matching prefix {set_id_prefix}[/red]")
            raise typer.Exit(code=1)
        df = db.get_device_file(mix.set_id)
        if not df:
            console.print("[red]Set has no linked local file.[/red]")
            raise typer.Exit(code=1)
        out = cfg.snippets_dir / f"smoke_{mix.set_id[:8]}_{center_sec}.opus"
        slice_snippet(Path(df.local_uri), max(0, center_sec - 10), center_sec + 10, out_opus=out)
        console.print(f"[green]Created snippet:[/green] {out} ({out.stat().st_size} bytes)")
    finally:
        db.close()


@app.command("sldl-export")
def sldl_export(
    out: Annotated[Path | None, typer.Option("--out")] = None,
) -> None:
    """Export QUEUED ** and *** tracks into an sldl-compatible CSV."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        out_path = out or (cfg.resolved_data_dir / "sldl_queue.csv")
        tracks = export_soulseek_csv(db, out_path)
        console.print(f"[green]Exported {len(tracks)} queued tracks to {out_path}[/green]")
    finally:
        db.close()


@app.command("sldl-run")
def sldl_run() -> None:
    """Run sldl batch downloads for QUEUED tracks and update Mix-ID-Favorites.m3u8."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        res = run_sldl_batch(cfg, db)
        console.print("[green]Soulseek batch finished:[/green]", res)
    finally:
        db.close()


@app.command()
def triage(
    set_id_prefix: str,
    action: str = typer.Argument(..., help="amazing | trash"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    """Move an AMAZING set to Favs/ or safely trash a DELETE set."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        mix = next((s for s in db.list_sets() if s.set_id.startswith(set_id_prefix)), None)
        if not mix:
            raise typer.Exit(code=1)
        if action == "amazing":
            dest = move_amazing_set_to_favs(cfg, db, mix.set_id)
            console.print(f"[green]Moved to Favs:[/green] {dest}")
        elif action == "trash":
            ok, msg = safe_trash_deleted_set(db, mix.set_id, force=force)
            console.print(f"{'[green]' if ok else '[red]'}{msg}")
    finally:
        db.close()


@app.command("auth-login")
def auth_login() -> None:
    """Sign in via Google OAuth 2.0 loopback flow for Sheets, Drive & YouTube Data API v3."""
    cfg = load_config()
    load_or_login_google_credentials(cfg, interactive=True)
    console.print(f"[green]Saved Google OAuth token to {cfg.token_path}[/green]")


@app.command()
def sync() -> None:
    """Run two-way sync between local SQLite and Google Sheets."""
    cfg = load_config()
    creds = load_or_login_google_credentials(cfg, interactive=False)
    if not creds:
        console.print("[red]Not signed in. Run `mix-id auth-login` first.[/red]")
        raise typer.Exit(code=1)
    db = MixDatabase(cfg.db_path)
    try:
        res = sync_with_snippet_upload(cfg, db, creds)
        console.print("[green]Sheets sync complete:[/green]", res)
    finally:
        db.close()


@app.command()
def serve() -> None:
    """Start the FastAPI companion engine + mDNS LAN server."""
    cfg = load_config()
    uvicorn.run(create_app(cfg), host=cfg.server.host, port=cfg.server.port)


@app.command("app")
def launch_app() -> None:
    """Start the companion engine and open Mix-ID in a standalone desktop app window."""
    cfg = load_config()
    url = f"http://127.0.0.1:{cfg.server.port}"

    def _open_window() -> None:
        time.sleep(1.0)
        for browser in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            bin_path = shutil.which(browser)
            if bin_path:
                subprocess.Popen([bin_path, f"--app={url}"])
                return
        webbrowser.open(url)

    threading.Thread(target=_open_window, daemon=True).start()
    uvicorn.run(create_app(cfg), host=cfg.server.host, port=cfg.server.port)


@app.command("tracks")
def tracks_cmd(
    state: Annotated[DownloadState | None, typer.Option("--state")] = None,
) -> None:
    """List canonical tracks."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        rows = db.list_tracks(download_state=state)
        table = Table(title=f"Tracks ({len(rows)})")
        table.add_column("Rating")
        table.add_column("State")
        table.add_column("Kind")
        table.add_column("Query")
        for t in rows[:50]:
            table.add_row("*" * t.max_rating or "0", t.download_state.value, t.track_kind.value, t.soulseek_query or f"{t.canonical_artist} - {t.canonical_title}")
        console.print(table)
    finally:
        db.close()


@app.command("check-ids")
def check_ids_cmd(limit: int = typer.Option(25, "--limit")) -> None:
    """Re-probe UNRELEASED_ID marks against cached snippets/files to detect new releases."""
    cfg = load_config()
    db = MixDatabase(cfg.db_path)
    try:
        res = asyncio.run(recheck_id_watchlist(cfg, db, limit=limit))
        console.print("[green]ID Watchlist check complete:[/green]", res)
    finally:
        db.close()


if __name__ == "__main__":
    app()
