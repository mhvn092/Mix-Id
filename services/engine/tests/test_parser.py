from mix_id_engine.models import TrackKind
from mix_id_engine.parser import (
    classify_and_parse_credit,
    extract_youtube_id,
    normalize_title_for_match,
    parse_timestamp_and_rating,
    titles_match_safely,
)


def test_parse_timestamps_ranges_and_stars() -> None:
    p1 = parse_timestamp_and_rating(r"31:41 \*\*")
    assert p1 is not None
    assert p1.start_sec == 31 * 60 + 41
    assert p1.rating == 2

    p2 = parse_timestamp_and_rating("00:00 - 14:45 In Maidjan **")
    assert p2 is not None
    assert p2.start_sec == 0
    assert p2.end_sec == 14 * 60 + 45
    assert p2.rating == 2
    assert p2.credit_text == "In Maidjan"

    p3 = parse_timestamp_and_rating("The song")
    assert p3 is not None
    assert p3.is_whole_video is True
    assert p3.start_sec == 0

    p4 = parse_timestamp_and_rating("Tiësto ft. Ayrton Senna - Racing Is In My Blood** 4 :30")
    assert p4 is not None
    assert p4.start_sec == 270
    assert p4.rating == 2


def test_parse_invisible_chars_and_youtube_link_t() -> None:
    p = parse_timestamp_and_rating(
        "Cosmic Gate - Exploration Of Space (Tiësto Edit)*\u200c 51:45"
    )
    assert p is not None
    assert p.rating == 1
    assert p.start_sec == 51 * 60 + 45

    p_link = parse_timestamp_and_rating(
        "Tiësto - ID**", link_urls=["https://www.youtube.com/watch?v=r6fO-Ki9LzE&t=813s"]
    )
    assert p_link is not None
    assert p_link.start_sec == 813
    assert p_link.rating == 2


def test_classify_tracks_and_strip_labels() -> None:
    c_id = classify_and_parse_credit("ARTBAT – ID [Pray for you]")
    assert c_id.track_kind == TrackKind.UNRELEASED_ID
    assert c_id.artist == "ARTBAT"
    assert "[Pray for you]" in c_id.title

    c_unr = classify_and_parse_credit("ARTBAT – You're My Temptation (unr)")
    assert c_unr.track_kind == TrackKind.UNRELEASED_ID

    c_mash = classify_and_parse_credit(
        "RÜFÜS DU SOL vs. Steve Angello & Dimitri Vangelis & Wyman - Innerbloom vs. Payback (Steve Angello Mashup)"
    )
    assert c_mash.track_kind == TrackKind.MASHUP
    assert len(c_mash.mashup_parts) >= 2

    c_vip = classify_and_parse_credit("Fred again.. x Cat Power - I Think Of Angels (freddit)")
    assert c_vip.track_kind == TrackKind.BOOTLEG_VIP

    c_rel = classify_and_parse_credit("ALOK & Ava Max - Car Keys (Ayla) (ALOK Club Mix) [B1 (SONY)]")
    assert c_rel.track_kind == TrackKind.RELEASED
    assert c_rel.artist == "ALOK & Ava Max"
    assert "[B1 (SONY)]" not in c_rel.title
    assert c_rel.mix_name == "ALOK Club Mix"


def test_youtube_id_and_title_normalization() -> None:
    assert extract_youtube_id("Ben_UFO_[eDn4lsHcbAU]_[tag22].mp4") == "eDn4lsHcbAU"
    assert extract_youtube_id("https://www.youtube.com/watch?v=bXGuDe-rMoo") == "bXGuDe-rMoo"
    assert (
        normalize_title_for_match("Armin van Buuren WE1 ｜ Tomorrowland 2025-(720p50).mp4")
        == normalize_title_for_match("Armin van Buuren WE1 | Tomorrowland 2025")
    )


def test_titles_match_safely_prevents_false_festival_merges() -> None:
    assert (
        titles_match_safely(
            "ARTBAT - Live at Ultra Music Festival Miami 2025",
            "Calvin Harris - Live at Ultra Music Festival Miami 2024",
        )
        == 0.0
    )
    assert (
        titles_match_safely(
            "Alok | Tomorrowland Winter 2026",
            "Alok | Tomorrowland Brasil 2025",
        )
        == 0.0
    )
    assert (
        titles_match_safely(
            "Anyma WE1 | Tomorrowland 2024",
            "Sub Focus WE1 | Tomorrowland 2025",
        )
        == 0.0
    )
    assert (
        titles_match_safely(
            "Sigur.Ros.Inni.2011 - Title 01.mp4",
            "Sigur.Ros.Inni.2011 - Title 06.mp4",
        )
        == 0.0
    )
    assert (
        titles_match_safely(
            "Heilung ｜ LIFA - Full Show-(720p25).mp4",
            "Heilung | LIFA - Full Show",
        )
        >= 0.9
    )
