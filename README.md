# Mix-ID

Cross-platform native DJ set & live mix companion for **Windows**, **Linux**, and **Android**, synced through a free **Google Sheets** backend (with Google Drive snippet cache).

Log timestamps and star ratings (`0` / `*` / `**` / `***`) while listening on any native device, automatically identify tracks through a 5-stage waterfall (local `ffprobe` metadata -> YouTube Data API v3 / `yt-dlp` comments -> specialist set databases -> `ffmpeg ±10s` audio slicing & Shazam/AcoustID fingerprinting -> **Windows-only `AI_QUEUED` Ollama + SearXNG last resort**), verify matches with a side-by-side A/B preview player over local Wi-Fi or mobile data, handle unreleased `ID`s and mashups safely, triage set video files (`KEEP`, `AMAZING -> Favs/`, `DELETE`), and auto-download `**`/`***` favorites via Soulseek CLI (`sldl`) targeting `320`/`256` kbps with automatic first-available fallback.

---

## Documentation

- **[Master Architecture & Implementation Plan](./PLAN.md)** — Full system design, portable file discovery, VPN/OAuth config, Google Sheets schema, reordered 5-stage ID waterfall, ID/mashup rules, dual-transport A/B verification UX, `sldl` automation, legacy Google Doc importer, and 6-milestone roadmap.

### Quick Links into `PLAN.md`

1. [Vision & Ground-Truth Workflow Analysis](./PLAN.md#1-vision--ground-truth-workflow-analysis)
2. [Cross-Platform System Architecture & Auth](./PLAN.md#2-cross-platform-system-architecture-windows--linux--android--google-sheets)
   - [Solving File Paths & Discovery Without Full-System Scans](./PLAN.md#23-solving-file-paths--discovery-without-full-system-scans)
   - [Authentication, OAuth & External Service Configuration (System-Wide VPN)](./PLAN.md#24-authentication-oauth--external-service-configuration-system-wide-vpn)
3. [Google Sheets Free Cloud Database Design & Sync Protocol](./PLAN.md#3-google-sheets-free-cloud-database-design--sync-protocol)
4. [The 5-Stage Track Identification Waterfall Pipeline](./PLAN.md#4-the-5-stage-track-identification-waterfall-pipeline)
5. [Handling Unreleased `ID`s, Mashups, VIPs, and Edits Safely](./PLAN.md#5-handling-unreleased-ids-mashups-vips-and-edits-safely)
6. [Sample Playback & Verification UX ("A/B Match Verifier")](./PLAN.md#6-sample-playback--verification-ux-ab-match-verifier)
7. [Set Triage, Safe Disk Cleanup & Soulseek CLI (`sldl`) Automation](./PLAN.md#7-set-triage-safe-disk-cleanup--soulseek-cli-sldl-automation)
8. [Legacy Data Migration: Importing the Existing `Mixes` Google Doc](./PLAN.md#8-legacy-data-migration-importing-the-existing-1950-line-mixes-google-doc)
9. [Proposed Project Scaffold & Phased Implementation Roadmap](./PLAN.md#9-proposed-project-scaffold--phased-implementation-roadmap)
10. [Locked-In Configuration & Architectural Decisions](./PLAN.md#10-locked-in-configuration--architectural-decisions)

---

## Tech Stack Summary

| Layer | Choice | Why |
| --- | --- | --- |
| **Native Client UI (Android, Windows, Linux)** | **Flutter** (Dart) | Single codebase compiling to true native binaries (Android `.apk`, Linux GTK, Windows `.exe`), offline SQLite (`drift`), native `just_audio` A/B playback, Android `MediaStore` + Share Sheet. |
| **Desktop Companion Engine (Windows, Linux)** | **Python 3.12 + FastAPI + `asyncio`** | Native ecosystem for `ffprobe`/`ffmpeg`, `yt-dlp`, scrapers, `shazamio`/`fpcalc`, `sldl`, LAN mDNS snippet streaming, and Drive snippet sync. |
| **Cloud Sync Database** | **Google Sheets API v4** + **Drive `drive.file`** | Free, user-owned 5-tab workbook + tiny (~160 KB) Opus snippet cache for cellular A/B playback. |
| **Audio Fingerprinting (Stage 3)** | `ffmpeg` + `shazamio` / `songrec` + `fpcalc` (AcoustID) + optional `Demucs` | Runs fast on both Linux & Windows with multi-window probing (`±10s`, `+15..+35s`, `-25..-5s`). |
| **Agentic Tracklist Search (Stage 4 Last Resort)** | **Windows-only `Ollama` + `SearXNG` (`AI_QUEUED`)** | Queued asynchronously whenever Stages 0–3 fail; Windows worker resolves deep web leads with strict quote-grounded verification. |
| **Preview Playback** | Deezer Public API + Apple iTunes Search API + YouTube/SoundCloud embeds | Free, keyless 30s studio previews paired against local Wi-Fi or Google Drive `±10s` mix slices. |
| **Auto-Downloader** | `sldl` (`slsk-batchdl`) + `.m3u8` / `.csv` builder | Adjustable target preferring `320`/`256` kbps first and accepting the first available higher (`FLAC`) or lower fallback, with anti-full-set filtering. |

---

## Planned Directory Layout

```text
mix-id/
├── PLAN.md                      # Detailed architecture & milestone specification
├── README.md                    # Project overview & quick navigation
├── apps/
│   └── flutter_client/          # True-native Flutter app (Android APK, Windows, Linux)
├── services/
│   └── engine/                  # Python 3.12 FastAPI + Track ID waterfall + FFmpeg + sldl + Windows AI worker
├── packages/
│   └── schema/                  # Shared JSON Schema / Dart + Pydantic models
├── scripts/
│   └── import_legacy_gdoc.py    # One-time importer for existing Mixes Google Doc
└── data/                        # Gitignored: local SQLite cache, audio snippets, sldl logs, secrets.toml
```
