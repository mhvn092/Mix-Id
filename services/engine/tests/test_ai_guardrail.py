from mix_id_engine.pipeline.ai_worker_stage import VerifiedAICandidate, verify_quote_grounded
from mix_id_engine.pipeline.youtube_stage import (
    parse_tracklist_text_block,
    resolve_cues_with_transition_window,
    score_tracklist_comment,
)


def test_ai_anti_hallucination_guardrail() -> None:
    pages = {
        "https://reddit.com/r/electronic/123": "Tracklist:\n31:41 Armin van Buuren - Space Case (Unreleased)"
    }
    good = VerifiedAICandidate(
        artist="Armin van Buuren",
        title="Space Case",
        mix_name="Unreleased",
        confidence=0.85,
        source_url="https://reddit.com/r/electronic/123",
        evidence_quote="31:41 Armin van Buuren - Space Case",
    )
    hallucinated = VerifiedAICandidate(
        artist="Fake Artist",
        title="Hallucinated Tune",
        mix_name="",
        confidence=0.95,
        source_url="https://reddit.com/r/electronic/123",
        evidence_quote="Fake Artist - Hallucinated Tune",
    )
    assert verify_quote_grounded(good, pages) is True
    assert verify_quote_grounded(hallucinated, pages) is False


def test_youtube_tracklist_hero_and_transition_window() -> None:
    comment = """Tracklist:
    00:00 Intro - Track One
    04:30 Artist B - Track Two
    04:45 w/ Diva - Acappella Tool
    09:00 Artist C - Track Three
    """
    assert score_tracklist_comment(comment, is_pinned=True, likes=250) > 15.0
    cues = parse_tracklist_text_block("set1", comment, "https://youtube.com/watch?v=abc12345678")
    assert len(cues) == 4

    # Mark at 04:20 is within ±45s of the 04:30 transition -> should return both Track One & Track Two + overlay
    hits = resolve_cues_with_transition_window(cues, target_sec=260, window_sec=45)
    raws = [h.cue.raw_entry for h in hits]
    assert any("Track One" in r for r in raws)
    assert any("Track Two" in r for r in raws)


def test_out_of_order_duplicate_tracklist_reply_does_not_change_matches() -> None:
    cues = parse_tracklist_text_block(
        "set1",
        "44:52 DRZ - Dance\n45:57 Fred again.. - Victory Lap\n"
        "56:41 Sub Focus - Elevate\n44:52 DRZ - Dance",
        "",
    )
    hits = resolve_cues_with_transition_window(cues, target_sec=2692)
    assert [h.cue.raw_entry for h in hits] == ["DRZ - Dance"]
    hits = resolve_cues_with_transition_window(cues, target_sec=3500)
    assert [h.cue.raw_entry for h in hits] == ["Sub Focus - Elevate"]
