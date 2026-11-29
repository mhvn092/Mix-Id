from pathlib import Path

from mix_id_engine.db import MixDatabase
from mix_id_engine.gdoc_importer import import_gdoc_body_json
from mix_id_engine.models import DownloadState, SetVerdict


def _make_para(text: str, style: str = "NORMAL_TEXT", link: str | None = None) -> dict:
    tr: dict = {"content": text + "\n", "textStyle": {"bold": style != "NORMAL_TEXT"}}
    if link:
        tr["textStyle"]["link"] = {"url": link}
    return {"paragraph": {"paragraphStyle": {"namedStyleType": style}, "elements": [{"textRun": tr}]}}


def test_gdoc_importer_parses_headed_and_verdict_sections(tmp_path: Path) -> None:
    body = {
        "content": [
            _make_para("Mixes"),
            _make_para("Tiësto - Live at Giza", style="HEADING_2"),
            _make_para("0:13:33 Tiësto - ID**", link="https://www.youtube.com/watch?v=r6fO-Ki9LzE&t=813s"),
            _make_para("0:28:55 Anyma & Solomun - Till I Die**", link="https://www.youtube.com/watch?v=r6fO-Ki9LzE&t=1735s"),
            _make_para("Atomos.mp4"),
            _make_para("DELETE"),
            _make_para("Sigur.Ros.Inni.2011"),
            _make_para("Title 02_01.mp4"),
            _make_para("NO-download"),
            _make_para("KEEP"),
            _make_para("Heilung | LIFA - Full Show"),
            _make_para("29:00 *** Krigsgaldr"),
            _make_para("KEEP"),
        ]
    }
    db = MixDatabase(tmp_path / "gdoc.db")
    try:
        res = import_gdoc_body_json(db, body)
        assert res["sets_created"] == 4
        sets = {s.title: s for s in db.list_sets()}
        assert sets["Atomos.mp4"].verdict == SetVerdict.DELETE
        assert sets["Sigur.Ros.Inni.2011 - Title 02_01.mp4"].no_download_set is True
        assert sets["Heilung | LIFA - Full Show"].verdict == SetVerdict.KEEP

        tracks = db.list_tracks()
        states = {t.canonical_title: t.download_state for t in tracks}
        assert states["ID"] == DownloadState.WATCHLIST_ID
        assert states["Till I Die"] == DownloadState.QUEUED
    finally:
        db.close()
