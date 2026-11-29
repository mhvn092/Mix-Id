from __future__ import annotations

import json
from dataclasses import dataclass

import httpx
import trafilatura

from mix_id_engine.config import AppConfig
from mix_id_engine.models import Candidate, Mark, MarkStatus, MixSet, StageSource
from mix_id_engine.parser import classify_and_parse_credit, seconds_to_ts


@dataclass
class VerifiedAICandidate:
    artist: str
    title: str
    mix_name: str
    confidence: float
    source_url: str
    evidence_quote: str


def verify_quote_grounded(cand: VerifiedAICandidate, fetched_pages: dict[str, str]) -> bool:
    """Anti-hallucination guardrail: evidence_quote MUST exist verbatim in the fetched page text."""
    if not cand.source_url or not cand.evidence_quote or len(cand.evidence_quote.strip()) < 6:
        return False
    page_text = fetched_pages.get(cand.source_url, "")
    if not page_text:
        return False
    return cand.evidence_quote.strip().lower() in page_text.lower()


async def searxng_search(searxng_url: str, query: str, limit: int = 4) -> list[str]:
    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            r = await client.get(
                f"{searxng_url.rstrip('/')}/search",
                params={"q": query, "format": "json"},
            )
            if r.status_code != 200:
                return []
            results = r.json().get("results", [])
            return [str(item["url"]) for item in results[:limit] if item.get("url")]
        except httpx.HTTPError:
            return []


async def fetch_clean_pages(urls: list[str]) -> dict[str, str]:
    pages: dict[str, str] = {}
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        for url in urls:
            try:
                r = await client.get(url, headers={"User-Agent": "Mix-ID-Bot/0.1"})
                if r.status_code != 200:
                    continue
                extracted = trafilatura.extract(r.text) or ""
                if extracted:
                    pages[url] = extracted[:12000]
            except httpx.HTTPError:
                continue
    return pages


async def run_windows_ai_investigation(
    cfg: AppConfig, mix: MixSet, mark: Mark
) -> tuple[MarkStatus, list[Candidate]]:
    """Stage 4 (Windows-only): SearXNG search + Ollama structured extraction with quote guardrail."""
    if not cfg.ai_worker.enabled:
        return MarkStatus.AI_QUEUED, []

    ts_label = seconds_to_ts(mark.start_sec)
    queries = [
        f'"{mix.title}" tracklist',
        f'"{mix.title}" "{ts_label}"',
        f'site:reddit.com "{mix.title}" tracklist',
    ]
    urls: list[str] = []
    for q in queries:
        for u in await searxng_search(cfg.ai_worker.searxng_url, q, limit=3):
            if u not in urls:
                urls.append(u)
    pages = await fetch_clean_pages(urls[:6])
    if not pages:
        return MarkStatus.UNIDENTIFIED, []

    context_blocks = "\n\n".join(
        f"SOURCE_URL: {u}\nCONTENT:\n{txt[:4000]}" for u, txt in pages.items()
    )
    prompt = (
        f"You are researching what track played at timestamp {ts_label} in the set '{mix.title}'.\n"
        "Return strict JSON: {\"candidates\": [{\"artist\": \"\", \"title\": \"\", "
        "\"mix_name\": \"\", \"confidence\": 0.0, \"source_url\": \"\", \"evidence_quote\": \"\"}]}.\n"
        "RULES: Never guess from memory. Every candidate MUST include an exact verbatim "
        "evidence_quote copied from CONTENT and its matching SOURCE_URL.\n\n"
        f"{context_blocks}"
    )

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            r = await client.post(
                f"{cfg.ai_worker.ollama_url.rstrip('/')}/api/chat",
                json={
                    "model": cfg.ai_worker.ollama_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": "json",
                    "stream": False,
                },
            )
            if r.status_code != 200:
                return MarkStatus.AI_QUEUED, []
            raw_content = r.json().get("message", {}).get("content", "{}")
            parsed = json.loads(raw_content)
        except Exception:
            return MarkStatus.AI_QUEUED, []

    verified_candidates: list[Candidate] = []
    for idx, item in enumerate(parsed.get("candidates", []), start=1):
        vc = VerifiedAICandidate(
            artist=str(item.get("artist", "")),
            title=str(item.get("title", "")),
            mix_name=str(item.get("mix_name", "")),
            confidence=min(1.0, max(0.0, float(item.get("confidence", 0.0)))),
            source_url=str(item.get("source_url", "")),
            evidence_quote=str(item.get("evidence_quote", "")),
        )
        if not verify_quote_grounded(vc, pages):
            continue
        credit = f"{vc.artist} - {vc.title}".strip(" -")
        if vc.mix_name:
            credit = f"{credit} ({vc.mix_name})"
        classified = classify_and_parse_credit(credit)
        verified_candidates.append(
            Candidate(
                mark_id=mark.mark_id,
                rank=idx,
                confidence=vc.confidence,
                stage_source=StageSource.OLLAMA_SEARXNG,
                raw_credit=credit,
                artist=classified.artist or vc.artist,
                title=classified.title or vc.title,
                mix_name=classified.mix_name or vc.mix_name,
                track_kind=classified.track_kind,
                mashup_parts=classified.mashup_parts,
                external_url=vc.source_url,
                evidence_text=vc.evidence_quote,
            )
        )

    if verified_candidates:
        return MarkStatus.NEEDS_REVIEW, verified_candidates
    return MarkStatus.UNIDENTIFIED, []
