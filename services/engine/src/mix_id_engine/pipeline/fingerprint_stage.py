from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import acoustid

from mix_id_engine.config import AppConfig
from mix_id_engine.models import StageSource


@dataclass
class FingerprintMatch:
    artist: str
    title: str
    confidence: float
    stage_source: StageSource
    external_url: str = ""
    evidence_text: str = ""


async def _recognize_with_shazam(wav_path: Path) -> FingerprintMatch | None:
    """Try optional shazamio library first, then songrec CLI if installed."""
    try:
        from shazamio import Shazam  # type: ignore[import-not-found]

        shazam = Shazam()
        out = await asyncio.wait_for(shazam.recognize(str(wav_path)), timeout=12.0)
        track = out.get("track") if isinstance(out, dict) else None
        if track and track.get("title"):
            return FingerprintMatch(
                artist=str(track.get("subtitle", "")),
                title=str(track.get("title", "")),
                confidence=0.92,
                stage_source=StageSource.SHAZAM,
                external_url=str(track.get("url", "")),
                evidence_text=f"shazamio matched {wav_path.name}",
            )
    except ImportError:
        pass
    except Exception:
        pass

    songrec_bin = shutil.which("songrec")
    if songrec_bin:
        res = subprocess.run(
            [songrec_bin, "audio-file-to-recognized-song", str(wav_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                data = json.loads(res.stdout)
                track = data.get("track", {})
                if track.get("title"):
                    return FingerprintMatch(
                        artist=str(track.get("subtitle", "")),
                        title=str(track.get("title", "")),
                        confidence=0.90,
                        stage_source=StageSource.SHAZAM,
                        external_url=str(track.get("url", "")),
                        evidence_text=f"songrec matched {wav_path.name}",
                    )
            except json.JSONDecodeError:
                pass
    return None


def _recognize_with_acoustid(cfg: AppConfig, wav_path: Path) -> FingerprintMatch | None:
    """Run fpcalc + AcoustID lookup when an API key and fpcalc binary are available."""
    if not cfg.apis.acoustid_api_key or not shutil.which("fpcalc"):
        return None
    try:
        for score, recording_id, title, artist in acoustid.match(
            cfg.apis.acoustid_api_key, str(wav_path)
        ):
            if title:
                return FingerprintMatch(
                    artist=artist or "",
                    title=title,
                    confidence=round(min(0.95, float(score)), 2),
                    stage_source=StageSource.ACOUSTID,
                    external_url=f"https://musicbrainz.org/recording/{recording_id}",
                    evidence_text=f"AcoustID score={score:.2f}",
                )
    except Exception:
        return None
    return None


async def fingerprint_audio_slice(cfg: AppConfig, wav_path: Path) -> list[FingerprintMatch]:
    """Run Shazam -> AcoustID waterfall on an extracted audio slice."""
    matches: list[FingerprintMatch] = []
    shazam_hit = await _recognize_with_shazam(wav_path)
    if shazam_hit:
        matches.append(shazam_hit)
    acoustid_hit = await asyncio.to_thread(_recognize_with_acoustid, cfg, wav_path)
    if acoustid_hit:
        matches.append(acoustid_hit)
    return matches
