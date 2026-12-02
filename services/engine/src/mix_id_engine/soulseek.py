from __future__ import annotations

import csv
import re
import shutil
import subprocess
import threading
import unicodedata
from pathlib import Path

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import DownloadState, QualityProfile, Track

BANNED_SET_KEYWORDS = (
    "live set",
    "boiler room",
    "tomorrowland",
    "full set",
    "continuous mix",
    " teaser",
    " preview",
)
_YEAR_RE = re.compile(r"\b(19\d\d|20\d\d)\b")
AUDIO_EXTS = {".mp3", ".flac", ".wav", ".m4a", ".opus", ".ogg", ".aac"}

_FOLD_MAP = str.maketrans(
    {
        "ø": "o",
        "Ø": "O",
        "ł": "l",
        "Ł": "L",
        "ß": "ss",
        "æ": "ae",
        "Æ": "AE",
        "œ": "oe",
        "Œ": "OE",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
    }
)


def _fold_ascii(text: str) -> str:
    folded = text.translate(_FOLD_MAP)
    norm = unicodedata.normalize("NFKD", folded)
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _norm_match_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _fold_ascii(text).lower()).strip()


def clean_soulseek_artist(artist: str) -> str:
    """Clean artist credit for Soulseek CSV queries without altering stored DB metadata."""
    orig = artist.strip()
    if not orig:
        return ""
    s = _fold_ascii(orig)
    s = re.sub(r"\s*\|.*$", "", s)
    s = re.sub(
        r"\s*\((?:full\s+(?:performance|set|show)|live[^)]*)\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*-\s*(?:red bull symphonic|boiler room|tomorrowland|live\s+(?:at|@|in)\b).*$",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\s+(?:ft\.?|feat\.?|featuring)\b.*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\.{2,}", " ", s)
    s = re.sub(r"\s+,", ",", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;-")
    return s or _fold_ascii(orig).strip()


def clean_soulseek_title(title: str) -> str:
    """Clean track title (brackets, truncated labels, mashup overlays, feat.) for Soulseek CSV."""
    orig = title.strip()
    if not orig:
        return ""
    s = _fold_ascii(orig)
    # Strip complete or truncated/unclosed bracketed tags like [ATLANTIC (WARNER MUSIC
    s = re.sub(r"\s*\[[^\]]*\]?", " ", s)
    # Strip mashup/overlay markers (w/ ... or uppercase W Artist...)
    s = re.sub(r"\s+(?:w/|W(?=\s+[A-Z0-9]))\s*.*$", "", s)
    # Strip feat/ft clauses inside parens or trailing
    s = re.sub(r"\s*\((?:ft\.?|feat\.?|featuring)\b[^)]*\)", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+(?:ft\.?|feat\.?|featuring)\b.*$", "", s, flags=re.IGNORECASE)
    # Strip generic noise tags
    s = re.sub(
        r"\s*\((?:official\s+(?:audio|video|lyric\s+video|visualizer)|original\s+mix|radio\s+edit|full\s+show)\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    # Unclosed '(' like "(Tiesto Rework" -> remove bare '(' so words remain searchable
    if s.count("(") > s.count(")"):
        s = s.replace("(", " ")
    s = re.sub(r"\.{2,}", " ", s)
    s = re.sub(r"\s+,", ",", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;-")
    return s or _fold_ascii(orig).strip()


def clean_soulseek_artist_variants(artist: str, title: str = "") -> str:
    """Return semicolon-separated artist candidates for sockseek --fallback-level 2."""
    variants: list[str] = []
    primary = clean_soulseek_artist(artist)
    if primary:
        variants.append(primary)
        for part in re.split(r"\s*,\s*|\s+&\s+", primary):
            p = part.strip()
            if p and p.lower() not in {v.lower() for v in variants}:
                variants.append(p)

    # Soundtrack/series prefix before '|': "Death Stranding | Low Roar..." -> add "Low Roar"
    if "|" in artist:
        tail = clean_soulseek_artist(artist.split("|", 1)[1].split(" and ", 1)[0])
        if tail and tail.lower() not in {v.lower() for v in variants} and "full show" not in tail.lower():
            variants.insert(0, tail)

    # Remixer credit in title: "I Love You, Tokyo (Tiesto Rework)" -> add "Tiesto"
    if title:
        m = re.search(
            r"\(([^()]+?)\s+(?:\d{4}\s+)?(?:remix|rework|bootleg|edit|vip)\b",
            _fold_ascii(title),
            flags=re.IGNORECASE,
        )
        if m:
            remixer = re.sub(r"^['\"]|['\"]$", "", m.group(1).strip())
            remixer = re.sub(r"\s+in\s+search\s+of\s+sunrise.*$", "", remixer, flags=re.IGNORECASE).strip()
            if remixer and len(remixer) >= 3 and remixer.lower() not in {v.lower() for v in variants}:
                variants.append(remixer)

    return "; ".join(variants)


def _parse_sockseek_indexes(
    dl_dir: Path,
) -> tuple[dict[tuple[str, str], Path], dict[str, list[tuple[str, Path]]], list[str]]:
    """Read sockseek _index.csv files under dl_dir into lookup maps + failed item summaries."""
    by_artist_title: dict[tuple[str, str], Path] = {}
    by_title: dict[str, list[tuple[str, Path]]] = {}
    failed: list[str] = []

    for idx_path in sorted(dl_dir.rglob("_index.csv")):
        try:
            with idx_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
                for row in csv.DictReader(f):
                    rel_fp = (row.get("filepath") or "").strip()
                    artist = (row.get("artist") or "").strip()
                    title = (row.get("title") or "").strip()
                    state = (row.get("state") or "").strip()
                    reason = (row.get("failurereason") or "").strip()
                    if rel_fp and state in {"1", "3", ""}:
                        resolved = (idx_path.parent / rel_fp).resolve()
                        if resolved.is_file() and not resolved.name.endswith(".incomplete"):
                            na = _norm_match_text(artist)
                            nt = _norm_match_text(title)
                            by_artist_title.setdefault((na, nt), resolved)
                            by_title.setdefault(nt, []).append((na, resolved))
                    elif state == "2" and (artist or title):
                        failed.append(f"{artist} - {title} (sockseek reason={reason})")
        except OSError:
            continue
    return by_artist_title, by_title, failed


def resolve_soulseek_binary(cfg: AppConfig) -> str | None:
    """Resolve sldl / sockseek binary from config, PATH, or local data/bin directory."""
    configured = (cfg.soulseek.sldl_binary or "").strip()
    local_bins = [
        cfg.resolved_data_dir / "bin" / "sockseek",
        cfg.resolved_data_dir / "bin" / "sldl",
    ]
    if configured:
        p = Path(configured).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(configured)
        if found:
            return found

    for candidate in local_bins:
        if candidate.is_file():
            return str(candidate)

    for fallback_name in ("sockseek", "sldl"):
        found = shutil.which(fallback_name)
        if found:
            return found
    return None


def build_sldl_args(
    cfg: AppConfig, csv_path: Path, download_dir: Path, *, binary_path: str | None = None
) -> list[str]:
    """Build Sockseek 3.1+ / sldl CLI arguments matching the configured quality profile."""
    sc = cfg.soulseek
    bin_resolved = binary_path or resolve_soulseek_binary(cfg) or sc.sldl_binary
    is_sockseek = Path(bin_resolved).name.lower().startswith("sockseek")

    args = [bin_resolved, str(csv_path)]
    if is_sockseek:
        args.extend(
            [
                "-o",
                str(download_dir),
                "--no-progress",
                "--no-config",
                "--remove-ft",
                "--remove-brackets",
                "--strict-title",
                "--pref-strict-artist",
                "--fallback-level",
                "2",
                "--length-tol",
                str(sc.length_tolerance_sec),
            ]
        )
    else:
        args.extend(
            [
                "--path",
                str(download_dir),
                "--print",
                "results",
                "--length-tol",
                str(sc.length_tolerance_sec),
                "--desperate",
            ]
        )

    if sc.listen_port > 0:
        args.extend(["--listen-port", str(sc.listen_port)])
    elif is_sockseek:
        args.append("--no-listen")
    if sc.username:
        args.extend(["--user", sc.username])
    if sc.password:
        args.extend(["--pass", sc.password])

    if sc.quality_profile == QualityProfile.PREFER_320_256:
        # Prefer 320/256 kbps mp3/m4a/opus, accept FLAC/192k minimum (reject low-bitrate rips)
        args.extend(
            [
                "--pref-format",
                "mp3,m4a,opus,flac",
                "--pref-min-bitrate",
                "256",
                "--pref-max-bitrate",
                "320",
                "--min-bitrate",
                "192",
            ]
        )
    elif sc.quality_profile == QualityProfile.FLAC_PREFERRED:
        args.extend(["--pref-format", "flac,wav,mp3", "--min-bitrate", "192"])
    elif sc.quality_profile == QualityProfile.STRICT_320:
        args.extend(["--format", "mp3", "--min-bitrate", "320"])

    return args


def export_soulseek_csv(db: MixDatabase, out_csv: Path, *, min_rating: int = 0) -> list[Track]:
    """Export queued tracks in descending rating order into sldl CSV format."""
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
            writer.writerow(
                [
                    clean_soulseek_artist_variants(t.canonical_artist, title_full),
                    clean_soulseek_title(title_full),
                    "",
                    t.duration_sec or "",
                ]
            )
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


def _redact_cmd(cmd: list[str]) -> str:
    redacted: list[str] = []
    mask_next = False
    for arg in cmd:
        if mask_next:
            redacted.append("***")
            mask_next = False
        else:
            redacted.append(arg)
            if arg in {"--pass", "--password", "-p"}:
                mask_next = True
    return " ".join(redacted)


def _match_downloaded_tracks_detailed(
    cfg: AppConfig, db: MixDatabase, dl_dir: Path, tracks: list[Track]
) -> dict[str, object]:
    """Match downloaded audio files (via _index.csv + filename scan) back to tracks."""
    by_at, by_title, index_failed = _parse_sockseek_indexes(dl_dir)
    audio_files = [
        p
        for p in dl_dir.rglob("*")
        if p.is_file()
        and p.suffix.lower() in AUDIO_EXTS
        and not p.name.endswith(".incomplete")
    ]
    matched_items: list[str] = []
    unmatched_items: list[str] = []

    for t in tracks:
        title_full = (
            f"{t.canonical_title} ({t.mix_or_version})"
            if t.mix_or_version
            else t.canonical_title
        )
        na = _norm_match_text(t.canonical_artist)
        na_clean = _norm_match_text(clean_soulseek_artist(t.canonical_artist))
        nt_full = _norm_match_text(title_full)
        nt_clean = _norm_match_text(clean_soulseek_title(title_full))
        nt_base = _norm_match_text(t.canonical_title)

        expected_years = _YEAR_RE.findall(title_full)

        def _is_valid_match(cand_path: Path) -> bool:
            stem_low = cand_path.stem.lower()
            if any(bad in stem_low for bad in BANNED_SET_KEYWORDS):
                return False
            if re.search(r"\bclip\b", stem_low) and "clip" not in title_full.lower():
                return False
            if expected_years and not all(yr in cand_path.stem for yr in expected_years):
                return False
            return True

        cand_direct = (
            by_at.get((na, nt_full))
            or by_at.get((na_clean, nt_clean))
            or by_at.get((na, nt_base))
            or by_at.get((na_clean, nt_base))
        )
        match = cand_direct if (cand_direct and _is_valid_match(cand_direct)) else None
        if not match:
            for nt_try in (nt_full, nt_clean, nt_base):
                candidates = [c for c in by_title.get(nt_try, []) if _is_valid_match(c[1])]
                if len(candidates) == 1:
                    match = candidates[0][1]
                    break
                for cand_artist, cand_path in candidates:
                    if cand_artist and (
                        cand_artist in na
                        or na in cand_artist
                        or (na_clean and (cand_artist in na_clean or na_clean in cand_artist))
                    ):
                        match = cand_path
                        break
                if match:
                    break
        if not match:
            title_tokens = [tok for tok in nt_base.split() if len(tok) > 2]
            all_tokens = [tok for tok in f"{na} {nt_base}".split() if len(tok) > 2]
            match = next(
                (
                    p
                    for p in audio_files
                    if (
                        (len(all_tokens) >= 2 and all(tok in _norm_match_text(p.stem) for tok in all_tokens[:3]))
                        or (len(title_tokens) >= 2 and all(tok in _norm_match_text(p.stem) for tok in title_tokens))
                    )
                    and _is_valid_match(p)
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
            rel_path = str(match.relative_to(dl_dir.resolve())) if match.is_relative_to(dl_dir.resolve()) else match.name
            db.update_track_download_state(
                t.track_id,
                DownloadState.DOWNLOADED,
                rel_path,
            )
            matched_items.append(f"✓ {t.canonical_artist} - {title_full} -> {rel_path}")
        else:
            unmatched_items.append(f"✗ {t.canonical_artist} - {title_full}")

    all_downloaded = db.list_tracks(download_state=DownloadState.DOWNLOADED)
    export_m3u8_playlist(all_downloaded, dl_dir / "Mix-ID-Favorites.m3u8", base_dir=dl_dir)
    return {
        "matched": len(matched_items),
        "unmatched": len(unmatched_items),
        "matched_items": matched_items,
        "unmatched_items": unmatched_items,
        "index_failed": index_failed,
    }


def _match_downloaded_tracks(
    cfg: AppConfig, db: MixDatabase, dl_dir: Path, tracks: list[Track]
) -> int:
    """Match downloaded audio files in dl_dir back to queued tracks and update DB + m3u8."""
    res = _match_downloaded_tracks_detailed(cfg, db, dl_dir, tracks)
    return int(res["matched"])


def sync_downloaded_tracks(cfg: AppConfig, db: MixDatabase) -> dict[str, object]:
    """Scan download_dir & sockseek _index.csv right now to link downloaded files to DB tracks."""
    dl_dir = Path(cfg.download_dir).expanduser()
    dl_dir.mkdir(parents=True, exist_ok=True)
    queued = db.list_tracks(download_state=DownloadState.QUEUED)
    unlinked_downloaded = [
        t
        for t in db.list_tracks(download_state=DownloadState.DOWNLOADED)
        if not t.downloaded_rel_path or not (dl_dir / t.downloaded_rel_path).exists()
    ]
    targets = queued + unlinked_downloaded
    res = _match_downloaded_tracks_detailed(cfg, db, dl_dir, targets)
    lines = [
        f"Scanned {dl_dir} (_index.csv + audio files) against {len(targets)} track(s):",
        f"Matched: {res['matched']} | Not downloaded yet: {res['unmatched']}",
    ]
    for item in res["matched_items"]:  # type: ignore[attr-defined]
        lines.append(item)
    for item in res["unmatched_items"]:  # type: ignore[attr-defined]
        lines.append(item)
    if res["index_failed"]:
        lines.append("--- Sockseek index failures ---")
        lines.extend(res["index_failed"])  # type: ignore[arg-type]
    return {
        "checked": len(targets),
        "matched": res["matched"],
        "unmatched": res["unmatched"],
        "logs": "\n".join(lines),
    }


_SLDL_LOCK = threading.RLock()
_SLDL_STATE: dict[str, object] = {
    "running": False,
    "queued": 0,
    "downloaded": 0,
    "error": "",
    "returncode": None,
    "logs": [],
}


def get_sldl_status() -> dict[str, object]:
    with _SLDL_LOCK:
        lines = list(_SLDL_STATE["logs"])  # type: ignore[arg-type]
        return {
            "running": _SLDL_STATE["running"],
            "queued": _SLDL_STATE["queued"],
            "downloaded": _SLDL_STATE["downloaded"],
            "error": _SLDL_STATE["error"],
            "returncode": _SLDL_STATE["returncode"],
            "logs": "\n".join(lines),
        }


def _append_sldl_log(line: str) -> None:
    with _SLDL_LOCK:
        logs: list[str] = _SLDL_STATE["logs"]  # type: ignore[assignment]
        logs.append(line.rstrip("\r\n"))
        if len(logs) > 400:
            del logs[: len(logs) - 400]


def start_sldl_background(cfg: AppConfig, db: MixDatabase) -> dict[str, object]:
    """Start sldl in a background thread so UI can poll live stdout/stderr logs."""
    with _SLDL_LOCK:
        if _SLDL_STATE["running"]:
            return get_sldl_status()

    dl_dir = Path(cfg.download_dir).expanduser()
    dl_dir.mkdir(parents=True, exist_ok=True)
    # Link any already-downloaded files in dl_dir/_index.csv before invoking sockseek
    pre_sync = sync_downloaded_tracks(cfg, db)
    csv_path = cfg.resolved_data_dir / "sldl_queue.csv"
    tracks = export_soulseek_csv(db, csv_path)
    if not tracks:
        pre_matched = int(pre_sync.get("matched") or 0)  # type: ignore[arg-type]
        with _SLDL_LOCK:
            _SLDL_STATE.update(
                {
                    "running": False,
                    "queued": 0,
                    "downloaded": pre_matched,
                    "error": "",
                    "returncode": 0,
                    "logs": [
                        f"All queued tracks were already downloaded! Matched {pre_matched} track(s) in {dl_dir}."
                        if pre_matched > 0
                        else "No QUEUED tracks found to download."
                    ],
                }
            )
        return get_sldl_status()

    bin_resolved = resolve_soulseek_binary(cfg)
    if not bin_resolved:
        msg = (
            f"Soulseek CLI '{cfg.soulseek.sldl_binary}' was not found. "
            f"Place sockseek/sldl in PATH or data/bin/, or use Export CSV ({csv_path})."
        )
        with _SLDL_LOCK:
            _SLDL_STATE.update(
                {
                    "running": False,
                    "queued": len(tracks),
                    "downloaded": 0,
                    "error": msg,
                    "returncode": None,
                    "logs": [msg],
                }
            )
        return get_sldl_status()

    cmd = build_sldl_args(cfg, csv_path, dl_dir, binary_path=bin_resolved)
    cmd_line = _redact_cmd(cmd)
    with _SLDL_LOCK:
        _SLDL_STATE.update(
            {
                "running": True,
                "queued": len(tracks),
                "downloaded": 0,
                "error": "",
                "returncode": None,
                "logs": [f"$ {cmd_line}", f"Queued {len(tracks)} track(s) -> {dl_dir}"],
            }
        )

    def _worker() -> None:
        thread_db = MixDatabase(cfg.db_path)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    if raw_line.strip():
                        _append_sldl_log(raw_line)
            rc = proc.wait()
            summary = _match_downloaded_tracks_detailed(cfg, thread_db, dl_dir, tracks)
            downloaded_count = int(summary["matched"])
            err_msg = "" if (rc == 0 or downloaded_count > 0) else f"sldl exited with code {rc}"
            _append_sldl_log(
                f"exit code: {rc} | Matched {downloaded_count}/{len(tracks)} queued track(s) in {dl_dir}"
            )
            for item in summary["matched_items"]:  # type: ignore[attr-defined]
                _append_sldl_log(item)
            for item in summary["unmatched_items"]:  # type: ignore[attr-defined]
                _append_sldl_log(item)
            with _SLDL_LOCK:
                _SLDL_STATE.update(
                    {
                        "running": False,
                        "downloaded": downloaded_count,
                        "error": err_msg,
                        "returncode": rc,
                    }
                )
        except Exception as exc:
            _append_sldl_log(f"Error: {exc}")
            with _SLDL_LOCK:
                _SLDL_STATE.update({"running": False, "error": str(exc), "returncode": -1})
        finally:
            thread_db.close()

    threading.Thread(target=_worker, daemon=True).start()
    return get_sldl_status()


def run_sldl_batch(cfg: AppConfig, db: MixDatabase) -> dict[str, object]:
    """Export QUEUED tracks, execute sldl if available, and record results."""
    dl_dir = Path(cfg.download_dir).expanduser()
    dl_dir.mkdir(parents=True, exist_ok=True)
    csv_path = cfg.resolved_data_dir / "sldl_queue.csv"
    tracks = export_soulseek_csv(db, csv_path)
    if not tracks:
        return {
            "queued": 0,
            "downloaded": 0,
            "error": "",
            "logs": "No QUEUED tracks found to download.",
        }

    bin_resolved = resolve_soulseek_binary(cfg)
    if not bin_resolved:
        msg = (
            f"Soulseek CLI '{cfg.soulseek.sldl_binary}' was not found. "
            f"Place sockseek/sldl in PATH or data/bin/, or use Export CSV ({csv_path})."
        )
        return {
            "queued": len(tracks),
            "downloaded": 0,
            "error": msg,
            "logs": msg,
        }

    cmd = build_sldl_args(cfg, csv_path, dl_dir, binary_path=bin_resolved)
    cmd_line = _redact_cmd(cmd)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        msg = (
            f"Soulseek CLI '{bin_resolved}' could not be executed. "
            f"Use Export CSV ({csv_path})."
        )
        return {
            "queued": len(tracks),
            "downloaded": 0,
            "error": msg,
            "logs": f"$ {cmd_line}\n{msg}",
        }
    downloaded_count = 0
    err_msg = ""
    log_parts = [f"$ {cmd_line}", f"exit code: {proc.returncode}"]
    if proc.stdout and proc.stdout.strip():
        log_parts.append(proc.stdout.strip())
    if proc.stderr and proc.stderr.strip():
        log_parts.append(f"[stderr]\n{proc.stderr.strip()}")
    if proc.returncode == 0:
        downloaded_count = _match_downloaded_tracks(cfg, db, dl_dir, tracks)
    else:
        err_msg = (proc.stderr or proc.stdout or f"sldl exited with code {proc.returncode}").strip()

    log_parts.append(f"Matched {downloaded_count}/{len(tracks)} queued track(s) in {dl_dir}")
    return {
        "queued": len(tracks),
        "downloaded": downloaded_count,
        "error": err_msg,
        "returncode": proc.returncode,
        "logs": "\n".join(log_parts),
    }
