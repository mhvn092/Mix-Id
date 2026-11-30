from __future__ import annotations

import re
from dataclasses import dataclass

from googleapiclient.discovery import build
from yt_dlp import YoutubeDL

from mix_id_engine.config import AppConfig
from mix_id_engine.models import SetTracklistCue
from mix_id_engine.parser import classify_and_parse_credit, ts_to_seconds

_TS_LINE_RE = re.compile(
    r"^\s*(?:\d{1,3}[\).]\s*)?(?:\[)?((?:\d{1,2}:)?\d{1,2}:\d{2})(?:\])?\s*[-–—:]?\s*(.+)$"
)
_ANY_TS_RE = re.compile(r"\b(?:\d{1,2}:)?\d{1,2}:\d{2}\b")


@dataclass
class TracklistHit:
    cue: SetTracklistCue
    proximity_sec: int
    confidence: float


def score_tracklist_comment(text: str, *, is_pinned: bool = False, likes: int = 0) -> float:
    """Score comments to identify the 'Tracklist Hero' comment."""
    ts_count = len(_ANY_TS_RE.findall(text))
    if ts_count < 2:
        return 0.0
    score = ts_count * 2.0
    if is_pinned:
        score += 10.0
    if "tracklist" in text.lower() or "setlist" in text.lower():
        score += 4.0
    score += min(5.0, likes / 100.0)
    return score


def parse_tracklist_text_block(set_id: str, text: str, source_url: str) -> list[SetTracklistCue]:
    """Parse timestamped lines from a YouTube description or Tracklist Hero comment."""
    cues: list[SetTracklistCue] = []
    for line in text.splitlines():
        m = _TS_LINE_RE.match(line.strip())
        if not m:
            continue
        start_sec = ts_to_seconds(m.group(1))
        raw_entry = m.group(2).strip()
        if not raw_entry or len(raw_entry) < 2:
            continue
        parsed = classify_and_parse_credit(raw_entry)
        cues.append(
            SetTracklistCue(
                set_id=set_id,
                cue_index=len(cues),
                cue_start_sec=start_sec,
                raw_entry=raw_entry,
                parsed_artist=parsed.artist,
                parsed_title=parsed.title,
                track_kind=parsed.track_kind,
                is_overlay_w=parsed.is_overlay_w,
                source_url=source_url,
            )
        )
    # Fill cue_end_sec from subsequent cue
    for idx in range(len(cues) - 1):
        if cues[idx].cue_end_sec is None and cues[idx + 1].cue_start_sec is not None:
            cues[idx].cue_end_sec = cues[idx + 1].cue_start_sec
    return cues


def resolve_cues_with_transition_window(
    cues: list[SetTracklistCue], target_sec: int, window_sec: int = 45
) -> list[TracklistHit]:
    """Map timestamp T against cues, surfacing both outgoing & incoming tracks within ±45s blends."""
    ordered = sorted(
        (c for c in cues if c.cue_start_sec is not None),
        key=lambda c: (c.cue_start_sec or 0, c.cue_index),
    )
    unique: dict[tuple[int, str], SetTracklistCue] = {}
    for cue in ordered:
        unique.setdefault((cue.cue_start_sec or 0, cue.raw_entry), cue)
    timed = list(unique.values())

    hits: list[TracklistHit] = []
    seen_indices: set[int] = set()

    for idx, cue in enumerate(timed):
        start = cue.cue_start_sec or 0
        # Out-of-order tracklist replies can leave a cached end before the start.
        end = cue.cue_end_sec
        if end is None or end <= start:
            end = None
            for nxt in timed[idx + 1 :]:
                if (nxt.cue_start_sec or 0) > start:
                    end = nxt.cue_start_sec
                    break
        effective_end = end if end is not None else 10**9
        in_range = start <= target_sec < effective_end
        near_start = abs(target_sec - start) <= window_sec
        near_end = end is not None and abs(target_sec - end) <= window_sec

        if in_range or near_start or near_end:
            dist = 0 if in_range else min(abs(target_sec - start), abs(target_sec - effective_end))
            conf = 0.92 if in_range else max(0.55, 0.88 - dist / 100.0)
            if cue.cue_index not in seen_indices:
                hits.append(TracklistHit(cue=cue, proximity_sec=dist, confidence=round(conf, 2)))
                seen_indices.add(cue.cue_index)
            # Include immediate neighbor overlay (`w/`) rows
            for nb_idx in (idx + 1, idx - 1):
                if 0 <= nb_idx < len(timed) and timed[nb_idx].is_overlay_w:
                    nb = timed[nb_idx]
                    if nb.cue_index not in seen_indices:
                        hits.append(TracklistHit(cue=nb, proximity_sec=dist, confidence=0.75))
                        seen_indices.add(nb.cue_index)

    hits.sort(key=lambda h: (-h.confidence, h.proximity_sec, h.cue.cue_index))
    return hits


def _parse_api_comment_threads(set_id: str, comm_resp: dict, source_url: str) -> list[SetTracklistCue]:
    best_score = 0.0
    best_text = ""
    for th in comm_resp.get("items", []):
        top = th["snippet"]["topLevelComment"]["snippet"]
        text = top.get("textOriginal") or top.get("textDisplay") or ""
        likes = int(top.get("likeCount", 0))
        # Append reply updates (community ID fixes) to the candidate block
        replies = th.get("replies", {}).get("comments", [])
        reply_texts = [
            str(r.get("snippet", {}).get("textOriginal") or r.get("snippet", {}).get("textDisplay") or "")
            for r in replies
        ]
        combined = "\n".join([text, *reply_texts]) if reply_texts else text
        score = score_tracklist_comment(combined, likes=likes)
        if score > best_score:
            best_score = score
            best_text = combined
    return parse_tracklist_text_block(set_id, best_text, source_url) if best_text else []


def fetch_youtube_metadata_for_url(
    cfg: AppConfig, source_url: str, youtube_id: str = ""
) -> dict[str, object]:
    """Fetch title/artist/cues from YouTube Data API v3 or yt-dlp for '+ Add Set by URL'."""
    if cfg.youtube.use_data_api and youtube_id and cfg.google.youtube_api_key:
        yt = build("youtube", "v3", developerKey=cfg.google.youtube_api_key, cache_discovery=False)
        vid_resp = yt.videos().list(part="snippet", id=youtube_id).execute()
        items = vid_resp.get("items", [])
        if items:
            snip = items[0]["snippet"]
            return {
                "title": snip.get("title", ""),
                "artist": snip.get("channelTitle", ""),
                "description": snip.get("description", ""),
            }
    ydl_opts: dict[str, object] = {"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 15}
    if cfg.youtube.cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cfg.youtube.cookies_from_browser,)
    elif cfg.youtube.cookies_file:
        ydl_opts["cookiefile"] = cfg.youtube.cookies_file
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(source_url, download=False)
    if not isinstance(info, dict):
        return {}
    return {
        "title": str(info.get("title") or ""),
        "artist": str(info.get("uploader") or info.get("channel") or ""),
        "duration_sec": int(info.get("duration") or 0),
    }


def fetch_youtube_cues_with_status(
    cfg: AppConfig, set_id: str, youtube_id: str, source_url: str
) -> tuple[list[SetTracklistCue], str]:
    """Return (cues, error_detail). Primary: YouTube Data API v3. Fallback: yt-dlp."""
    errors: list[str] = []

    # 1. Try YouTube Data API v3 first when an API key is configured (works over googleapis.com)
    if cfg.youtube.use_data_api and youtube_id and cfg.google.youtube_api_key:
        yt = build(
            "youtube",
            "v3",
            developerKey=cfg.google.youtube_api_key,
            cache_discovery=False,
        )
        if yt is not None:
            try:
                vid_resp = yt.videos().list(part="snippet", id=youtube_id).execute()
                items = vid_resp.get("items", [])
                if items:
                    desc = items[0]["snippet"].get("description", "")
                    desc_cues = parse_tracklist_text_block(set_id, desc, source_url)
                    if len(desc_cues) >= 2:
                        return desc_cues, False

                comm_resp = (
                    yt.commentThreads()
                    .list(part="snippet,replies", videoId=youtube_id, maxResults=50, order="relevance")
                    .execute()
                )
                cues = _parse_api_comment_threads(set_id, comm_resp, source_url)
                if cues:
                    return cues, ""
                return [], ""
            except Exception as exc:
                errors.append(f"YouTube Data API error: {exc}")

    # 2. Fallback to yt-dlp metadata/comments
    if not source_url:
        return [], "; ".join(errors)
    ydl_opts: dict[str, object] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "getcomments": True,
        "socket_timeout": 15,
        "extractor_args": {
            "youtube": {
                "comment_sort": ["top"],
                "max_comments": ["40", "40", "2", "10"],
            }
        },
    }
    if cfg.youtube.cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cfg.youtube.cookies_from_browser,)
    elif cfg.youtube.cookies_file:
        ydl_opts["cookiefile"] = cfg.youtube.cookies_file

    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(source_url, download=False)
    except Exception as exc:
        errors.append(f"yt-dlp error: {exc}")
        return [], "; ".join(errors)

    if not isinstance(info, dict):
        errors.append("yt-dlp returned empty metadata")
        return [], "; ".join(errors)

    # Check native chapters first
    chapters = info.get("chapters") or []
    if len(chapters) >= 2:
        cues: list[SetTracklistCue] = []
        for idx, ch in enumerate(chapters):
            title = str(ch.get("title") or "").strip()
            if not title:
                continue
            parsed = classify_and_parse_credit(title)
            cues.append(
                SetTracklistCue(
                    set_id=set_id,
                    cue_index=idx,
                    cue_start_sec=int(ch.get("start_time") or 0),
                    cue_end_sec=int(ch.get("end_time") or 0) or None,
                    raw_entry=title,
                    parsed_artist=parsed.artist,
                    parsed_title=parsed.title,
                    track_kind=parsed.track_kind,
                    is_overlay_w=parsed.is_overlay_w,
                    source_url=source_url,
                )
            )
        if cues:
            return cues, ""

    # Check description
    desc_cues = parse_tracklist_text_block(set_id, str(info.get("description") or ""), source_url)
    if len(desc_cues) >= 2:
        return desc_cues, ""

    # Check comments
    best_score = 0.0
    best_text = ""
    for c in info.get("comments") or []:
        text = str(c.get("text") or "")
        score = score_tracklist_comment(
            text, is_pinned=bool(c.get("is_pinned")), likes=int(c.get("like_count") or 0)
        )
        if score > best_score:
            best_score = score
            best_text = text
    if best_text:
        return parse_tracklist_text_block(set_id, best_text, source_url), ""
    return [], "; ".join(errors)


def fetch_youtube_cues(cfg: AppConfig, set_id: str, youtube_id: str, source_url: str) -> list[SetTracklistCue]:
    cues, _ = fetch_youtube_cues_with_status(cfg, set_id, youtube_id, source_url)
    return cues
