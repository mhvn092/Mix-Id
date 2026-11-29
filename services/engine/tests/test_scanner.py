from pathlib import Path

from mix_id_engine.db import MixDatabase
from mix_id_engine.models import MixSet, SetVerdict
from mix_id_engine.scanner import compute_fast_hash, scan_watch_roots


def test_fast_hash_survives_rename_and_links_file(tmp_path: Path) -> None:
    mix_dir = tmp_path / "Mixes"
    favs_dir = mix_dir / "Favs"
    mix_dir.mkdir()
    favs_dir.mkdir()

    file_a = mix_dir / "Some Set-(720p30).mp4"
    file_a.write_bytes(b"HEADER" + b"X" * 200_000 + b"FOOTER")
    h1 = compute_fast_hash(file_a)

    # Move & rename into Favs/
    file_b = favs_dir / "Renamed Set.mp4"
    file_a.rename(file_b)
    h2 = compute_fast_hash(file_b)
    assert h1 == h2

    db = MixDatabase(tmp_path / "test.db")
    try:
        db.upsert_set(MixSet(title="Original Title", fast_hash=h1, verdict=SetVerdict.KEEP))
        res = scan_watch_roots(db, [str(mix_dir)], favs_subdir="Favs")
        assert res["linked_existing"] == 1
        linked = db.find_set_by_fast_hash(h1)
        assert linked is not None
        assert linked.local_rel_path == "Favs/Renamed Set.mp4"
        assert linked.verdict == SetVerdict.AMAZING
    finally:
        db.close()
