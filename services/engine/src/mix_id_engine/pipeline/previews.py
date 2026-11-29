from __future__ import annotations

from dataclasses import dataclass

import httpx

from mix_id_engine.models import PreviewProvider


@dataclass
class PreviewMatch:
    preview_url: str = ""
    provider: PreviewProvider = PreviewProvider.NONE
    duration_sec: int | None = None
    isrc: str = ""
    external_url: str = ""


async def fetch_preview(artist: str, title: str, *, youtube_fallback_url: str = "") -> PreviewMatch:
    """Resolve a 30s studio preview via Deezer -> Apple iTunes -> YouTube fallback."""
    query = f"{artist} {title}".strip()
    if not query:
        return PreviewMatch()

    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1. Deezer public search API (free, keyless)
        try:
            r = await client.get("https://api.deezer.com/search", params={"q": query, "limit": 3})
            if r.status_code == 200:
                data = r.json().get("data", [])
                for item in data:
                    if item.get("preview"):
                        return PreviewMatch(
                            preview_url=item["preview"],
                            provider=PreviewProvider.DEEZER,
                            duration_sec=item.get("duration"),
                            isrc=item.get("isrc", ""),
                            external_url=item.get("link", ""),
                        )
        except httpx.HTTPError:
            pass

        # 2. Apple iTunes search API (free, keyless)
        try:
            r = await client.get(
                "https://itunes.apple.com/search",
                params={"term": query, "entity": "song", "limit": 3},
            )
            if r.status_code == 200:
                results = r.json().get("results", [])
                for item in results:
                    if item.get("previewUrl"):
                        ms = item.get("trackTimeMillis")
                        return PreviewMatch(
                            preview_url=item["previewUrl"],
                            provider=PreviewProvider.ITUNES,
                            duration_sec=(ms // 1000) if ms else None,
                            external_url=item.get("trackViewUrl", ""),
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
