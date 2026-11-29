from __future__ import annotations

import csv
import subprocess
from pathlib import Path

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import DownloadState, QualityProfile, Track

BANNED_SET_KEYWORDS = ("live set", "boiler room", "tomorrowland", "full set", "continuous mix")


def build_sldl_args(cfg: AppConfig, csv_path: Path, download_dir: Path) -> list[str]:
    """Build sldl (slsk-batchdl) CLI arguments matching the configured quality profile."""
    sc = cfg.soulseek
    args = [
        sc.sldl_binary,
        str(csv_path),
        "--path",
        str(download_dir),
        "--length-tol",
        str(sc.length_tolerance_sec),
        "--desperate",
        "--print",
        "results",
    ]
    if sc.username:
        args.extend(["--user", sc.username])
    if sc.password:
        args.extend(["--pass", sc.password])

    if sc.quality_profile == QualityProfile.PREFER_320_256:
        # Prefer 320/256 kbps mp3/m4a/opus, accept higher (FLAC) or lower (>=96k) as fallback
        args.extend(
            [
                "--pref-format",
                "mp3,m4a,opus,flac",
                "--pref-min-bitrate",
                "256",
                "--pref-max-bitrate",
                "320",
                "--min-bitrate",
                "96",
            ]
        )
    elif sc.quality_profile == QualityProfile.FLAC_PREFERRED:
        args.extend(["--pref-format", "flac,wav,mp3", "--min-bitrate", "192"])
    elif sc.quality_profile == QualityProfile.STRICT_320:
        args.extend(["--format", "mp3", "--min-bitrate", "320"])

    return args


def export_soulseek_csv(db: MixDatabase, out_csv: Path, *, min_rating: int = 2) -> list[Track]:
    """Export queued Tracks (ordered *** first, then **) into sldl CSV format."""
    tracks = [
        t
        for t in db.list_tracks(download_state=DownloadState.QUEUED)
        if t.max_rating >= min_rating and t.soulseek_query
    ]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Artist", "Title", "Album", "Length"])
        for t in tracks:
            title_full = (
                f"{t.canonical_title} ({t.mix_or_version})"
                if t.mix_or_version
                else t.canonical_title
            )
            writer.writerow([t.canonical_artist, title_full, "", t.duration_sec or ""])
    return tracks


def export_m3u8_playlist(tracks: list[Track], out_m3u8: Path, base_dir: Path | None = None) -> Path:
    """Write a standard UTF-8 M3U8 playlist for downloaded or queued tracks."""
    out_m3u8.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for t in tracks:
        if not t.downloaded_rel_path:
            continue
        dur = t.duration_sec or -1
        lines.append(f"#EXTINF:{dur},{t.canonical_artist} - {t.canonical_title}")
        file_ref = (
            str(base_dir / t.downloaded_rel_path) if base_dir else t.downloaded_rel_path
        )
        lines.append(file_ref)
    out_m3u8.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_m3u8


def run_sldl_batch(cfg: AppConfig, db: MixDatabase) -> dict[str, object]:
    """Export QUEUED tracks, execute sldl if available, and record results."""
    dl_dir = Path(cfg.download_dir).expanduser()
    dl_dir.mkdir(parents=True, exist_ok=True)
    csv_path = cfg.resolved_data_dir / "sldl_queue.csv"
    tracks = export_soulseek_csv(db, csv_path)
    if not tracks:
        return {"queued": 0, "downloaded": 0, "error": ""}

    cmd = build_sldl_args(cfg, csv_path, dl_dir)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return {
            "queued": len(tracks),
            "downloaded": 0,
            "error": (
                f"Soulseek CLI '{cfg.soulseek.sldl_binary}' is not installed in PATH. "
                f"Install slsk-batchdl (sldl) or use Export CSV ({csv_path})."
            ),
        }
    downloaded_count = 0
    err_msg = ""
    if proc.returncode == 0:
        # Match downloaded files in dl_dir back to tracks
        audio_files = [p for p in dl_dir.rglob("*") if p.is_file()]
        for t in tracks:
            needle = f"{t.canonical_artist} {t.canonical_title}".lower()
            tokens = [tok for tok in needle.split() if len(tok) > 2]
            match = next(
                (
                    p
                    for p in audio_files
                    if all(tok in p.stem.lower() for tok in tokens[:3])
                    and not any(bad in p.stem.lower() for bad in BANNED_SET_KEYWORDS)
                ),
                None,
            )
            if match:
                if cfg.soulseek.transcode_flac_to_mp3_320 and match.suffix.lower() in {
                    ".flac",
                    ".wav",
                }:
                    mp3_out = match.with_suffix(".mp3")
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-y",
                            "-i",
                            str(match),
                            "-b:a",
                            "320k",
                            str(mp3_out),
                        ],
                        capture_output=True,
                        check=False,
                    )
                    if mp3_out.exists():
                        match = mp3_out
                db.update_track_download_state(
                    t.track_id,
                    DownloadState.DOWNLOADED,
                    str(match.relative_to(dl_dir)),
                )
                downloaded_count += 1
    else:
        err_msg = (proc.stderr or proc.stdout or f"sldl exited with code {proc.returncode}").strip()

    all_downloaded = db.list_tracks(download_state=DownloadState.DOWNLOADED)
    export_m3u8_playlist(all_downloaded, dl_dir / "Mix-ID-Favorites.m3u8", base_dir=dl_dir)
    return {"queued": len(tracks), "downloaded": downloaded_count, "error": err_msg}
