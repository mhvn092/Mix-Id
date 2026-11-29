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
    cfg: AppConfig, db: MixDatabase, mix: MixSet, mark: Mark
) -> list[Candidate]:
    """Run Stages 0-3 (Local Probe -> YouTube API/yt-dlp -> Set DBs -> FFmpeg+Shazam/AcoustID)."""
    found: list[Candidate] = []

    # Stage 0 / cached cues
    cues = db.get_set_tracklist(mix.set_id)

    if not cues and mix.tracklist_status != TracklistStatus.NOT_FOUND:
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
    df = db.get_device_file(mix.set_id)
    if (not found or all(c.track_kind.value == "UNRELEASED_ID" for c in found)) and df:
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

    for cand in found:
        db.add_candidate(cand)

    if found:
        new_status = MarkStatus.NEEDS_REVIEW
    else:
        # Stage 4 handoff: queue asynchronously for the Windows Ollama + SearXNG worker
        new_status = MarkStatus.AI_QUEUED

    db.upsert_mark(mark.model_copy(update={"status": new_status, "updated_at": utc_now_iso()}))
    return found
