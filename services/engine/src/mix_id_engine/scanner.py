from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    DeviceFile,
    MixSet,
    SetTracklistCue,
    SetVerdict,
    TracklistStatus,
    utc_now_iso,
)
from mix_id_engine.parser import (
    classify_and_parse_credit,
    clean_text,
    extract_youtube_id,
    titles_match_safely,
)

MEDIA_EXTENSIONS = {".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".flac", ".wav", ".mov"}
SKIP_DIR_NAMES = {"mix-id", "Downloaded_Tracks", "node_modules", ".git", "__pycache__"}
CHUNK_SIZE = 65536  # 64 KB


def compute_fast_hash(path: Path) -> str:
    """Compute <2ms blake2b over file size + first 64KB + middle 64KB + last 64KB."""
    size = path.stat().st_size
    h = hashlib.blake2b(digest_size=16)
    h.update(size.to_bytes(8, "little"))
    with path.open("rb") as f:
        h.update(f.read(CHUNK_SIZE))
        if size > CHUNK_SIZE * 2:
            mid = max(0, (size // 2) - (CHUNK_SIZE // 2))
            f.seek(mid)
            h.update(f.read(CHUNK_SIZE))
        if size > CHUNK_SIZE:
            f.seek(max(0, size - CHUNK_SIZE))
            h.update(f.read(CHUNK_SIZE))
    return h.hexdigest()


@dataclass
class ProbeResult:
    duration_sec: int = 0
    title: str = ""
    artist: str = ""
    source_url: str = ""
    youtube_id: str = ""
    description: str = ""
    cues: list[tuple[int | None, int | None, str]] = field(default_factory=list)


def _extract_setlist_from_description(description: str) -> list[tuple[int | None, int | None, str]]:
    """Extract embedded SET LIST or timestamped tracklist lines from media description tags."""
    if not description:
        return []
    lines = [ln.strip() for ln in description.splitlines() if ln.strip()]
    cues: list[tuple[int | None, int | None, str]] = []
    in_setlist = False
    ts_line_re = re.compile(r"^(?:\[)?((?:\d{1,2}:)?\d{1,2}:\d{2})(?:\])?\s*[-–—]?\s*(.+)$")
    for ln in lines:
        if ln.upper() in {"SET LIST", "SETLIST", "TRACKLIST", "TRACK LIST"}:
            in_setlist = True
            continue
        if in_setlist:
            if ln.upper() in {"MUSICIANS", "CREDITS", "TEAM", "TINY DESK TEAM"}:
                break
            cues.append((None, None, ln.strip('"')))
            continue
        m = ts_line_re.match(ln)
        if m:
            from mix_id_engine.parser import ts_to_seconds

            cues.append((ts_to_seconds(m.group(1)), None, m.group(2).strip()))
    return cues


def probe_media_file(path: Path) -> ProbeResult:
    """Run ffprobe on a media file and extract duration, origin YouTube URL, chapters, and setlist."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_chapters",
        "-show_format",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip():
        yt_fallback = extract_youtube_id(path.name)
        return ProbeResult(title=clean_text(path.stem), youtube_id=yt_fallback)

    payload = json.loads(res.stdout)
    fmt = payload.get("format", {})
    tags = {k.lower(): str(v) for k, v in (fmt.get("tags") or {}).items()}

    duration_sec = int(float(fmt.get("duration") or 0))
    title = clean_text(tags.get("title") or path.stem)
    artist = clean_text(tags.get("artist") or "")
    comment = tags.get("comment", "")
    description = tags.get("description") or tags.get("synopsis") or ""

    source_url = ""
    for candidate in (comment, description):
        m = re.search(r"https?://[^\s<>\"']+", candidate)
        if m:
            source_url = m.group(0)
            break

    youtube_id = extract_youtube_id(source_url) or extract_youtube_id(path.name)
    if not source_url and youtube_id:
        source_url = f"https://www.youtube.com/watch?v={youtube_id}"

    cues: list[tuple[int | None, int | None, str]] = []
    for ch in payload.get("chapters") or []:
        ch_tags = ch.get("tags") or {}
        ch_title = clean_text(str(ch_tags.get("title") or ""))
        if ch_title:
            start = int(float(ch.get("start_time") or 0))
            end = int(float(ch.get("end_time") or 0)) or None
            cues.append((start, end, ch_title))

    if not cues:
        cues = _extract_setlist_from_description(description)

    return ProbeResult(
        duration_sec=duration_sec,
        title=title,
        artist=artist,
        source_url=source_url,
        youtube_id=youtube_id,
        description=description,
        cues=cues,
    )


def _iter_media_files(root: Path) -> list[Path]:
    found: list[Path] = []
    if not root.exists():
        return found

    stack = [root]
    while stack:
        curr = stack.pop()
        try:
            with os.scandir(curr) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith(".") or name in SKIP_DIR_NAMES:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        p = Path(entry.path)
                        if p.suffix.lower() in MEDIA_EXTENSIONS:
                            found.append(p)
        except PermissionError:
            continue
    return sorted(found)


def _best_title_match(db: MixDatabase, candidate_title: str, duration_sec: int) -> MixSet | None:
    if not candidate_title:
        return None
    best_score = 0.0
    best_set: MixSet | None = None
    for s in db.list_sets():
        # Do not fuzzy-merge a distinct existing file on disk into a set already bound to another live file
        df = db.get_device_file(s.set_id)
        if df is not None and Path(df.local_uri).exists():
            continue
        score = titles_match_safely(candidate_title, s.title)
        if score == 0.0:
            continue
        if s.duration_sec and duration_sec and abs(s.duration_sec - duration_sec) <= 5:
            score += 0.05
        if score > best_score:
            best_score = score
            best_set = s
    return best_set


def _import_media_file(
    db: MixDatabase,
    root: Path,
    path: Path,
    favs_subdir: str = "Favs",
) -> str:
    """Import or link a single media file. Returns 'skipped' | 'linked' | 'created'."""
    stat = path.stat()
    existing_df = db.get_device_file_by_uri(str(path))
    if (
        existing_df
        and existing_df.file_size == stat.st_size
        and existing_df.mtime_ns == stat.st_mtime_ns
    ):
        return "skipped"

    fast_hash = compute_fast_hash(path)
    probe = probe_media_file(path)
    try:
        rel_path = str(path.relative_to(root))
    except ValueError:
        rel_path = path.name
    in_favs = rel_path.startswith(f"{favs_subdir}/") or rel_path.startswith(f"{favs_subdir}\\")

    # 3-Tier Set-to-File Linker
    matched = db.find_set_by_fast_hash(fast_hash)
    if not matched and probe.youtube_id:
        yt_match = db.find_set_by_youtube_id(probe.youtube_id)
        if yt_match and (
            yt_match.duration_sec == 0
            or probe.duration_sec == 0
            or abs(yt_match.duration_sec - probe.duration_sec) <= 5
        ):
            matched = yt_match
    if not matched:
        matched = _best_title_match(db, probe.title or path.stem, probe.duration_sec)

    now = utc_now_iso()
    status = "linked" if matched else "created"
    if matched:
        new_verdict = matched.verdict
        if in_favs and new_verdict in {SetVerdict.LISTENING, SetVerdict.KEEP}:
            new_verdict = SetVerdict.AMAZING
        updated = matched.model_copy(
            update={
                "fast_hash": fast_hash,
                "local_rel_path": rel_path,
                "duration_sec": matched.duration_sec or probe.duration_sec,
                "source_url": matched.source_url or probe.source_url,
                "youtube_id": matched.youtube_id or probe.youtube_id,
                "verdict": new_verdict,
                "updated_at": now,
            }
        )
        db.upsert_set(updated)
        target_set = updated
    else:
        target_set = MixSet(
            title=probe.title or clean_text(path.stem),
            artist=probe.artist,
            source_url=probe.source_url,
            youtube_id=probe.youtube_id,
            fast_hash=fast_hash,
            local_rel_path=rel_path,
            duration_sec=probe.duration_sec,
            verdict=SetVerdict.AMAZING if in_favs else SetVerdict.LISTENING,
            tracklist_status=TracklistStatus.COMPLETE if probe.cues else TracklistStatus.NONE,
            tracklist_source_url=probe.source_url if probe.cues else "",
            created_at=now,
            updated_at=now,
        )
        db.upsert_set(target_set)

    db.upsert_device_file(
        DeviceFile(
            set_id=target_set.set_id,
            local_uri=str(path),
            file_size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            fast_hash=fast_hash,
        )
    )

    if probe.cues and not db.get_set_tracklist(target_set.set_id):
        cue_objs: list[SetTracklistCue] = []
        for idx, (c_start, c_end, raw_entry) in enumerate(probe.cues):
            parsed = classify_and_parse_credit(raw_entry)
            cue_objs.append(
                SetTracklistCue(
                    set_id=target_set.set_id,
                    cue_index=idx,
                    cue_start_sec=c_start,
                    cue_end_sec=c_end,
                    raw_entry=raw_entry,
                    parsed_artist=parsed.artist,
                    parsed_title=parsed.title,
                    track_kind=parsed.track_kind,
                    is_overlay_w=parsed.is_overlay_w,
                    source_url=probe.source_url,
                )
            )
        db.replace_set_tracklist(target_set.set_id, cue_objs)

    return status


def preview_folder(
    db: MixDatabase, folder_path: str, favs_subdir: str = "Favs"
) -> list[dict[str, object]]:
    """Inspect a folder without modifying the DB so the user can choose which files to import."""
    root = Path(folder_path).expanduser().resolve()
    items: list[dict[str, object]] = []
    for path in _iter_media_files(root):
        stat = path.stat()
        rel_path = str(path.relative_to(root))
        in_favs = rel_path.startswith(f"{favs_subdir}/") or rel_path.startswith(f"{favs_subdir}\\")
        existing_df = db.get_device_file_by_uri(str(path))
        matched_set = db.get_set(existing_df.set_id) if existing_df else None
        if not matched_set:
            fhash = compute_fast_hash(path)
            matched_set = db.find_set_by_fast_hash(fhash)
        items.append(
            {
                "path": str(path),
                "rel_path": rel_path,
                "filename": path.name,
                "size_mb": round(stat.st_size / (1024 * 1024), 1),
                "in_favs": in_favs,
                "already_imported": matched_set is not None,
                "existing_set_id": matched_set.set_id if matched_set else "",
            }
        )
    return items


def import_selected_files(
    db: MixDatabase, root_path: str, file_paths: list[str], favs_subdir: str = "Favs"
) -> dict[str, int]:
    """Import only the user-selected file paths from a folder."""
    root = Path(root_path).expanduser().resolve()
    counts = {"scanned": 0, "skipped_unchanged": 0, "created_sets": 0, "linked_existing": 0}
    for fp in file_paths:
        p = Path(fp).expanduser().resolve()
        if not p.is_file():
            continue
        counts["scanned"] += 1
        outcome = _import_media_file(db, root, p, favs_subdir=favs_subdir)
        if outcome == "skipped":
            counts["skipped_unchanged"] += 1
        elif outcome == "linked":
            counts["linked_existing"] += 1
        else:
            counts["created_sets"] += 1
    return counts


def scan_watch_roots(
    db: MixDatabase,
    watch_roots: list[str],
    favs_subdir: str = "Favs",
) -> dict[str, int]:
    """Scan configured Watch Roots incrementally and link files via 3-tier matching."""
    scanned = 0
    skipped_unchanged = 0
    created_sets = 0
    linked_existing = 0

    for root_str in watch_roots:
        root = Path(root_str).expanduser().resolve()
        for path in _iter_media_files(root):
            scanned += 1
            outcome = _import_media_file(db, root, path, favs_subdir=favs_subdir)
            if outcome == "skipped":
                skipped_unchanged += 1
            elif outcome == "linked":
                linked_existing += 1
            else:
                created_sets += 1

    return {
        "scanned": scanned,
        "skipped_unchanged": skipped_unchanged,
        "created_sets": created_sets,
        "linked_existing": linked_existing,
    }
