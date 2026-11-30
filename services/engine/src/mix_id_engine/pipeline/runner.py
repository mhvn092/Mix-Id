from __future__ import annotations

import asyncio
from pathlib import Path

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    Candidate,
    Mark,
    MarkStatus,
    MixSet,
    SetTracklistCue,
    StageSource,
    TracklistStatus,
    utc_now_iso,
)
from mix_id_engine.parser import classify_and_parse_credit
from mix_id_engine.pipeline.fingerprint_stage import fingerprint_audio_slice
from mix_id_engine.pipeline.previews import fetch_preview
from mix_id_engine.pipeline.scrapers_stage import search_mixes_wiki, search_setlist_fm
from mix_id_engine.pipeline.slicer import compute_probe_windows, slice_snippet
from mix_id_engine.pipeline.youtube_stage import (
    fetch_youtube_cues_with_status,
    resolve_cues_with_transition_window,
)


async def resolve_mark_stages_0_to_3(
    cfg: AppConfig,
    db: MixDatabase,
    mix: MixSet,
    mark: Mark,
    *,
    allow_remote_tracklist: bool = True,
    allow_shazam: bool = True,
    skip_tracklist: bool = False,
) -> list[Candidate]:
    """Run Stages 0-3 (Local Probe -> YouTube API/yt-dlp -> Set DBs -> FFmpeg+Shazam/AcoustID)."""
    found: list[Candidate] = []

    # Stage 0 / cached cues
    cues = [] if skip_tracklist else db.get_set_tracklist(mix.set_id)

    if (
        not skip_tracklist
        and allow_remote_tracklist
        and not cues
        and mix.tracklist_status != TracklistStatus.NOT_FOUND
    ):
        yt_net_err = False
        # Stage 1: Origin YouTube API / yt-dlp
        if mix.youtube_id or mix.source_url:
            cues, yt_net_err = await asyncio.to_thread(
                fetch_youtube_cues_with_status, cfg, mix.set_id, mix.youtube_id, mix.source_url
            )
            if cues:
                db.replace_set_tracklist(mix.set_id, cues)
                db.upsert_set(
                    mix.model_copy(
                        update={
                            "tracklist_status": TracklistStatus.COMPLETE,
                            "tracklist_source_url": mix.source_url,
                            "updated_at": utc_now_iso(),
                        }
                    )
                )

        # Stage 2: Specialist set databases (mixes.wiki / Setlist.fm)
        if not cues:
            cues = await search_mixes_wiki(mix.set_id, mix.title)
            if not cues and mix.artist:
                cues = await search_setlist_fm(cfg, mix.set_id, mix.artist)
            if cues:
                db.replace_set_tracklist(mix.set_id, cues)
                db.upsert_set(
                    mix.model_copy(
                        update={
                            "tracklist_status": TracklistStatus.COMPLETE,
                            "tracklist_source_url": cues[0].source_url,
                            "updated_at": utc_now_iso(),
                        }
                    )
                )
            elif not yt_net_err:
                db.upsert_set(
                    mix.model_copy(
                        update={
                            "tracklist_status": TracklistStatus.NOT_FOUND,
                            "updated_at": utc_now_iso(),
                        }
                    )
                )

    hits = resolve_cues_with_transition_window(cues, mark.start_sec, window_sec=45)
    for rank, hit in enumerate(hits, start=1):
        parsed = classify_and_parse_credit(hit.cue.raw_entry)
        prev = await fetch_preview(parsed.artist, parsed.title)
        found.append(
            Candidate(
                mark_id=mark.mark_id,
                rank=rank,
                confidence=hit.confidence,
                stage_source=StageSource.YT_API_COMMENTS if mix.youtube_id else StageSource.MIXES_WIKI,
                raw_credit=hit.cue.raw_entry,
                artist=parsed.artist,
                title=parsed.title,
                mix_name=parsed.mix_name,
                track_kind=parsed.track_kind,
                mashup_parts=parsed.mashup_parts,
                preview_url=prev.preview_url,
                preview_provider=prev.provider,
                external_url=hit.cue.source_url or prev.external_url,
                evidence_text=f"Cue @ {hit.cue.cue_start_sec}s (±{hit.proximity_sec}s)",
            )
        )

    # Stage 3: Physical ±10s Audio Slicing + Shazam / AcoustID
    cue_count = len(found)
    df = db.get_device_file(mix.set_id)
    if allow_shazam and (not found or all(c.track_kind.value == "UNRELEASED_ID" for c in found)) and df:
        media_path = Path(df.local_uri)
        if media_path.exists():
            windows = compute_probe_windows(mark.start_sec, mix.duration_sec)
            for idx, win in enumerate(windows):
                opus_out = (
                    cfg.snippets_dir / f"{mark.mark_id}.opus" if idx == 0 else None
                )
                wav_out = cfg.snippets_dir / f"{mark.mark_id}_{win.label}.wav"
                slice_snippet(
                    media_path,
                    win.start_sec,
                    win.end_sec,
                    out_opus=opus_out,
                    out_wav=wav_out,
                )
                fp_matches = await fingerprint_audio_slice(cfg, wav_out)
                wav_out.unlink(missing_ok=True)
                if fp_matches:
                    for fp in fp_matches:
                        prev = await fetch_preview(fp.artist, fp.title)
                        found.append(
                            Candidate(
                                mark_id=mark.mark_id,
                                rank=len(found) + 1,
                                confidence=fp.confidence,
                                stage_source=fp.stage_source,
                                raw_credit=f"{fp.artist} - {fp.title}",
                                artist=fp.artist,
                                title=fp.title,
                                preview_url=prev.preview_url,
                                preview_provider=prev.provider,
                                external_url=fp.external_url or prev.external_url,
                                evidence_text=f"{win.label}: {fp.evidence_text}",
                            )
                        )
                    break

    removed = db.replace_tracklist_candidates(mark.mark_id, found[:cue_count]) if cues else 0
    for cand in found[cue_count:]:
        db.add_candidate(cand)

    if found:
        new_status = MarkStatus.NEEDS_REVIEW
    elif skip_tracklist and mark.status in {MarkStatus.UNRELEASED_ID, MarkStatus.CONFIRMED, MarkStatus.NEEDS_REVIEW}:
        return []
    elif not allow_shazam:
        if not removed or mark.status != MarkStatus.NEEDS_REVIEW or db.list_candidates(mark.mark_id):
            return []
        new_status = MarkStatus.UNIDENTIFIED
    else:
        # Stage 4 handoff: queue asynchronously for the Windows Ollama + SearXNG worker
        new_status = MarkStatus.AI_QUEUED

    db.upsert_mark(mark.model_copy(update={"status": new_status, "updated_at": utc_now_iso()}))
    return found


async def ensure_set_tracklist(
    cfg: AppConfig, db: MixDatabase, mix: MixSet, *, force: bool = False
) -> tuple[list[SetTracklistCue], str]:
    """Fetch and cache full tracklist cues for a set once (YouTube -> mixes.wiki -> setlist.fm)."""
    cues = db.get_set_tracklist(mix.set_id)
    if cues and not force:
        return cues, ""
    if not force and mix.tracklist_status == TracklistStatus.NOT_FOUND:
        return [], ""

    errors: list[str] = []
    if mix.youtube_id or mix.source_url:
        cues, yt_err = await asyncio.to_thread(
            fetch_youtube_cues_with_status, cfg, mix.set_id, mix.youtube_id, mix.source_url
        )
        if yt_err:
            errors.append(str(yt_err) if isinstance(yt_err, str) else "YouTube lookup failed")

    if not cues:
        try:
            cues = await search_mixes_wiki(mix.set_id, mix.title)
        except Exception as exc:
            errors.append(f"mixes.wiki error: {exc}")
        if not cues and mix.artist:
            try:
                cues = await search_setlist_fm(cfg, mix.set_id, mix.artist)
            except Exception as exc:
                errors.append(f"setlist.fm error: {exc}")

    if cues:
        db.replace_set_tracklist(mix.set_id, cues)
        tl_status = TracklistStatus.COMPLETE if len(cues) >= 5 else TracklistStatus.PARTIAL
        db.upsert_set(mix.model_copy(update={"tracklist_status": tl_status, "updated_at": utc_now_iso()}))
        return cues, "; ".join(errors)

    if not errors:
        db.upsert_set(
            mix.model_copy(update={"tracklist_status": TracklistStatus.NOT_FOUND, "updated_at": utc_now_iso()})
        )
    return [], "; ".join(errors)


async def apply_cues_to_pending_marks(cfg: AppConfig, db: MixDatabase, mix: MixSet) -> int:
    """Match all PENDING/UNIDENTIFIED marks on a set against its cached tracklist cues."""
    if not db.get_set_tracklist(mix.set_id):
        return 0
    matched = 0
    for m in db.list_marks(set_id=mix.set_id):
        if m.status.value not in ("PENDING", "UNIDENTIFIED", "NEEDS_REVIEW", "AI_QUEUED"):
            continue
        cands = await resolve_mark_stages_0_to_3(
            cfg, db, mix, m, allow_remote_tracklist=False, allow_shazam=False
        )
        if cands:
            matched += 1
    return matched


async def resolve_all_pending_for_set(cfg: AppConfig, db: MixDatabase, mix: MixSet) -> dict[str, object]:
    """Fetch tracklist once for the set, then resolve all PENDING/UNIDENTIFIED marks."""
    errors: list[str] = []
    cues, cue_err = await ensure_set_tracklist(cfg, db, mix, force=False)
    if cue_err and not cues:
        errors.append(cue_err)

    refreshed_mix = db.get_set(mix.set_id) or mix
    pending = [
        m
        for m in db.list_marks(set_id=mix.set_id)
        if m.status.value in ("PENDING", "UNIDENTIFIED")
    ]
    needs_review = 0
    ai_queued = 0
    processed = 0

    for m in pending:
        processed += 1
        try:
            await resolve_mark_stages_0_to_3(
                cfg,
                db,
                refreshed_mix,
                m,
                allow_remote_tracklist=False,
                allow_shazam=True,
            )
            updated = db.get_mark(m.mark_id)
            if updated and updated.status == MarkStatus.NEEDS_REVIEW:
                needs_review += 1
            elif updated and updated.status == MarkStatus.AI_QUEUED:
                ai_queued += 1
        except Exception as exc:
            errors.append(f"{m.raw_label or m.start_sec}: {exc}")

    return {
        "cues_found": len(cues),
        "processed": processed,
        "needs_review": needs_review,
        "ai_queued": ai_queued,
        "errors": errors,
    }


async def _fp_matches_to_candidates(
    mark_id: str,
    win_label: str,
    fp_matches: list[object],
    start_rank: int = 1,
) -> list[Candidate]:
    created: list[Candidate] = []
    for idx, fp in enumerate(fp_matches, start=start_rank):
        prev = await fetch_preview(fp.artist, fp.title)  # type: ignore[attr-defined]
        created.append(
            Candidate(
                mark_id=mark_id,
                rank=idx,
                confidence=fp.confidence,  # type: ignore[attr-defined]
                stage_source=fp.stage_source,  # type: ignore[attr-defined]
                raw_credit=f"{fp.artist} - {fp.title}",  # type: ignore[attr-defined]
                artist=fp.artist,  # type: ignore[attr-defined]
                title=fp.title,  # type: ignore[attr-defined]
                preview_url=prev.preview_url,
                preview_provider=prev.provider,
                external_url=fp.external_url or prev.external_url,  # type: ignore[attr-defined]
                evidence_text=f"{win_label}: {fp.evidence_text}",  # type: ignore[attr-defined]
            )
        )
    return created


async def reslice_and_fingerprint_mark(
    cfg: AppConfig, db: MixDatabase, mix: MixSet, mark: Mark, offset_shift_sec: int = 20
) -> tuple[list[Candidate], str]:
    """Slice a shifted window from the local set file and re-run Stage 3 fingerprinting."""
    df = db.get_device_file(mix.set_id)
    if not df or not Path(df.local_uri).exists():
        return [], "No local audio/video file linked for re-slicing."
    center = max(0, mark.start_sec + offset_shift_sec)
    if mix.duration_sec > 0:
        center = min(max(0, mix.duration_sec - 10), center)
    opus_out = cfg.snippets_dir / f"{mark.mark_id}.opus"
    wav_out = cfg.snippets_dir / f"{mark.mark_id}_reslice.wav"
    slice_snippet(
        Path(df.local_uri),
        max(0, center - 10),
        center + 10,
        out_opus=opus_out,
        out_wav=wav_out,
    )
    fp_matches = await fingerprint_audio_slice(cfg, wav_out)
    wav_out.unlink(missing_ok=True)
    if not fp_matches:
        return [], f"No fingerprint match found in shifted window around {center}s."

    existing_count = len(db.list_candidates(mark.mark_id))
    cands = await _fp_matches_to_candidates(
        mark.mark_id, f"reslice({offset_shift_sec:+d}s)", fp_matches, start_rank=existing_count + 1
    )
    for cand in cands:
        db.add_candidate(cand)
    db.upsert_mark(
        mark.model_copy(update={"status": MarkStatus.NEEDS_REVIEW, "updated_at": utc_now_iso()})
    )
    return cands, ""


async def recheck_id_watchlist(
    cfg: AppConfig, db: MixDatabase, limit: int = 25
) -> dict[str, object]:
    """Re-probe UNRELEASED_ID marks & WATCHLIST_ID tracks via cached snippets/local files."""
    import subprocess

    id_marks = db.list_marks(status=MarkStatus.UNRELEASED_ID)[:limit]
    checked = 0
    newly_identified = 0
    errors: list[str] = []

    for mark in id_marks:
        mix = db.get_set(mark.set_id)
        if not mix:
            continue
        wav_out = cfg.snippets_dir / f"{mark.mark_id}_idcheck.wav"
        opus_cached = cfg.snippets_dir / f"{mark.mark_id}.opus"
        df = db.get_device_file(mix.set_id)
        try:
            if df and Path(df.local_uri).exists():
                slice_snippet(
                    Path(df.local_uri),
                    max(0, mark.start_sec - 10),
                    mark.start_sec + 10,
                    out_wav=wav_out,
                )
            elif opus_cached.exists():
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(opus_cached), "-ar", "44100", "-ac", "2", str(wav_out)],
                    capture_output=True,
                    check=True,
                )
            else:
                continue

            checked += 1
            fp_matches = await fingerprint_audio_slice(cfg, wav_out)
            if mark.confirmed_track_id:
                db.conn.execute(
                    "UPDATE tracks SET last_id_check_at = ? WHERE track_id = ?",
                    (utc_now_iso(), mark.confirmed_track_id),
                )
                db.conn.commit()
            if fp_matches:
                cands = await _fp_matches_to_candidates(
                    mark.mark_id,
                    "watchlist_recheck",
                    fp_matches,
                    start_rank=len(db.list_candidates(mark.mark_id)) + 1,
                )
                for cand in cands:
                    db.add_candidate(cand)
                db.upsert_mark(
                    mark.model_copy(
                        update={"status": MarkStatus.NEEDS_REVIEW, "updated_at": utc_now_iso()}
                    )
                )
                newly_identified += 1
        except Exception as exc:
            errors.append(f"{mark.raw_label or mark.start_sec}: {exc}")
        finally:
            wav_out.unlink(missing_ok=True)

    return {
        "checked": checked,
        "newly_identified": newly_identified,
        "errors": errors,
    }
