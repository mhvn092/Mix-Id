from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from mix_id_engine.models import PreviewProvider

_COLLAB_SPLIT_RE = re.compile(r"\s*(?:,|&|\bft\.?\b|\bfeat\.?\b|\bx\b)\s*", re.IGNORECASE)


@dataclass
class PreviewMatch:
    preview_url: str = ""
    provider: PreviewProvider = PreviewProvider.NONE
    duration_sec: int | None = None
    isrc: str = ""
    external_url: str = ""


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 2}


def _strip_mix_parens(title: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*", " ", title).strip()


def _matches_track(
    req_artist: str, req_title: str, got_artist: str, got_title: str
) -> bool:
    """Reject completely unrelated covers by checking primary artist + title token overlap."""
    req_a = _tokens(req_artist)
    got_a = _tokens(got_artist)
    req_t = _tokens(_strip_mix_parens(req_title))
    got_t = _tokens(_strip_mix_parens(got_title))
    if req_t and got_t and not (req_t & got_t):
        return False
    if req_a and got_a and not (req_a & got_a):
        return False
    return True


def _build_queries(artist: str, title: str) -> list[str]:
    queries: list[str] = []
    full = f"{artist} {title}".strip()
    if full:
        queries.append(full)
    primary_artist = _COLLAB_SPLIT_RE.split(artist.strip())[0].strip() if artist else ""
    base_title = _strip_mix_parens(title)
    if primary_artist and title:
        q2 = f"{primary_artist} {title}".strip()
        if q2 not in queries:
            queries.append(q2)
    if primary_artist and base_title and base_title != title:
        q3 = f"{primary_artist} {base_title}".strip()
        if q3 not in queries:
            queries.append(q3)
    return queries


async def fetch_preview(artist: str, title: str, *, youtube_fallback_url: str = "") -> PreviewMatch:
    """Resolve a 30s studio preview via Apple iTunes (non-expiring) -> Deezer -> YouTube fallback."""
    queries = _build_queries(artist, title)
    if not queries:
        return PreviewMatch()

    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1. Apple iTunes Search API (permanent unsigned URLs that never expire)
        for q in queries:
            try:
                r = await client.get(
                    "https://itunes.apple.com/search",
                    params={"term": q, "entity": "song", "limit": 5},
                )
                if r.status_code == 200:
                    for item in r.json().get("results", []):
                        p_url = item.get("previewUrl")
                        if not p_url:
                            continue
                        if not _matches_track(
                            artist,
                            title,
                            str(item.get("artistName", "")),
                            str(item.get("trackName", "")),
                        ):
                            continue
                        ms = item.get("trackTimeMillis")
                        return PreviewMatch(
                            preview_url=p_url,
                            provider=PreviewProvider.ITUNES,
                            duration_sec=(ms // 1000) if ms else None,
                            external_url=item.get("trackViewUrl", ""),
                        )
            except httpx.HTTPError:
                pass

        # 2. Deezer Public Search API fallback
        for q in queries:
            try:
                r = await client.get(
                    "https://api.deezer.com/search", params={"q": q, "limit": 5}
                )
                if r.status_code == 200:
                    for item in r.json().get("data", []):
                        p_url = item.get("preview")
                        if not p_url:
                            continue
                        if not _matches_track(
                            artist,
                            title,
                            str(item.get("artist", {}).get("name", "")),
                            str(item.get("title", "")),
                        ):
                            continue
                        return PreviewMatch(
                            preview_url=p_url,
                            provider=PreviewProvider.DEEZER,
                            duration_sec=item.get("duration"),
                            isrc=item.get("isrc", ""),
                            external_url=item.get("link", ""),
                        )
            except httpx.HTTPError:
                pass

    if youtube_fallback_url:
        return PreviewMatch(
            preview_url=youtube_fallback_url,
            provider=PreviewProvider.YOUTUBE,
            external_url=youtube_fallback_url,
        )
    return PreviewMatch()
