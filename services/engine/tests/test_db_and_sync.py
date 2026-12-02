from pathlib import Path

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase, should_overwrite_lww
from mix_id_engine.models import (
    Candidate,
    DownloadState,
    Mark,
    MarkStatus,
    MixSet,
    QualityProfile,
    SetVerdict,
    StageSource,
    TrackKind,
)
from mix_id_engine.soulseek import build_sldl_args


def test_legacy_cue_candidates_are_deduplicated_and_win_score_ties(tmp_path: Path) -> None:
    db = MixDatabase(tmp_path / "db.sqlite")
    try:
        mix = MixSet(title="Demo")
        db.upsert_set(mix)
        mark = Mark(set_id=mix.set_id, start_sec=2410)
        db.upsert_mark(mark)
        fingerprint = Candidate(
            mark_id=mark.mark_id,
            stage_source=StageSource.SHAZAM,
            artist="Solitarymaninblack",
            title="Voodoo People",
            confidence=0.92,
        )
        cue = Candidate(
            mark_id=mark.mark_id,
            stage_source=StageSource.YT_API_COMMENTS,
            raw_credit="The Prodigy - Voodoo People (Delta Heavy Bootleg)",
            artist="The Prodigy",
            title="Voodoo People",
            evidence_text="Cue @ 2365s (±0s)",
            confidence=0.92,
            preview_url="https://example.test/preview",
        )
        older_cue = Candidate(
            mark_id=mark.mark_id,
            stage_source=cue.stage_source,
            raw_credit=cue.raw_credit,
            evidence_text=cue.evidence_text,
            confidence=0.88,
        )
        for candidate in (fingerprint, older_cue, cue):
            db.add_candidate(candidate)

        assert db.list_candidates(mark.mark_id) == [cue, fingerprint]
    finally:
        db.close()


def test_track_dedup_and_safe_delete_guard(tmp_path: Path) -> None:
    db = MixDatabase(tmp_path / "db.sqlite")
    try:
        s = MixSet(title="Test Set", verdict=SetVerdict.DELETE)
        db.upsert_set(s)

        t1 = db.upsert_canonical_track(
            artist="Supermode", title="Tell Me Why", mix_or_version="MEDUZA Remix", rating=1
        )
        assert t1.download_state == DownloadState.NOT_QUEUED

        # Seeing same track rated *** in another set promotes max_rating and queues it
        t2 = db.upsert_canonical_track(
            artist="Supermode", title="Tell Me Why", mix_or_version="MEDUZA Remix", rating=3
        )
        assert t2.track_id == t1.track_id
        assert t2.max_rating == 3
        assert t2.download_state == DownloadState.QUEUED

        m = Mark(
            set_id=s.set_id,
            start_sec=120,
            rating=3,
            status=MarkStatus.CONFIRMED,
            confirmed_track_id=t2.track_id,
        )
        db.upsert_mark(m)

        safe, blocking = db.check_safe_delete(s.set_id)
        assert safe is False
        assert len(blocking) == 1

        db.update_track_download_state(t2.track_id, DownloadState.DOWNLOADED, "Supermode.mp3")
        safe2, blocking2 = db.check_safe_delete(s.set_id)
        assert safe2 is True
        assert blocking2 == []
    finally:
        db.close()


def test_lww_and_sheet_roundtrip() -> None:
    assert should_overwrite_lww("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z") is True
    assert should_overwrite_lww("2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z") is False

    s = MixSet(title="Demo", fast_hash="abcd", no_download_set=True)
    row = s.to_sheet_row()
    restored = MixSet.from_sheet_row(row)
    assert restored.set_id == s.set_id
    assert restored.fast_hash == "abcd"
    assert restored.no_download_set is True


def test_sldl_args_prefer_320_256_without_hard_block(tmp_path: Path) -> None:
    cfg = AppConfig()
    assert cfg.soulseek.quality_profile == QualityProfile.PREFER_320_256
    args = build_sldl_args(cfg, tmp_path / "q.csv", tmp_path / "dl")
    assert "--pref-min-bitrate" in args
    assert "256" in args
    assert "--pref-max-bitrate" in args
    assert "320" in args
    assert "--min-bitrate" in args
    assert "192" in args
    # Must NOT have a hard --format mp3 restriction that rejects FLAC fallback
    assert "--format" not in args


def test_unreleased_id_never_auto_queues(tmp_path: Path) -> None:
    db = MixDatabase(tmp_path / "db2.sqlite")
    try:
        t = db.upsert_canonical_track(
            artist="Tiësto",
            title="ID",
            track_kind=TrackKind.UNRELEASED_ID,
            rating=3,
        )
        assert t.download_state == DownloadState.WATCHLIST_ID
    finally:
        db.close()
