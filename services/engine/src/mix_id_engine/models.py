from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def uuid7() -> str:
    """Generate a time-ordered RFC 9562 UUIDv7 string using stdlib only."""
    ms = time.time_ns() // 1_000_000
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & 0x3FFFFFFFFFFFFFFF

    val = (ms & 0xFFFFFFFFFFFF) << 80
    val |= 0x7 << 76  # version 7
    val |= rand_a << 64
    val |= 0x2 << 62  # RFC variant 10
    val |= rand_b

    h = f"{val:032x}"
    return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


class SetVerdict(StrEnum):
    LISTENING = "LISTENING"
    INCOMPLETE = "INCOMPLETE"
    KEEP = "KEEP"
    AMAZING = "AMAZING"
    DELETE = "DELETE"
    DELETED = "DELETED"
    ARCHIVED = "ARCHIVED"


class TracklistStatus(StrEnum):
    NONE = "NONE"
    PARTIAL = "PARTIAL"
    COMPLETE = "COMPLETE"
    NOT_FOUND = "NOT_FOUND"


class MarkStatus(StrEnum):
    PENDING = "PENDING"
    AI_QUEUED = "AI_QUEUED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    CONFIRMED = "CONFIRMED"
    UNRELEASED_ID = "UNRELEASED_ID"
    MASHUP_CONFIRMED = "MASHUP_CONFIRMED"
    UNIDENTIFIED = "UNIDENTIFIED"


class TrackKind(StrEnum):
    RELEASED = "RELEASED"
    UNRELEASED_ID = "UNRELEASED_ID"
    MASHUP = "MASHUP"
    BOOTLEG_VIP = "BOOTLEG_VIP"


class DownloadState(StrEnum):
    NOT_QUEUED = "NOT_QUEUED"
    QUEUED = "QUEUED"
    DOWNLOADING = "DOWNLOADING"
    DOWNLOADED = "DOWNLOADED"
    WATCHLIST_ID = "WATCHLIST_ID"
    SNIPPET_ARCHIVED = "SNIPPET_ARCHIVED"
    MANUAL_NEEDED = "MANUAL_NEEDED"
    SKIPPED = "SKIPPED"


class StageSource(StrEnum):
    MP4_META = "MP4_META"
    YT_API_COMMENTS = "YT_API_COMMENTS"
    YT_CHAPTERS = "YT_CHAPTERS"
    ONE_THOUSAND_ONE_TL = "1001TL"
    MIXES_WIKI = "MIXES_WIKI"
    RA = "RA"
    SETLIST_FM = "SETLIST_FM"
    SHAZAM = "SHAZAM"
    ACOUSTID = "ACOUSTID"
    ACRCLOUD = "ACRCLOUD"
    OLLAMA_SEARXNG = "OLLAMA_SEARXNG"
    GDOC_IMPORT = "GDOC_IMPORT"
    MANUAL = "MANUAL"


class PreviewProvider(StrEnum):
    DEEZER = "DEEZER"
    ITUNES = "ITUNES"
    YOUTUBE = "YOUTUBE"
    SOUNDCLOUD = "SOUNDCLOUD"
    NONE = "NONE"


class QualityProfile(StrEnum):
    PREFER_320_256 = "320_256_preferred"
    FLAC_PREFERRED = "flac_preferred"
    STRICT_320 = "320_strict"


def _to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, StrEnum):
        return val.value
    return str(val)


def _to_opt_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    return int(float(val))


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in {"1", "true", "yes", "y"}


class MixSet(BaseModel):
    set_id: str = Field(default_factory=uuid7)
    title: str
    artist: str = ""
    event_or_series: str = ""
    source_url: str = ""
    youtube_id: str = ""
    fast_hash: str = ""
    local_rel_path: str = ""
    duration_sec: int = 0
    verdict: SetVerdict = SetVerdict.LISTENING
    no_download_set: bool = False
    manual_done: bool = False
    hide_ided: bool = False
    hide_favs_downloaded: bool = False
    tracklist_status: TracklistStatus = TracklistStatus.NONE
    tracklist_source_url: str = ""
    last_position_sec: int = 0
    notes: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

    HEADERS: ClassVar[tuple[str, ...]] = (
        "set_id",
        "title",
        "artist",
        "event_or_series",
        "source_url",
        "youtube_id",
        "fast_hash",
        "local_rel_path",
        "duration_sec",
        "verdict",
        "no_download_set",
        "tracklist_status",
        "tracklist_source_url",
        "last_position_sec",
        "notes",
        "created_at",
        "updated_at",
    )

    def to_sheet_row(self) -> list[str]:
        return [_to_str(getattr(self, col)) for col in self.HEADERS]

    @classmethod
    def from_sheet_row(cls, row: list[Any]) -> MixSet:
        padded = list(row) + [""] * max(0, len(cls.HEADERS) - len(row))
        data = dict(zip(cls.HEADERS, padded, strict=False))
        return cls(
            set_id=data["set_id"] or uuid7(),
            title=data["title"],
            artist=data["artist"],
            event_or_series=data["event_or_series"],
            source_url=data["source_url"],
            youtube_id=data["youtube_id"],
            fast_hash=data["fast_hash"],
            local_rel_path=data["local_rel_path"],
            duration_sec=_to_opt_int(data["duration_sec"]) or 0,
            verdict=SetVerdict(data["verdict"] or SetVerdict.LISTENING),
            no_download_set=_to_bool(data["no_download_set"]),
            tracklist_status=TracklistStatus(data["tracklist_status"] or TracklistStatus.NONE),
            tracklist_source_url=data["tracklist_source_url"],
            last_position_sec=_to_opt_int(data["last_position_sec"]) or 0,
            notes=data["notes"],
            created_at=data["created_at"] or utc_now_iso(),
            updated_at=data["updated_at"] or utc_now_iso(),
        )


class Mark(BaseModel):
    mark_id: str = Field(default_factory=uuid7)
    set_id: str
    start_sec: int = 0
    end_sec: int | None = None
    raw_label: str = ""
    rating: int = Field(default=0, ge=0, le=3)
    status: MarkStatus = MarkStatus.PENDING
    confirmed_track_id: str = ""
    snippet_drive_id: str = ""
    user_note: str = ""
    created_device: str = "linux-desk"
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

    HEADERS: ClassVar[tuple[str, ...]] = (
        "mark_id",
        "set_id",
        "start_sec",
        "end_sec",
        "raw_label",
        "rating",
        "status",
        "confirmed_track_id",
        "snippet_drive_id",
        "user_note",
        "created_device",
        "created_at",
        "updated_at",
    )

    def to_sheet_row(self) -> list[str]:
        return [_to_str(getattr(self, col)) for col in self.HEADERS]

    @classmethod
    def from_sheet_row(cls, row: list[Any]) -> Mark:
        padded = list(row) + [""] * max(0, len(cls.HEADERS) - len(row))
        data = dict(zip(cls.HEADERS, padded, strict=False))
        return cls(
            mark_id=data["mark_id"] or uuid7(),
            set_id=data["set_id"],
            start_sec=_to_opt_int(data["start_sec"]) or 0,
            end_sec=_to_opt_int(data["end_sec"]),
            raw_label=data["raw_label"],
            rating=_to_opt_int(data["rating"]) or 0,
            status=MarkStatus(data["status"] or MarkStatus.PENDING),
            confirmed_track_id=data["confirmed_track_id"],
            snippet_drive_id=data["snippet_drive_id"],
            user_note=data["user_note"],
            created_device=data["created_device"] or "unknown",
            created_at=data["created_at"] or utc_now_iso(),
            updated_at=data["updated_at"] or utc_now_iso(),
        )


class Candidate(BaseModel):
    candidate_id: str = Field(default_factory=uuid7)
    mark_id: str
    rank: int = 1
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    stage_source: StageSource
    raw_credit: str = ""
    artist: str = ""
    title: str = ""
    mix_name: str = ""
    track_kind: TrackKind = TrackKind.RELEASED
    mashup_parts: list[dict[str, str]] = Field(default_factory=list)
    preview_url: str = ""
    preview_provider: PreviewProvider = PreviewProvider.NONE
    external_url: str = ""
    evidence_text: str = ""
    created_at: str = Field(default_factory=utc_now_iso)

    HEADERS: ClassVar[tuple[str, ...]] = (
        "candidate_id",
        "mark_id",
        "rank",
        "confidence",
        "stage_source",
        "raw_credit",
        "artist",
        "title",
        "mix_name",
        "track_kind",
        "mashup_parts_json",
        "preview_url",
        "preview_provider",
        "external_url",
        "evidence_text",
        "created_at",
    )

    def to_sheet_row(self) -> list[str]:
        row = []
        for col in self.HEADERS:
            if col == "mashup_parts_json":
                row.append(json.dumps(self.mashup_parts, ensure_ascii=False))
            else:
                row.append(_to_str(getattr(self, col)))
        return row

    @classmethod
    def from_sheet_row(cls, row: list[Any]) -> Candidate:
        padded = list(row) + [""] * max(0, len(cls.HEADERS) - len(row))
        data = dict(zip(cls.HEADERS, padded, strict=False))
        parts_raw = data["mashup_parts_json"]
        parts = json.loads(parts_raw) if parts_raw else []
        return cls(
            candidate_id=data["candidate_id"] or uuid7(),
            mark_id=data["mark_id"],
            rank=_to_opt_int(data["rank"]) or 1,
            confidence=float(data["confidence"] or 0.0),
            stage_source=StageSource(data["stage_source"] or StageSource.MANUAL),
            raw_credit=data["raw_credit"],
            artist=data["artist"],
            title=data["title"],
            mix_name=data["mix_name"],
            track_kind=TrackKind(data["track_kind"] or TrackKind.RELEASED),
            mashup_parts=parts,
            preview_url=data["preview_url"],
            preview_provider=PreviewProvider(data["preview_provider"] or PreviewProvider.NONE),
            external_url=data["external_url"],
            evidence_text=data["evidence_text"],
            created_at=data["created_at"] or utc_now_iso(),
        )


class Track(BaseModel):
    track_id: str = Field(default_factory=uuid7)
    canonical_artist: str
    canonical_title: str
    mix_or_version: str = ""
    track_kind: TrackKind = TrackKind.RELEASED
    max_rating: int = Field(default=0, ge=0, le=3)
    duration_sec: int | None = None
    isrc: str = ""
    preview_url: str = ""
    spotify_url: str = ""
    beatport_url: str = ""
    youtube_url: str = ""
    soulseek_query: str = ""
    download_state: DownloadState = DownloadState.NOT_QUEUED
    downloaded_rel_path: str = ""
    last_id_check_at: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)

    HEADERS: ClassVar[tuple[str, ...]] = (
        "track_id",
        "canonical_artist",
        "canonical_title",
        "mix_or_version",
        "track_kind",
        "max_rating",
        "duration_sec",
        "isrc",
        "preview_url",
        "spotify_url",
        "beatport_url",
        "youtube_url",
        "soulseek_query",
        "download_state",
        "downloaded_rel_path",
        "last_id_check_at",
        "updated_at",
    )

    def to_sheet_row(self) -> list[str]:
        return [_to_str(getattr(self, col)) for col in self.HEADERS]

    @classmethod
    def from_sheet_row(cls, row: list[Any]) -> Track:
        padded = list(row) + [""] * max(0, len(cls.HEADERS) - len(row))
        data = dict(zip(cls.HEADERS, padded, strict=False))
        return cls(
            track_id=data["track_id"] or uuid7(),
            canonical_artist=data["canonical_artist"],
            canonical_title=data["canonical_title"],
            mix_or_version=data["mix_or_version"],
            track_kind=TrackKind(data["track_kind"] or TrackKind.RELEASED),
            max_rating=_to_opt_int(data["max_rating"]) or 0,
            duration_sec=_to_opt_int(data["duration_sec"]),
            isrc=data["isrc"],
            preview_url=data["preview_url"],
            spotify_url=data["spotify_url"],
            beatport_url=data["beatport_url"],
            youtube_url=data["youtube_url"],
            soulseek_query=data["soulseek_query"],
            download_state=DownloadState(data["download_state"] or DownloadState.NOT_QUEUED),
            downloaded_rel_path=data["downloaded_rel_path"],
            last_id_check_at=data["last_id_check_at"],
            updated_at=data["updated_at"] or utc_now_iso(),
        )


class SetTracklistCue(BaseModel):
    set_id: str
    cue_index: int
    cue_start_sec: int | None = None
    cue_end_sec: int | None = None
    raw_entry: str
    parsed_artist: str = ""
    parsed_title: str = ""
    track_kind: TrackKind = TrackKind.RELEASED
    is_overlay_w: bool = False
    source_url: str = ""

    HEADERS: ClassVar[tuple[str, ...]] = (
        "set_id",
        "cue_index",
        "cue_start_sec",
        "cue_end_sec",
        "raw_entry",
        "parsed_artist",
        "parsed_title",
        "track_kind",
        "is_overlay_w",
        "source_url",
    )

    def to_sheet_row(self) -> list[str]:
        return [_to_str(getattr(self, col)) for col in self.HEADERS]

    @classmethod
    def from_sheet_row(cls, row: list[Any]) -> SetTracklistCue:
        padded = list(row) + [""] * max(0, len(cls.HEADERS) - len(row))
        data = dict(zip(cls.HEADERS, padded, strict=False))
        return cls(
            set_id=data["set_id"],
            cue_index=_to_opt_int(data["cue_index"]) or 0,
            cue_start_sec=_to_opt_int(data["cue_start_sec"]),
            cue_end_sec=_to_opt_int(data["cue_end_sec"]),
            raw_entry=data["raw_entry"],
            parsed_artist=data["parsed_artist"],
            parsed_title=data["parsed_title"],
            track_kind=TrackKind(data["track_kind"] or TrackKind.RELEASED),
            is_overlay_w=_to_bool(data["is_overlay_w"]),
            source_url=data["source_url"],
        )


class DeviceFile(BaseModel):
    set_id: str
    local_uri: str
    file_size: int
    mtime_ns: int
    fast_hash: str
