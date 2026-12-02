import json
from pathlib import Path

from fastapi.testclient import TestClient

from mix_id_engine.api import create_app
from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import DeviceFile, Mark, MixSet, QualityProfile, SetVerdict


def test_settings_and_in_app_oauth_endpoints(tmp_path: Path) -> None:
    cfg = AppConfig(
        project_root=tmp_path,
        data_dir=str(tmp_path / "data"),
        watch_roots=[str(tmp_path / "Mixes")],
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Built-in desktop app UI
        r_ui = client.get("/")
        assert r_ui.status_code == 200
        assert "Sign in with Google" in r_ui.text

        # Initial auth status
        r_auth = client.get("/auth/google/status")
        assert r_auth.status_code == 200
        assert r_auth.json()["signed_in"] is False
        assert r_auth.json()["has_client_secrets"] is False

        # Reject invalid JSON client secret
        r_bad = client.post("/auth/google/client-secrets", json={"json_content": "{}"})
        assert r_bad.status_code == 400

        # Accept valid Desktop OAuth JSON
        valid_secret = json.dumps(
            {"installed": {"client_id": "123.apps.googleusercontent.com", "project_id": "mix-id"}}
        )
        r_ok = client.post("/auth/google/client-secrets", json={"json_content": valid_secret})
        assert r_ok.status_code == 200
        assert client.get("/auth/google/status").json()["has_client_secrets"] is True

        # Update settings in-app
        r_put = client.put(
            "/settings",
            json={
                "soulseek_quality_profile": QualityProfile.FLAC_PREFERRED.value,
                "soulseek_username": "dj_test",
                "ai_worker_enabled": True,
                "youtube_cookies_from_browser": "chrome",
            },
        )
        assert r_put.status_code == 200
        body = r_put.json()
        assert body["soulseek_quality_profile"] == QualityProfile.FLAC_PREFERRED.value
        assert body["soulseek_username"] == "dj_test"
        assert body["ai_worker_enabled"] is True
        assert body["youtube_cookies_from_browser"] == "chrome"
        assert (tmp_path / "config.toml").exists()


def test_safe_delete_guard_returns_409_via_api(tmp_path: Path) -> None:
    cfg = AppConfig(
        project_root=tmp_path,
        data_dir=str(tmp_path / "data"),
        watch_roots=[str(tmp_path / "Mixes")],
    )
    mix_file = tmp_path / "Mixes" / "set.mp4"
    mix_file.parent.mkdir(parents=True)
    mix_file.write_bytes(b"fake_mp4")

    db = MixDatabase(cfg.db_path)
    s = MixSet(title="Delete Test Set", verdict=SetVerdict.LISTENING)
    db.upsert_set(s)
    db.upsert_device_file(
        DeviceFile(set_id=s.set_id, local_uri=str(mix_file), file_size=8, mtime_ns=1, fast_hash="h")
    )
    m = Mark(set_id=s.set_id, start_sec=90, raw_label="01:30", rating=3)
    db.upsert_mark(m)
    db.close()

    app = create_app(cfg)
    with TestClient(app) as client:
        r_marks = client.get("/marks")
        assert r_marks.status_code == 200
        assert len(r_marks.json()) == 1
        assert r_marks.json()[0]["set_title"] == "Delete Test Set"

        # Trying to delete+trash a set with an unharvested *** mark must return 409 Conflict
        r_del = client.patch(
            f"/sets/{s.set_id}",
            json={"verdict": "DELETE", "trash_file": True},
        )
        assert r_del.status_code == 409
        assert mix_file.exists()

        # Nonexistent candidate preview returns 404
        r_prev = client.get("/candidates/nonexistent-id/preview")
        assert r_prev.status_code == 404

        # Enriched sets endpoint includes counts and ready_to_archive
        r_enr = client.get("/sets/enriched")
        assert r_enr.status_code == 200
        assert r_enr.json()[0]["marks_count"] == 1
        assert r_enr.json()[0]["pending_count"] == 1

        # Selective folder preview & import
        extra_file = tmp_path / "Mixes" / "new_mix.mp4"
        extra_file.write_bytes(b"new_mix_bytes")
        r_scan_prev = client.post("/scan/preview", json={"folder": str(tmp_path / "Mixes")})
        assert r_scan_prev.status_code == 200
        items = {it["filename"]: it for it in r_scan_prev.json()["items"]}
        assert items["set.mp4"]["already_imported"] is True
        assert items["new_mix.mp4"]["already_imported"] is False

        r_imp = client.post(
            "/scan/import",
            json={"root": str(tmp_path / "Mixes"), "paths": [str(extra_file)]},
        )
        assert r_imp.status_code == 200
        assert r_imp.json()["created_sets"] == 1

        # Archive verdict support
        r_arch = client.patch(f"/sets/{s.set_id}", json={"verdict": "ARCHIVED"})
        assert r_arch.status_code == 200
        assert r_arch.json()["set"]["verdict"] == "ARCHIVED"


def test_extract_tracklist_and_resolve_all(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    from mix_id_engine.models import PreviewProvider, SetTracklistCue
    from mix_id_engine.pipeline import runner as runner_mod

    cfg = AppConfig(
        project_root=tmp_path,
        data_dir=str(tmp_path / "data"),
        watch_roots=[str(tmp_path / "Mixes")],
    )
    db = MixDatabase(cfg.db_path)
    s = MixSet(
        title="Bulk Cue Test Mix",
        source_url="https://www.youtube.com/watch?v=bulk123",
        youtube_id="bulk123",
    )
    db.upsert_set(s)
    m1 = Mark(set_id=s.set_id, start_sec=120, raw_label="02:00", rating=2)
    m2 = Mark(set_id=s.set_id, start_sec=300, raw_label="05:00", rating=3)
    m_unmatched = Mark(set_id=s.set_id, start_sec=900, raw_label="15:00", rating=1)
    db.upsert_mark(m1)
    db.upsert_mark(m2)
    db.upsert_mark(m_unmatched)
    db.close()

    def fake_yt(cfg_, set_id, yt_id, src_url):
        return [
            SetTracklistCue(
                set_id=set_id,
                cue_index=0,
                cue_start_sec=115,
                cue_end_sec=295,
                raw_entry="Artist A - Track One",
                parsed_artist="Artist A",
                parsed_title="Track One",
            ),
            SetTracklistCue(
                set_id=set_id,
                cue_index=1,
                cue_start_sec=295,
                cue_end_sec=360,
                raw_entry="Artist B - Track Two",
                parsed_artist="Artist B",
                parsed_title="Track Two",
            ),
        ], "youtube warning"

    async def fake_preview(*args, **kwargs):
        return SimpleNamespace(preview_url="", provider=PreviewProvider.NONE, external_url="")

    monkeypatch.setattr(runner_mod, "fetch_youtube_cues_with_status", fake_yt)
    monkeypatch.setattr(runner_mod, "fetch_preview", fake_preview)

    app = create_app(cfg)
    with TestClient(app) as client:
        # Extracting once saves cues and automatically matches pending marks within transition window
        r_ext = client.post(f"/sets/{s.set_id}/extract-tracklist")
        assert r_ext.status_code == 200
        body = r_ext.json()
        assert body["cues_found"] == 2
        assert body["marks_matched"] == 2
        assert body["youtube_error"] == "youtube warning"

        # Remaining unmatched pending mark is processed by resolve-all -> AI_QUEUED (no local file)
        r_all = client.post(f"/sets/{s.set_id}/resolve-all")
        assert r_all.status_code == 200
        all_body = r_all.json()
        assert all_body["processed"] == 1
        assert all_body["ai_queued"] == 1
        assert all_body["errors"] == []

        # Zero-mark sets must not show ready_to_archive; confirmed marks expose confirmed_track
        r_new = client.post("/sets", json={"title": "Empty Set"})
        assert r_new.status_code == 200
        new_id = r_new.json()["set_id"]
        client.patch(f"/sets/{new_id}", json={"verdict": "AMAZING"})
        enr_by_id = {row["set"]["set_id"]: row for row in client.get("/sets/enriched").json()}
        assert enr_by_id[new_id]["ready_to_archive"] is False

        r_conf = client.post(
            f"/marks/{m1.mark_id}/confirm",
            json={"artist": "Artist A", "title": "Track One", "mix_name": "", "track_kind": "RELEASED"},
        )
        assert r_conf.status_code == 200
        set_detail = client.get(f"/sets/{s.set_id}").json()
        m1_row = [row for row in set_detail["marks_with_candidates"] if row["mark"]["mark_id"] == m1.mark_id][0]
        assert m1_row["confirmed_track"]["canonical_artist"] == "Artist A"
        assert m1_row["confirmed_track"]["canonical_title"] == "Track One"

        # New endpoints: track download state update, M3U8 export, missing sldl guard, AI worker guard, ID check, reslice
        tid = m1_row["confirmed_track"]["track_id"]
        r_upd = client.patch(f"/tracks/{tid}", json={"download_state": "DOWNLOADED"})
        assert r_upd.status_code == 200
        assert r_upd.json()["download_state"] == "DOWNLOADED"

        r_m3u8 = client.post("/soulseek/m3u8")
        assert r_m3u8.status_code == 200
        assert r_m3u8.json()["exported"] >= 1

        r_ai = client.post("/ai-worker/run")
        assert r_ai.status_code == 400

        r_ids = client.post("/tracks/check-ids")
        assert r_ids.status_code == 200
        assert "checked" in r_ids.json()

        r_reslice = client.post(f"/marks/{m1.mark_id}/reslice", json={"offset_shift_sec": 20})
        assert r_reslice.status_code == 200
        assert "No local" in r_reslice.json()["error"]


def test_tracklist_rematch_replaces_stale_cue_candidates(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from mix_id_engine.models import Candidate, MarkStatus, PreviewProvider, StageSource
    from mix_id_engine.pipeline import runner
    from mix_id_engine.pipeline.youtube_stage import parse_tracklist_text_block

    cfg = AppConfig(project_root=tmp_path)
    mix = MixSet(title="Sub Focus", youtube_id="subfocus")
    mark = Mark(set_id=mix.set_id, start_sec=2816, status=MarkStatus.NEEDS_REVIEW)
    stale = Candidate(
        mark_id=mark.mark_id,
        stage_source=StageSource.YT_API_COMMENTS,
        title="Dance",
        confidence=0.92,
    )
    fingerprint = Candidate(mark_id=mark.mark_id, stage_source=StageSource.SHAZAM, rank=3)
    cues = parse_tracklist_text_block(
        mix.set_id,
        "44:52 DRZ - Dance\n45:57 Fred again.. - Victory Lap (Sudley Bootleg)\n"
        "47:06 Tiësto - Won't Be Possible\n44:52 DRZ - Dance",
        "",
    )
    db = MixDatabase(cfg.db_path)
    db.upsert_set(mix)
    db.upsert_mark(mark)
    db.replace_set_tracklist(mix.set_id, cues)
    db.add_candidate(stale)
    db.add_candidate(fingerprint)

    async def fake_preview(*args):
        return SimpleNamespace(preview_url="", provider=PreviewProvider.NONE, external_url="")

    monkeypatch.setattr(runner, "fetch_preview", fake_preview)

    try:
        for _ in range(2):
            assert asyncio.run(runner.apply_cues_to_pending_marks(cfg, db, mix)) == 1
            candidates = db.list_candidates(mark.mark_id)
            assert [c.title for c in candidates[:2]] == ["Victory Lap", "Won't Be Possible"]
            assert [c.candidate_id for c in candidates[2:]] == [fingerprint.candidate_id]
    finally:
        db.close()


def test_ok_marks_can_queue_and_rerate_their_identified_track(tmp_path: Path) -> None:
    from mix_id_engine.pipeline.youtube_stage import parse_tracklist_text_block

    cfg = AppConfig(project_root=tmp_path, server={"enable_mdns": False})
    mix = MixSet(title="Test mix", no_download_set=True)
    db = MixDatabase(cfg.db_path)
    db.upsert_set(mix)
    db.replace_set_tracklist(mix.set_id, parse_tracklist_text_block(
        mix.set_id, "01:00 Artist - Song (DJ Bootleg)", ""
    ))
    db.close()

    with TestClient(create_app(cfg)) as client:
        def add_mark(rating: int) -> str:
            return client.post(f"/sets/{mix.set_id}/marks", json={
                "start_sec": 60, "rating": rating,
            }).json()["mark_id"]

        def confirm_cue(mark_id: str, queue: bool = False) -> dict:
            response = client.post(f"/marks/{mark_id}/confirm", json={
                "artist": "Artist", "title": "Song", "cue_index": 0, "queue_download": queue,
            })
            response.raise_for_status()
            return response.json()["track"]

        mark_id = add_mark(0)
        track = confirm_cue(mark_id, queue=True)
        assert track["max_rating"] == 0
        assert track["download_state"] == "QUEUED"
        assert track["mix_or_version"] == "DJ Bootleg"
        track_url = f"/tracks/{track['track_id']}"
        exported = client.post("/soulseek/export")
        exported.raise_for_status()
        assert "Song (DJ Bootleg)" in cfg.resolved_data_dir.joinpath("sldl_queue.csv").read_text()

        other_mark_id = add_mark(3)
        assert confirm_cue(other_mark_id)["max_rating"] == 3
        assert client.patch(f"/marks/{mark_id}", json={"rating": 2}).json()["rating"] == 2
        assert client.get("/tracks").json()[0]["max_rating"] == 3
        assert client.patch(f"/marks/{other_mark_id}", json={"rating": 0}).json()["rating"] == 0
        assert client.get("/tracks").json()[0]["max_rating"] == 2
        assert client.patch(f"/marks/{mark_id}", json={"rating": 4}).status_code == 422
        assert client.get("/tracks").json()[0]["download_state"] == "QUEUED"
        assert client.patch(track_url, json={"download_state": "SKIPPED"}).is_success
        assert client.patch(track_url, json={"download_state": "QUEUED"}).is_success

        mashup = client.post(f"/marks/{add_mark(0)}/confirm", json={
            "artist": "DJ", "title": "Named Mashup", "track_kind": "MASHUP",
        }).json()["track"]
        assert mashup["download_state"] == "NOT_QUEUED"
        queued_mashup = client.patch(
            f"/tracks/{mashup['track_id']}", json={"download_state": "QUEUED"}
        )
        queued_mashup.raise_for_status()
        assert queued_mashup.json()["soulseek_query"] == "DJ - Named Mashup"


def test_mark_preview_routes_studio_audio_and_mix_clips(tmp_path: Path, monkeypatch) -> None:
    import httpx

    from mix_id_engine import api
    from mix_id_engine.models import MarkStatus, PreviewProvider
    from mix_id_engine.pipeline.previews import PreviewMatch

    cfg = AppConfig(project_root=tmp_path, server={"enable_mdns": False})
    mix = MixSet(title="Preview test")
    db = MixDatabase(cfg.db_path)
    db.upsert_set(mix)
    track = db.upsert_canonical_track(artist="Main Artist", title="Main Song")
    confirmed = Mark(set_id=mix.set_id, status=MarkStatus.CONFIRMED, confirmed_track_id=track.track_id)
    db.upsert_mark(confirmed)
    unidentified = Mark(set_id=mix.set_id)
    db.upsert_mark(unidentified)
    db.close()
    for mark in (confirmed, unidentified):
        (cfg.snippets_dir / f"{mark.mark_id}.opus").write_bytes(b"mix clip")

    lookups = []

    async def fake_preview(artist, title):
        lookups.append((artist, title))
        return PreviewMatch("https://example.test/audio", PreviewProvider.ITUNES)

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(
        200, headers={"content-type": "audio/x-m4a"}, content=b"studio preview"
    ))
    monkeypatch.setattr(api, "fetch_preview", fake_preview)
    monkeypatch.setattr(api.httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=transport, **kwargs
    ))
    with TestClient(create_app(cfg)) as client:
        clip = client.get(f"/marks/{unidentified.mark_id}/preview")
        assert clip.content == b"mix clip"
        assert lookups == []
        preview = client.get(f"/marks/{confirmed.mark_id}/preview")
        assert preview.content == b"studio preview"
        assert preview.headers["content-type"] == "audio/mp4"
        assert lookups == [("Main Artist", "Main Song")]
        transport.handler = lambda _: httpx.Response(404)
        assert client.get(f"/marks/{confirmed.mark_id}/preview").content == b"mix clip"


def test_sockseek_and_sldl_cli_args(tmp_path: Path) -> None:
    from mix_id_engine.soulseek import build_sldl_args

    cfg = AppConfig(project_root=tmp_path, data_dir=str(tmp_path / "data"))
    csv_path = tmp_path / "data" / "sldl_queue.csv"
    dl_dir = tmp_path / "dl"

    sock_args = build_sldl_args(cfg, csv_path, dl_dir, binary_path="/usr/local/bin/sockseek")
    assert sock_args[0] == "/usr/local/bin/sockseek"
    assert "-o" in sock_args
    assert "--no-progress" in sock_args
    assert "--remove-ft" in sock_args
    assert "--remove-brackets" in sock_args
    assert "--print" not in sock_args

    sldl_args = build_sldl_args(cfg, csv_path, dl_dir, binary_path="sldl")
    assert sldl_args[0] == "sldl"
    assert "--path" in sldl_args


def test_sync_downloaded_tracks_uses_sockseek_index_and_serves_audio(tmp_path: Path) -> None:
    dl_dir = tmp_path / "dl"
    q_dir = dl_dir / "sldl_queue"
    q_dir.mkdir(parents=True)
    audio_file = q_dir / "0105 - Explore Your Future.flac"
    audio_file.write_bytes(b"fake flac bytes")
    (q_dir / "_index.csv").write_text(
        "filepath,artist,album,title,length,tracktype,state,failurereason\n"
        "./0105 - Explore Your Future.flac,Anyma,,Explore Your Future,-1,0,3,0\n"
        ",Fred again.. & Rampa,,The Longest,-1,0,2,9\n",
        encoding="utf-8",
    )

    cfg = AppConfig(
        project_root=tmp_path,
        data_dir=str(tmp_path / "data"),
        download_dir=str(dl_dir),
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        s = client.post("/sets", json={"title": "Mix", "artist": "DJ"}).json()
        m1 = client.post(f"/sets/{s['set_id']}/marks", json={"start_sec": 60, "rating": 2}).json()
        m2 = client.post(f"/sets/{s['set_id']}/marks", json={"start_sec": 120, "rating": 2}).json()
        client.post(f"/marks/{m1['mark_id']}/confirm", json={"artist": "Anyma", "title": "Explore Your Future"})
        client.post(f"/marks/{m2['mark_id']}/confirm", json={"artist": "Fred again.. & Rampa", "title": "The Longest"})

        sync_res = client.post("/soulseek/sync")
        assert sync_res.status_code == 200
        body = sync_res.json()
        assert body["matched"] == 1
        assert body["unmatched"] == 1
        assert "The Longest" in body["logs"]

        tracks = client.get("/tracks").json()
        matched_t = next(t for t in tracks if t["canonical_title"] == "Explore Your Future")
        assert matched_t["download_state"] == "DOWNLOADED"
        assert matched_t["downloaded_rel_path"] == "sldl_queue/0105 - Explore Your Future.flac"

        audio_res = client.get(f"/tracks/{matched_t['track_id']}/audio")
        assert audio_res.status_code == 200
        assert audio_res.content == b"fake flac bytes"

        preview_res = client.get(f"/tracks/{matched_t['track_id']}/preview")
        assert preview_res.status_code == 200
        assert preview_res.content == b"fake flac bytes"

        mark_preview_res = client.get(f"/marks/{m1['mark_id']}/preview")
        assert mark_preview_res.status_code == 200
        assert mark_preview_res.content == b"fake flac bytes"

        m3 = client.post(f"/sets/{s['set_id']}/marks", json={"start_sec": 180, "rating": 2}).json()
        client.post(
            f"/marks/{m3['mark_id']}/confirm",
            json={"artist": "Sub Focus", "title": "ID (How Far)", "track_kind": "UNRELEASED_ID"},
        )
        tracks2 = client.get("/tracks").json()
        unrel = next(t for t in tracks2 if t["canonical_title"] == "ID (How Far)")
        assert unrel["download_state"] == "WATCHLIST_ID"

        reclassified = client.patch(
            f"/tracks/{unrel['track_id']}",
            json={
                "canonical_artist": "Sub Focus",
                "canonical_title": "How Far",
                "track_kind": "RELEASED",
                "download_state": "QUEUED",
            },
        )
        assert reclassified.status_code == 200
        assert reclassified.json()["track_kind"] == "RELEASED"
        assert reclassified.json()["download_state"] == "QUEUED"
        assert reclassified.json()["soulseek_query"] == "Sub Focus - How Far"


def test_manual_done_batch_status_and_cross_system_reconciliation(tmp_path: Path) -> None:
    from mix_id_engine.models import DeviceFile
    from mix_id_engine.scanner import scan_watch_roots

    cfg = AppConfig(project_root=tmp_path, data_dir=str(tmp_path / "data"))
    app = create_app(cfg)
    with TestClient(app) as client:
        s = client.post("/sets", json={"title": "Heilung LIFA Live", "artist": "Heilung"}).json()
        sid = s["set_id"]
        client.post(f"/sets/{sid}/marks", json={"start_sec": 300, "rating": 2})

        patched = client.patch(f"/sets/{sid}", json={"manual_done": True})
        assert patched.status_code == 200
        assert patched.json()["set"]["manual_done"] is True

        enriched = {row["set"]["set_id"]: row for row in client.get("/sets/enriched").json()}
        assert enriched[sid]["ready_to_archive"] is True
        assert enriched[sid]["favs_count"] == 1

        hidden = client.patch(f"/sets/{sid}", json={"hide_ided": True})
        assert hidden.status_code == 200
        enriched2 = {row["set"]["set_id"]: row for row in client.get("/sets/enriched").json()}
        assert enriched2[sid]["ready_to_archive"] is False

        s_ok = client.post("/sets", json={"title": "OK Only Set", "artist": "DJ"}).json()
        m_ok = client.post(f"/sets/{s_ok['set_id']}/marks", json={"start_sec": 60, "rating": 0}).json()
        client.post(f"/marks/{m_ok['mark_id']}/confirm", json={"artist": "DJ", "title": "Intro"})
        enriched3 = {row["set"]["set_id"]: row for row in client.get("/sets/enriched").json()}
        assert enriched3[s_ok["set_id"]]["favs_count"] == 0
        assert enriched3[s_ok["set_id"]]["ready_to_archive"] is False

        status_empty = client.post("/sets/identify-batch", json={"set_ids": []})
        assert status_empty.status_code == 200
        assert status_empty.json()["running"] is False

    # Verify cross-system title reconciliation when old device_file path no longer exists
    from mix_id_engine.db import MixDatabase

    db = MixDatabase(cfg.db_path)
    try:
        db.upsert_device_file(
            DeviceFile(
                set_id=sid,
                local_uri="/old/windows/path/Heilung LIFA Live.mp3",
                file_size=100,
                mtime_ns=1,
                fast_hash="oldhash",
            )
        )
        new_root = tmp_path / "linux_mixes"
        new_root.mkdir()
        mp3 = new_root / "Heilung LIFA Live.mp3"
        mp3.write_bytes(b"ID3" + b"\x00" * 1024)
        res = scan_watch_roots(db, [str(new_root)])
        assert res["linked_existing"] == 1
        assert db.get_device_file(sid).local_uri == str(mp3.resolve())  # type: ignore[union-attr]
    finally:
        db.close()


def test_soulseek_csv_sanitization_and_index_matching(tmp_path: Path) -> None:
    import csv as pycsv

    from mix_id_engine.models import Track
    from mix_id_engine.soulseek import (
        clean_soulseek_artist,
        clean_soulseek_artist_variants,
        clean_soulseek_title,
        export_soulseek_csv,
        sync_downloaded_tracks,
    )

    assert clean_soulseek_artist("Fred again.. & Anderson .Paak ft. CHIKA") == "Fred again & Anderson .Paak"
    assert clean_soulseek_artist("YOTTO ft. Møøne") == "YOTTO"
    assert clean_soulseek_artist("Metro Boomin - Red Bull Symphonic (Full Performance)") == "Metro Boomin"
    assert "Low Roar" in clean_soulseek_artist_variants("Death Stranding | Low Roar and Cinematic Ambience | 4K")
    assert "Tiesto" in clean_soulseek_artist_variants("Daniel Lopatin", "I Love You, Tokyo (Tiësto Rework")
    assert clean_soulseek_title("Hannah (The Sun) [ATLANTIC (WARNER MUSIC") == "Hannah (The Sun)"
    assert clean_soulseek_title("I’ll Keep Coming") == "I'll Keep Coming"
    assert clean_soulseek_title("I Love You, Tokyo (Tiësto Rework") == "I Love You, Tokyo Tiesto Rework"
    assert clean_soulseek_title("Hollow W MEDUZA ft. Shells - Born To Love") == "Hollow"

    dl_dir = tmp_path / "dl"
    q_dir = dl_dir / "sldl_queue"
    q_dir.mkdir(parents=True)
    audio = q_dir / "Hannah.flac"
    audio.write_bytes(b"flac")
    (q_dir / "_index.csv").write_text(
        "filepath,artist,album,title,length,tracktype,state,failurereason\n"
        "./Hannah.flac,Fred again,,Hannah (The Sun),-1,0,1,0\n",
        encoding="utf-8",
    )

    cfg = AppConfig(project_root=tmp_path, data_dir=str(tmp_path / "data"), download_dir=str(dl_dir))
    from mix_id_engine.db import MixDatabase

    db = MixDatabase(cfg.db_path)
    try:
        t = Track(
            canonical_artist="Fred again..",
            canonical_title="Hannah (The Sun) [ATLANTIC (WARNER MUSIC",
            max_rating=2,
            soulseek_query="Fred again.. - Hannah (The Sun) [ATLANTIC (WARNER MUSIC",
        )
        db.conn.execute(
            """
            INSERT INTO tracks (
                track_id, canonical_key, canonical_artist, canonical_title, mix_or_version, track_kind,
                max_rating, soulseek_query, download_state, updated_at, dirty
            ) VALUES (?, 'fred|hannah|', ?, ?, '', 'RELEASED', 2, ?, 'QUEUED', '2026-01-01T00:00:00Z', 1)
            """,
            (t.track_id, t.canonical_artist, t.canonical_title, t.soulseek_query),
        )
        db.conn.commit()
        csv_out = tmp_path / "sldl_queue.csv"
        export_soulseek_csv(db, csv_out)
        rows = list(pycsv.DictReader(csv_out.open(encoding="utf-8")))
        assert rows[0]["Artist"] == "Fred again"
        assert rows[0]["Title"] == "Hannah (The Sun)"

        sync = sync_downloaded_tracks(cfg, db)
        assert sync["matched"] == 1
    finally:
        db.close()
