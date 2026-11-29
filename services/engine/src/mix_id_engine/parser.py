from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from urllib.parse import parse_qs, urlparse

from mix_id_engine.models import TrackKind

_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_FULLWIDTH_TRANS = str.maketrans({"｜": "|", "：": ":", "⧸": "/", "–": "-", "—": "-", "‑": "-"})

_TIMESTAMP_RE = re.compile(
    r"(?<!\d)(?:(?P<h>\d{1,2})\s*:\s*)?(?P<m>\d{1,2})\s*:\s*(?P<s>\d{2})(?!\d)"
)
_RANGE_RE = re.compile(
    r"(?P<t1>(?:\d{1,2}\s*:\s*)?\d{1,2}\s*:\s*\d{2})\s*[-–—]\s*"
    r"(?P<t2>(?:\d{1,2}\s*:\s*)?\d{1,2}\s*:\s*\d{2})"
)
_TRAILING_STARS_RE = re.compile(r"(?:\s|\\)*(\*{1,3})\s*$")
_INLINE_STARS_RE = re.compile(r"(\*{1,3})")
_TRAILING_LABEL_BRACKET_RE = re.compile(r"\s*\[([A-Z0-9\s/&().\-']+?)\]?\s*$")
_ID_RE = re.compile(
    r"(?:^|\s|[-–|/\[(])ID(?=$|\s|[-–|/\])\.])"
    r"|\((?:unr|unreleased|id\s*remix|id\s*edit)\)"
    r"|\[(?:unreleased|working\s*title)\]",
    re.IGNORECASE,
)
_BOOTLEG_RE = re.compile(
    r"\((?:[^)]*\b(?:vip|bootleg|freddit|live\s+edit|private\s+edit|rework)\b[^)]*)\)"
    r"|\bVIP\b",
    re.IGNORECASE,
)
_MASHUP_SPLIT_RE = re.compile(r"\s+(?:vs\.?|w/|/w)\s+", re.IGNORECASE)
_MASHUP_TAG_RE = re.compile(r"\([^)]*\bmashup\b[^)]*\)", re.IGNORECASE)
_MIX_PARENS_RE = re.compile(r"\s*\(([^)]+)\)\s*$")
_YOUTUBE_ID_RE = re.compile(
    r"(?:youtube\.com/watch\?[^#\s]*v=|youtu\.be/|youtube\.com/live/)([A-Za-z0-9_-]{11})"
)
_FILENAME_YT_ID_RE = re.compile(r"_\[([A-Za-z0-9_-]{11})\]")
_RESOLUTION_SUFFIX_RE = re.compile(
    r"(?:-\(\d{3,4}p\d*\)|\[tag\d+\]|\[[A-Za-z0-9_-]{11}\]|\(\d+\))+$"
)


def clean_text(text: str) -> str:
    """Remove invisible Unicode formatters and normalize punctuation."""
    cleaned = _INVISIBLE_CHARS_RE.sub("", text)
    cleaned = cleaned.translate(_FULLWIDTH_TRANS)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_youtube_id(text_or_url: str) -> str:
    """Extract 11-char YouTube video ID from a URL or filename bracket."""
    if not text_or_url:
        return ""
    m = _YOUTUBE_ID_RE.search(text_or_url)
    if m:
        return m.group(1)
    m2 = _FILENAME_YT_ID_RE.search(text_or_url)
    return m2.group(1) if m2 else ""


def extract_youtube_t_seconds(url: str) -> int | None:
    """Extract ?t=123s or &t=123 from a YouTube URL."""
    if not url:
        return None
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    t_vals = qs.get("t")
    if not t_vals:
        return None
    raw = t_vals[0].rstrip("s")
    if raw.isdigit():
        return int(raw)
    return None


def ts_to_seconds(ts: str) -> int:
    """Convert MM:SS or H:MM:SS (even with stray spaces like '4 :30') to seconds."""
    m = _TIMESTAMP_RE.search(ts)
    if not m:
        raise ValueError(f"Invalid timestamp: {ts!r}")
    hours = int(m.group("h")) if m.group("h") else 0
    minutes = int(m.group("m"))
    seconds = int(m.group("s"))
    return hours * 3600 + minutes * 60 + seconds


def seconds_to_ts(sec: int) -> str:
    """Format seconds as H:MM:SS or MM:SS."""
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def normalize_title_for_match(name: str) -> str:
    """Normalize a set title or filename stem for fuzzy cross-device matching."""
    stem = clean_text(name)
    stem = re.sub(r"\.(mp4|mkv|webm|m4a|mp3|flac|wav)$", "", stem, flags=re.IGNORECASE)
    # Strip trailing resolution tags e.g. -(720p50), -(1080p)
    prev = None
    while prev != stem:
        prev = stem
        stem = _RESOLUTION_SUFFIX_RE.sub("", stem).strip()
    stem = re.sub(r"[_|]+", " ", stem)
    stem = re.sub(r"[^a-zA-Z0-9\s]", " ", stem)
    return re.sub(r"\s+", " ", stem).strip().lower()


def _extract_head_segment(text: str) -> str:
    cleaned = clean_text(text)
    cleaned = re.sub(r"\.(mp4|mkv|webm|m4a|mp3|flac|wav)$", "", cleaned, flags=re.IGNORECASE)
    head = re.split(
        r"\s+(?:-|@|\||live\s+at|we\d|presents)\b",
        cleaned,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return re.sub(r"[^a-zA-Z0-9\s]", " ", head).strip().lower()


def titles_match_safely(title_a: str, title_b: str) -> float:
    """Return similarity score (0.0 if incompatible artist/year/number, >=0.85 if genuine match)."""
    norm_a = normalize_title_for_match(title_a)
    norm_b = normalize_title_for_match(title_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0

    # Distinct numbers/years/title indices (2024 vs 2025, WE1 vs WE2, Title 01 vs 06) must not conflict
    nums_a = re.findall(r"\d+", norm_a)
    nums_b = re.findall(r"\d+", norm_b)
    if nums_a and nums_b and nums_a != nums_b:
        return 0.0

    # Artist / head segment must match strongly so "ARTBAT @ Ultra" != "Calvin Harris @ Ultra"
    head_a = _extract_head_segment(title_a)
    head_b = _extract_head_segment(title_b)
    if head_a and head_b:
        head_ratio = SequenceMatcher(None, head_a, head_b).ratio()
        if head_ratio < 0.80:
            return 0.0

    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    return ratio if ratio >= 0.85 else 0.0


@dataclass
class ParsedMarkLine:
    start_sec: int = 0
    end_sec: int | None = None
    rating: int = 0
    raw_label: str = ""
    credit_text: str = ""
    is_whole_video: bool = False


def parse_timestamp_and_rating(
    raw_line: str, link_urls: list[str] | None = None
) -> ParsedMarkLine | None:
    """Parse a raw doc/user line into timestamp range, star rating (0-3), and remaining credit."""
    text = clean_text(raw_line)
    if not text:
        return None

    # Handle trailing/escaped stars (`\**`, `***`, `*`)
    rating = 0
    # Strip stray trailing backslash often left in Google Docs
    text_no_slash = re.sub(r"\\\s*$", "", text).strip()
    # Unescape markdown stars if present
    text_unescaped = text_no_slash.replace(r"\*", "*")

    m_star = _TRAILING_STARS_RE.search(text_unescaped)
    if m_star:
        rating = min(3, len(m_star.group(1)))
        working = text_unescaped[: m_star.start()].strip()
    else:
        # Also check inline stars right after a track/timestamp e.g. "Heartless* 16:33"
        m_inline = _INLINE_STARS_RE.search(text_unescaped)
        if m_inline and not any(w in text_unescaped.lower() for w in ("***", "http")):
            # Ignore literal asterisks inside artist names like A*M*E
            before = text_unescaped[: m_inline.start()]
            after = text_unescaped[m_inline.end() :]
            if not (before.endswith(("A", "a")) and after.startswith(("M", "m"))):
                rating = min(3, len(m_inline.group(1)))
                working = (before + " " + after).strip()
            else:
                working = text_unescaped
        else:
            working = text_unescaped

    working = working.strip(" -–—[]()\\")
    lower = working.lower()

    if lower in {"the song", "both songs"}:
        return ParsedMarkLine(
            start_sec=0,
            end_sec=None,
            rating=rating,
            raw_label=working,
            credit_text="",
            is_whole_video=True,
        )

    # Check timestamp range first: e.g. "00:00 - 14:45 In Maidjan"
    m_range = _RANGE_RE.search(working)
    if m_range:
        t1 = ts_to_seconds(m_range.group("t1"))
        t2 = ts_to_seconds(m_range.group("t2"))
        credit = (working[: m_range.start()] + " " + working[m_range.end() :]).strip(" -–—[]")
        return ParsedMarkLine(
            start_sec=t1,
            end_sec=t2,
            rating=rating,
            raw_label=f"{seconds_to_ts(t1)} - {seconds_to_ts(t2)}",
            credit_text=credit,
        )

    # Check single timestamp anywhere in line
    m_ts = _TIMESTAMP_RE.search(working)
    if m_ts:
        t1 = ts_to_seconds(m_ts.group(0))
        credit = (working[: m_ts.start()] + " " + working[m_ts.end() :]).strip(" -–—[]")
        return ParsedMarkLine(
            start_sec=t1,
            end_sec=None,
            rating=rating,
            raw_label=seconds_to_ts(t1),
            credit_text=credit,
        )

    # Fallback: check embedded YouTube &t=...s link
    for url in link_urls or []:
        t_sec = extract_youtube_t_seconds(url)
        if t_sec is not None:
            return ParsedMarkLine(
                start_sec=t_sec,
                end_sec=None,
                rating=rating,
                raw_label=seconds_to_ts(t_sec),
                credit_text=working,
            )

    # Track credit without timestamp (if it had stars or looks like Artist - Title)
    if rating > 0 or " - " in working:
        return ParsedMarkLine(
            start_sec=0,
            end_sec=None,
            rating=rating,
            raw_label="",
            credit_text=working,
        )
    return None


@dataclass
class ParsedCredit:
    raw_credit: str
    artist: str
    title: str
    mix_name: str
    track_kind: TrackKind
    mashup_parts: list[dict[str, str]] = field(default_factory=list)
    soulseek_query: str = ""
    is_overlay_w: bool = False


def _strip_record_label_brackets(text: str) -> str:
    """Strip trailing 1001TL label tags like [TOMORROWLAND/B1] while keeping [Pray for you] on IDs."""
    curr = text.strip()
    while True:
        m = _TRAILING_LABEL_BRACKET_RE.search(curr)
        if not m:
            break
        # Preserve lower-case working titles attached to IDs
        inner = m.group(1)
        if inner.isupper() or "/" in inner or "(" in inner:
            curr = curr[: m.start()].strip()
        else:
            break
    return curr


def _split_artist_title_mix(piece: str) -> tuple[str, str, str]:
    piece = _strip_record_label_brackets(piece)
    piece = re.sub(r"^\d+\.\s*", "", piece).strip()
    if piece.count("(") > piece.count(")"):
        piece = f"{piece})"
    mix_name = ""
    m_mix = _MIX_PARENS_RE.search(piece)
    if m_mix:
        inner = m_mix.group(1).strip()
        if any(
            kw in inner.lower()
            for kw in (
                "remix",
                "mix",
                "edit",
                "vip",
                "bootleg",
                "rework",
                "dub",
                "acappella",
                "instrumental",
                "freddit",
                "live",
            )
        ):
            mix_name = inner
            piece = piece[: m_mix.start()].strip()

    if " - " in piece:
        artist, title = piece.split(" - ", 1)
    else:
        artist, title = "", piece
    return artist.strip(), title.strip(), mix_name


def classify_and_parse_credit(raw_credit: str) -> ParsedCredit:
    """Classify a raw track credit into RELEASED / UNRELEASED_ID / MASHUP / BOOTLEG_VIP."""
    text = clean_text(raw_credit)
    is_overlay_w = text.lower().startswith(("w/", "/w"))
    clean_body = re.sub(r"^(?:w/|/w)\s*", "", text, flags=re.IGNORECASE).strip()
    clean_body = _strip_record_label_brackets(clean_body)

    # Detect Mashups first
    is_mashup = bool(_MASHUP_TAG_RE.search(clean_body)) or bool(_MASHUP_SPLIT_RE.search(clean_body))
    if is_mashup:
        body_no_tag = _MASHUP_TAG_RE.sub("", clean_body).strip()
        raw_parts = _MASHUP_SPLIT_RE.split(body_no_tag)
        mashup_parts: list[dict[str, str]] = []
        for p in raw_parts:
            a, t, m = _split_artist_title_mix(p)
            if t or a:
                mashup_parts.append({"artist": a, "title": t, "mix_name": m})
        artist, title, mix_name = _split_artist_title_mix(clean_body)
        return ParsedCredit(
            raw_credit=text,
            artist=artist,
            title=title or clean_body,
            mix_name=mix_name,
            track_kind=TrackKind.MASHUP,
            mashup_parts=mashup_parts,
            soulseek_query="",
            is_overlay_w=is_overlay_w,
        )

    # Detect Unreleased IDs
    if _ID_RE.search(clean_body) or clean_body.upper() in {"ID", "ID - ID"}:
        artist, title, mix_name = _split_artist_title_mix(clean_body)
        return ParsedCredit(
            raw_credit=text,
            artist=artist,
            title=title or clean_body,
            mix_name=mix_name,
            track_kind=TrackKind.UNRELEASED_ID,
            soulseek_query="",
            is_overlay_w=is_overlay_w,
        )

    # Detect Bootlegs / VIPs / Edits
    artist, title, mix_name = _split_artist_title_mix(clean_body)
    if _BOOTLEG_RE.search(clean_body):
        q = f"{artist} - {title}".strip(" -")
        if mix_name:
            q = f"{q} ({mix_name})"
        return ParsedCredit(
            raw_credit=text,
            artist=artist,
            title=title or clean_body,
            mix_name=mix_name,
            track_kind=TrackKind.BOOTLEG_VIP,
            soulseek_query=q,
            is_overlay_w=is_overlay_w,
        )

    # Released standard track
    q = f"{artist} - {title}".strip(" -")
    if mix_name:
        q = f"{q} ({mix_name})"
    return ParsedCredit(
        raw_credit=text,
        artist=artist,
        title=title or clean_body,
        mix_name=mix_name,
        track_kind=TrackKind.RELEASED,
        soulseek_query=q,
        is_overlay_w=is_overlay_w,
    )
