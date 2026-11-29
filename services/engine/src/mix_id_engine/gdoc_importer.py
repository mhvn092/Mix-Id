from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from mix_id_engine.db import MixDatabase
from mix_id_engine.models import (
    Candidate,
    Mark,
    MarkStatus,
    MixSet,
    SetTracklistCue,
    SetVerdict,
    StageSource,
    TracklistStatus,
    utc_now_iso,
)
from mix_id_engine.parser import (
    classify_and_parse_credit,
    clean_text,
    extract_youtube_id,
    parse_timestamp_and_rating,
    titles_match_safely,
)

VERDICT_TOKENS = {
    "KEEP": SetVerdict.KEEP,
    "KEEEP": SetVerdict.KEEP,
    "DELETE": SetVerdict.DELETE,
    "INCOMPLETE": SetVerdict.INCOMPLETE,
}

INLINE_UNHEADED_TRACKLIST_TITLES = {
    "Artbat WE2 | Tomorrowland 2025",
    "Alok WE1 | Tomorrowland 2025",
    "The Endshow | Defqon.1 2025",
}


@dataclass
class DocParagraph:
    text: str
    named_style: str
    links: list[str] = field(default_factory=list)
    is_bold_whole: bool = False


@dataclass
class ParsedSection:
    title: str
    verdict: SetVerdict = SetVerdict.KEEP
    no_download_set: bool = False
    lines: list[DocParagraph] = field(default_factory=list)
    is_tracklist_section: bool = False


def extract_paragraphs_from_gdoc_body(body_json: dict[str, Any]) -> list[DocParagraph]:
    """Extract lossless paragraphs (style, clean text, inline hyperlinks) from Google Docs Body JSON."""
    paragraphs: list[DocParagraph] = []
    for block in body_json.get("content", []):
        para = block.get("paragraph")
        if not para:
            continue
        style = para.get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        text_parts: list[str] = []
        links: list[str] = []
        all_bold = True
        has_text = False

        for el in para.get("elements", []):
            tr = el.get("textRun")
            if not tr:
                continue
            content = tr.get("content", "")
            text_parts.append(content)
            stripped = content.strip()
            if stripped:
                has_text = True
                if not tr.get("textStyle", {}).get("bold", False):
                    all_bold = False
            link = tr.get("textStyle", {}).get("link", {}).get("url")
            if link:
                links.append(link)

        full_text = clean_text("".join(text_parts))
        if not full_text:
            continue
        paragraphs.append(
            DocParagraph(
                text=full_text,
                named_style=style,
                links=links,
                is_bold_whole=(has_text and all_bold),
            )
        )
    return paragraphs


def _is_verdict_line(text: str) -> SetVerdict | None:
    return VERDICT_TOKENS.get(text.strip().upper())


def _is_timestamp_or_flag_line(text: str) -> bool:
    up = text.strip().upper()
    if up in {"NO-DOWNLOAD", "THE SONG", "BOTH SONGS"}:
        return True
    if _is_verdict_line(text) is not None:
        return True
    if re.match(r"^(?:\d{1,2}\s*:\s*)?\d{1,2}\s*:\s*\d{2}\b", text):
        return True
    return False


def parse_gdoc_sections(paragraphs: list[DocParagraph]) -> list[ParsedSection]:
    """Split the Mixes Google Doc into headed tracklist sections and verdict-terminated timestamp blocks."""
    sections: list[ParsedSection] = []
    current: ParsedSection | None = None
    in_verdict_zone = False
    pending_collection_prefix = ""

    for idx, p in enumerate(paragraphs):
        if idx == 0 and p.text.lower() == "mixes" and p.named_style == "NORMAL_TEXT":
            continue

        # Verdict-terminated blocks start after "Atomos.mp4" (or any .mp4 / verdict block)
        if not in_verdict_zone and p.text.endswith(".mp4"):
            if current is not None:
                sections.append(current)
                current = None
            in_verdict_zone = True

        if not in_verdict_zone:
            is_new_header = p.named_style in {"HEADING_1", "HEADING_2", "HEADING_3"} or (
                p.text in INLINE_UNHEADED_TRACKLIST_TITLES
            )
            if is_new_header:
                if current is not None:
                    sections.append(current)
                current = ParsedSection(
                    title=p.text,
                    verdict=SetVerdict.KEEP,
                    is_tracklist_section=True,
                )
            elif current is not None:
                current.lines.append(p)
            continue

        # In the verdict-terminated bottom half of the document
        verdict = _is_verdict_line(p.text)
        if verdict is not None:
            if current is not None:
                current.verdict = verdict
                sections.append(current)
                current = None
            continue

        if current is None:
            # Handle parent collection header like Sigur.Ros.Inni... followed by Title 01.mp4
            next_p = paragraphs[idx + 1] if idx + 1 < len(paragraphs) else None
            if (
                next_p is not None
                and next_p.text.startswith("Title ")
                and next_p.text.endswith(".mp4")
            ):
                pending_collection_prefix = p.text
                continue

            title = (
                f"{pending_collection_prefix} - {p.text}"
                if pending_collection_prefix and p.text.startswith("Title ")
                else p.text
            )
            if not p.text.startswith("Title "):
                pending_collection_prefix = ""
            current = ParsedSection(title=title, is_tracklist_section=False)
        else:
            if p.text.strip().upper() == "NO-DOWNLOAD":
                current.no_download_set = True
            else:
                current.lines.append(p)

    if current is not None:
        sections.append(current)
    return sections


def _match_existing_set(db: MixDatabase, title: str, youtube_id: str) -> MixSet | None:
    if youtube_id:
        by_yt = db.find_set_by_youtube_id(youtube_id)
        if by_yt:
            return by_yt
    best_score = 0.0
    best_set: MixSet | None = None
    for s in db.list_sets():
        score = titles_match_safely(title, s.title)
        if score > best_score:
            best_score = score
            best_set = s
    return best_set


def import_gdoc_body_json(db: MixDatabase, body_json: dict[str, Any]) -> dict[str, int]:
    """Import Google Doc JSON losslessly into SQLite Sets, Marks, Candidates, Tracks & SetTracklists."""
    paragraphs = extract_paragraphs_from_gdoc_body(body_json)
    sections = parse_gdoc_sections(paragraphs)

    stats = {
        "sections_parsed": len(sections),
        "sets_created": 0,
        "sets_merged": 0,
        "marks_imported": 0,
        "cues_imported": 0,
        "tracks_created_or_updated": 0,
    }

    now = utc_now_iso()
    for sec in sections:
        # Infer YouTube ID from any embedded links in section lines
        yt_id = ""
        src_url = ""
        for ln in sec.lines:
            for link in ln.links:
                cand_yt = extract_youtube_id(link)
                if cand_yt:
                    yt_id = cand_yt
                    src_url = f"https://www.youtube.com/watch?v={cand_yt}"
                    break
            if yt_id:
                break

        existing = _match_existing_set(db, sec.title, yt_id)
        if existing:
            stats["sets_merged"] += 1
            verdict = existing.verdict
            # Preserve AMAZING for files inside Favs/
            if verdict != SetVerdict.AMAZING:
                verdict = sec.verdict
            mix = existing.model_copy(
                update={
                    "verdict": verdict,
                    "no_download_set": existing.no_download_set or sec.no_download_set,
                    "source_url": existing.source_url or src_url,
                    "youtube_id": existing.youtube_id or yt_id,
                    "tracklist_status": (
                        TracklistStatus.COMPLETE
                        if sec.is_tracklist_section
                        else existing.tracklist_status
                    ),
                    "updated_at": now,
                }
            )
            db.upsert_set(mix)
        else:
            stats["sets_created"] += 1
            mix = MixSet(
                title=sec.title,
                source_url=src_url,
                youtube_id=yt_id,
                verdict=sec.verdict,
                no_download_set=sec.no_download_set,
                tracklist_status=(
                    TracklistStatus.COMPLETE
                    if sec.is_tracklist_section
                    else TracklistStatus.NONE
                ),
                created_at=now,
                updated_at=now,
            )
            db.upsert_set(mix)

        # Skip re-importing marks if set already has marks from a previous import run
        already_has_marks = len(db.list_marks(set_id=mix.set_id)) > 0

        if sec.is_tracklist_section:
            cues: list[SetTracklistCue] = []
            for idx, ln in enumerate(sec.lines):
                parsed_line = parse_timestamp_and_rating(ln.text, ln.links)
                credit_str = parsed_line.credit_text if parsed_line and parsed_line.credit_text else ln.text
                parsed_credit = classify_and_parse_credit(credit_str)
                cue_start = parsed_line.start_sec if (parsed_line and parsed_line.raw_label) else None
                cue_end = parsed_line.end_sec if parsed_line else None
                cues.append(
                    SetTracklistCue(
                        set_id=mix.set_id,
                        cue_index=idx,
                        cue_start_sec=cue_start,
                        cue_end_sec=cue_end,
                        raw_entry=ln.text,
                        parsed_artist=parsed_credit.artist,
                        parsed_title=parsed_credit.title,
                        track_kind=parsed_credit.track_kind,
                        is_overlay_w=parsed_credit.is_overlay_w,
                        source_url=src_url,
                    )
                )
                # Also create Marks for rated entries (or lines with timestamps + stars)
                if not already_has_marks and parsed_line and parsed_line.rating > 0:
                    mark_status = (
                        MarkStatus.UNRELEASED_ID
                        if parsed_credit.track_kind.value == "UNRELEASED_ID"
                        else (
                            MarkStatus.MASHUP_CONFIRMED
                            if parsed_credit.track_kind.value == "MASHUP"
                            else MarkStatus.CONFIRMED
                        )
                    )
                    track = db.upsert_canonical_track(
                        artist=parsed_credit.artist or sec.title,
                        title=parsed_credit.title or credit_str,
                        mix_or_version=parsed_credit.mix_name,
                        track_kind=parsed_credit.track_kind,
                        rating=parsed_line.rating,
                        no_download_set=mix.no_download_set,
                        soulseek_query=parsed_credit.soulseek_query,
                    )
                    stats["tracks_created_or_updated"] += 1
                    mark = Mark(
                        set_id=mix.set_id,
                        start_sec=parsed_line.start_sec,
                        end_sec=parsed_line.end_sec,
                        raw_label=parsed_line.raw_label or credit_str,
                        rating=parsed_line.rating,
                        status=mark_status,
                        confirmed_track_id=track.track_id,
                        created_device="gdoc-import",
                        created_at=now,
                        updated_at=now,
                    )
                    db.upsert_mark(mark)
                    db.add_candidate(
                        Candidate(
                            mark_id=mark.mark_id,
                            rank=1,
                            confidence=1.0,
                            stage_source=StageSource.GDOC_IMPORT,
                            raw_credit=ln.text,
                            artist=parsed_credit.artist,
                            title=parsed_credit.title,
                            mix_name=parsed_credit.mix_name,
                            track_kind=parsed_credit.track_kind,
                            mashup_parts=parsed_credit.mashup_parts,
                            evidence_text=ln.text,
                        )
                    )
                    stats["marks_imported"] += 1

            if cues:
                db.replace_set_tracklist(mix.set_id, cues)
                stats["cues_imported"] += len(cues)
        else:
            if not already_has_marks:
                for ln in sec.lines:
                    parsed_line = parse_timestamp_and_rating(ln.text, ln.links)
                    if not parsed_line:
                        continue
                    if parsed_line.credit_text:
                        parsed_credit = classify_and_parse_credit(parsed_line.credit_text)
                        track = db.upsert_canonical_track(
                            artist=parsed_credit.artist or sec.title,
                            title=parsed_credit.title or parsed_line.credit_text,
                            mix_or_version=parsed_credit.mix_name,
                            track_kind=parsed_credit.track_kind,
                            rating=parsed_line.rating,
                            no_download_set=mix.no_download_set,
                            soulseek_query=parsed_credit.soulseek_query,
                        )
                        stats["tracks_created_or_updated"] += 1
                        mark_status = (
                            MarkStatus.UNRELEASED_ID
                            if parsed_credit.track_kind.value == "UNRELEASED_ID"
                            else MarkStatus.CONFIRMED
                        )
                        mark = Mark(
                            set_id=mix.set_id,
                            start_sec=parsed_line.start_sec,
                            end_sec=parsed_line.end_sec,
                            raw_label=parsed_line.raw_label or ln.text,
                            rating=parsed_line.rating,
                            status=mark_status,
                            confirmed_track_id=track.track_id,
                            created_device="gdoc-import",
                            created_at=now,
                            updated_at=now,
                        )
                        db.upsert_mark(mark)
                    else:
                        mark = Mark(
                            set_id=mix.set_id,
                            start_sec=parsed_line.start_sec,
                            end_sec=parsed_line.end_sec,
                            raw_label=parsed_line.raw_label or ln.text,
                            rating=parsed_line.rating,
                            status=MarkStatus.PENDING,
                            created_device="gdoc-import",
                            created_at=now,
                            updated_at=now,
                        )
                        db.upsert_mark(mark)
                    stats["marks_imported"] += 1

    return stats
