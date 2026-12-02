from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SliceWindow:
    label: str
    start_sec: int
    end_sec: int


def compute_probe_windows(
    center_sec: int, duration_sec: int = 0, pad_sec: int = 10
) -> list[SliceWindow]:
    """Generate primary [T-10, T+10] plus smart fallback windows [T+15, T+35] and [T-25, T-5]."""
    raw = [
        ("primary", center_sec - pad_sec, center_sec + pad_sec),
        ("forward_drop", center_sec + 15, center_sec + 35),
        ("backward_blend", center_sec - 25, center_sec - 5),
    ]
    windows: list[SliceWindow] = []
    for label, s, e in raw:
        s_clamped = max(0, s)
        e_clamped = min(duration_sec, e) if duration_sec > 0 else e
        if e_clamped - s_clamped >= 5:
            windows.append(SliceWindow(label=label, start_sec=s_clamped, end_sec=e_clamped))
    if not windows:
        windows.append(SliceWindow(label="primary", start_sec=0, end_sec=max(10, center_sec + pad_sec)))
    return windows


def slice_snippet(
    media_path: Path,
    start_sec: int,
    end_sec: int,
    *,
    out_opus: Path | None = None,
    out_wav: Path | None = None,
) -> tuple[Path | None, Path | None]:
    """Cut a fast audio slice using ffmpeg into 64kbps Opus (playback) and/or 44.1kHz WAV (fingerprinting)."""
    start_sec = max(0, start_sec)
    duration = max(5, end_sec - start_sec)

    if out_opus is not None:
        out_opus.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                str(start_sec),
                "-t",
                str(duration),
                "-i",
                str(media_path),
                "-vn",
                "-ac",
                "2",
                "-ar",
                "48000",
                "-c:a",
                "libopus",
                "-b:a",
                "64k",
                str(out_opus),
            ],
            capture_output=True,
            check=True,
            timeout=30,
        )

    if out_wav is not None:
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                str(start_sec),
                "-t",
                str(duration),
                "-i",
                str(media_path),
                "-vn",
                "-ac",
                "2",
                "-ar",
                "44100",
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ],
            capture_output=True,
            check=True,
            timeout=30,
        )

    return out_opus, out_wav


def export_set_rip(
    media_path: Path,
    start_sec: int,
    end_sec: int,
    out_path: Path,
    *,
    title: str = "",
    artist: str = "",
    fade_ms: int = 500,
) -> Path:
    """Export a clean personal cut with fade-in/out for UNRELEASED_ID tracks."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(5, end_sec - max(0, start_sec))
    fade_s = fade_ms / 1000.0
    fade_out_start = max(0.0, dur - fade_s)
    af = f"afade=t=in:st=0:d={fade_s},afade=t=out:st={fade_out_start}:d={fade_s}"
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        str(max(0, start_sec)),
        "-t",
        str(dur),
        "-i",
        str(media_path),
        "-vn",
        "-af",
        af,
        "-c:a",
        "libmp3lame",
        "-b:a",
        "320k",
    ]
    if title:
        cmd.extend(["-metadata", f"title={title} [Set Rip]"])
    if artist:
        cmd.extend(["-metadata", f"artist={artist}"])
    cmd.append(str(out_path))
    subprocess.run(cmd, capture_output=True, check=True)
    return out_path
