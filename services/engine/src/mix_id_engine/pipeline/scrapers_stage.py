from __future__ import annotations

import re

import httpx

from mix_id_engine.config import AppConfig
from mix_id_engine.models import SetTracklistCue
from mix_id_engine.parser import classify_and_parse_credit, ts_to_seconds


async def search_mixes_wiki(set_id: str, query: str) -> list[SetTracklistCue]:
    """Query mixes.wiki MediaWiki API for DJ set tracklists (underground house/techno/Boiler Room)."""
    api_url = "https://mixes.wiki/w/api.php"
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        try:
            r = await client.get(
                api_url,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": 3,
                    "format": "json",
                },
            )
            if r.status_code != 200:
                return []
            hits = r.json().get("query", {}).get("search", [])
            if not hits:
                return []
            page_title = hits[0]["title"]
            page_url = f"https://mixes.wiki/wiki/{page_title.replace(' ', '_')}"

            pr = await client.get(
                api_url,
                params={
                    "action": "parse",
                    "page": page_title,
                    "prop": "wikitext",
                    "format": "json",
                },
            )
            if pr.status_code != 200:
                return []
            wikitext = pr.json().get("parse", {}).get("wikitext", {}).get("*", "")
        except httpx.HTTPError:
            return []

    cues: list[SetTracklistCue] = []
    line_re = re.compile(r"^[#*]\s*(?:\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*)?(.+)$")
    for line in wikitext.splitlines():
        m = line_re.match(line.strip())
        if not m:
            continue
        ts_str, credit = m.group(1), m.group(2).strip()
        if " - " not in credit and not ts_str:
            continue
        parsed = classify_and_parse_credit(credit)
        cues.append(
            SetTracklistCue(
                set_id=set_id,
                cue_index=len(cues),
                cue_start_sec=ts_to_seconds(ts_str) if ts_str else None,
                raw_entry=credit,
                parsed_artist=parsed.artist,
                parsed_title=parsed.title,
                track_kind=parsed.track_kind,
                is_overlay_w=parsed.is_overlay_w,
                source_url=page_url,
            )
        )
    return cues


async def search_setlist_fm(cfg: AppConfig, set_id: str, artist: str) -> list[SetTracklistCue]:
    """Query Setlist.fm API for live band/concert sets when an API key is configured."""
    if not cfg.apis.setlist_fm_api_key or not artist:
        return []
    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            r = await client.get(
                "https://api.setlist.fm/rest/1.0/search/setlists",
                params={"artistName": artist, "p": 1},
                headers={
                    "Accept": "application/json",
                    "x-api-key": cfg.apis.setlist_fm_api_key,
                },
            )
            if r.status_code != 200:
                return []
            setlists = r.json().get("setlist", [])
            if not setlists:
                return []
            first = setlists[0]
            url = first.get("url", "")
            cues: list[SetTracklistCue] = []
            for s in first.get("sets", {}).get("set", []):
                for song in s.get("song", []):
                    name = song.get("name", "").strip()
                    if not name:
                        continue
                    cues.append(
                        SetTracklistCue(
                            set_id=set_id,
                            cue_index=len(cues),
                            raw_entry=f"{artist} - {name}",
                            parsed_artist=artist,
                            parsed_title=name,
                            source_url=url,
                        )
                    )
            return cues
        except httpx.HTTPError:
            return []
