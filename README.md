# Mix-ID

Cross-platform native DJ set & live mix companion for **Windows**, **Linux**, and **Android**, synced through a free **Google Sheets** backend (with Google Drive snippet cache).

Log timestamps and star ratings (`0` / `*` / `**` / `***`) while listening on any device, automatically identify tracks through a 5-stage waterfall (local `ffprobe` metadata -> YouTube Data API v3 / `yt-dlp` comments -> specialist set databases -> `ffmpeg ±10s` audio slicing & Shazam/AcoustID fingerprinting -> **Windows-only `AI_QUEUED` Ollama + SearXNG last resort**), verify matches with a side-by-side A/B preview player over local Wi-Fi or mobile data, handle unreleased `ID`s and mashups safely, triage set video files (`KEEP`, `AMAZING -> Favs/`, `DELETE`), and auto-download `**`/`***` favorites via Soulseek CLI (`sldl`) targeting `320`/`256` kbps with automatic first-available fallback.

---

## Quick Start (Desktop App Today — Zero Manual `.toml` Editing)

Launch the Companion Engine + standalone Desktop App window (includes **In-App Google OAuth Sign-In**, `client_secret.json` file picker, 1-click Google Sheet creation, Set & Timestamp Logger, A/B Verifier, and Soulseek runner):

```bash
cd services/engine
uv sync --dev
uv run mix-id scan --root /mnt/ssd/Mixes
uv run mix-id app
```

Or run the native **Flutter** client (`apps/flutter_client/`) on Android / Windows / Linux once the Flutter SDK is installed — see [apps/flutter_client/README.md](./apps/flutter_client/README.md).

---

## Documentation

- **[Master Architecture & Implementation Plan](./PLAN.md)** — Full system design, portable file discovery, VPN/OAuth config, Google Sheets schema, 5-stage ID waterfall, ID/mashup rules, dual-transport A/B verification UX, `sldl` automation, legacy Google Doc importer, and 6-milestone roadmap.

---

## Tech Stack Summary

| Layer | Choice | Why |
| --- | --- | --- |
| **Native Client UI (Android, Windows, Linux)** | **Flutter** (`apps/flutter_client/`) + Built-in Desktop App (`mix-id app`) | Offline SQLite (`sqflite`), native `just_audio` A/B playback, native `google_sign_in` on Android, plus instant zero-SDK desktop window via `mix-id app`. |
| **Desktop Companion Engine (Windows, Linux)** | Python 3.13 + FastAPI + `asyncio` (`services/engine/`) | Native ecosystem for `ffprobe`/`ffmpeg`, `yt-dlp`, scrapers, `shazamio`/`fpcalc`, `sldl`, in-app OAuth PKCE, LAN mDNS streaming, and Drive snippet sync. |
| **Cloud Sync Database** | **Google Sheets API v4** + **Drive `drive.file`** | Free, user-owned 5-tab workbook + tiny (~160 KB) Opus snippet cache for cellular A/B playback. |
| **Audio Fingerprinting (Stage 3)** | `ffmpeg` + `shazamio` / `songrec` + `fpcalc` (AcoustID) | Runs fast on both Linux & Windows with multi-window probing (`±10s`, `+15..+35s`, `-25..-5s`). |
| **Agentic Tracklist Search (Stage 4 Last Resort)** | **Windows-only `Ollama` + `SearXNG` (`AI_QUEUED`)** | Queued asynchronously whenever Stages 0–3 fail; Windows worker resolves deep web leads with strict quote-grounded verification. |
| **Preview Playback** | Deezer Public API + Apple iTunes Search API + YouTube/SoundCloud embeds | Free, keyless 30s studio previews paired against local Wi-Fi or Google Drive `±10s` mix slices. |
| **Auto-Downloader** | `sldl` (`slsk-batchdl`) + `.m3u8` / `.csv` builder | Adjustable target preferring `320`/`256` kbps first and accepting the first available higher (`FLAC`) or lower fallback, with anti-full-set filtering. |

---

## Directory Layout

```text
mix-id/
├── PLAN.md                      # Detailed architecture & milestone specification
├── README.md                    # Project overview & quick start
├── config.example.toml          # Reference config (auto-managed by in-app Settings)
├── secrets.example.toml         # Reference secrets (stored in OS Keyring / data/)
├── apps/
│   └── flutter_client/          # Native Flutter app source (Android APK, Linux, Windows)
├── services/
│   └── engine/                  # Python 3.13 FastAPI + Track ID waterfall + FFmpeg + sldl + Web UI
├── packages/
│   └── schema/                  # Canonical JSON Schema for the 5 Google Sheets tabs
├── scripts/
│   └── import_legacy_gdoc.py    # One-time importer for existing Mixes Google Doc
└── data/                        # Gitignored: SQLite DB, audio snippets, OAuth tokens, sldl logs
```
