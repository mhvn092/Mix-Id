# Mix-ID — Master Architecture & Implementation Plan

> **Purpose:** Turn ad-hoc DJ set / live mix listening notes into an automated, native cross-platform workflow across **Windows**, **Linux**, and **Android**, synced via a free **Google Sheets** database (plus Google Drive snippet cache). Log timestamps while listening offline or online, resolve tracks through a 5-stage waterfall (ending with a **Windows-only `Ollama + SearXNG` last-resort queue**), verify matches with **A/B sample playback over Wi-Fi or mobile data**, protect against unreleased `ID`s and mashups, triage multi-GB `.mp4` files (`KEEP` / `Favs/` / `DELETE`), and auto-download `**`/`***` favorites via **Soulseek CLI (`sldl`)** targeting `320`/`256` kbps with automatic first-available fallback.

---

## 1. Vision & Ground-Truth Workflow Analysis

### 1.1 The Problem Being Solved
Listening to long DJ sets, Boiler Room sessions, festival streams, and live concerts across multiple devices currently creates a multi-step bottleneck:
1. Logging raw timestamps and star markers (`*`, `**`, `***`) manually in a 1,950-line Google Doc (`Mixes`).
2. Hunting across YouTube comments, 1001Tracklists, Resident Advisor, MixesDB/Mixes.wiki, and Google/Reddit to figure out what played at each timestamp.
3. Dealing with false positives, unreleased `ID`s, multi-track mashups, and bootlegs/VIPs.
4. Manually cutting snippets and Shazaming tracks when no online tracklist exists.
5. Searching Soulseek track-by-track to build a clean offline library, while manually tracking which multi-GB `.mp4` sets in `/mnt/ssd/Mixes/` should move to `Favs/`, stay, or be deleted.

### 1.2 Insights from Inspecting `/mnt/ssd/Mixes` & the `Mixes` Google Doc
Direct inspection of the existing collection (~110+ set files, typically 300 MB–3 GB `.mp4` files, plus `/mnt/ssd/Mixes/Favs/`) and the 1,950-line `Mixes` Google Doc reveals crucial real-world structure:

* **Local Media Metadata Goldmine (`ffprobe`):** Downloaded `.mp4` files already store high-signal metadata inside container tags:
  * `format.tags.comment` frequently contains the exact origin URL (e.g., `https://www.youtube.com/watch?v=bXGuDe-rMoo`, `https://www.youtube.com/watch?v=4iQmPv_dTI0`).
  * `format.tags.description` / `synopsis` sometimes contains the full `SET LIST` verbatim (for example, *Fred again..: Tiny Desk Concert*).
  * Older filenames embed the YouTube video ID directly in brackets (e.g., `_[eDn4lsHcbAU]_`).
* **Observed Rating Semantics:**
  * `0` (plain timestamp, no asterisk) — Notable / OK moment. Log in timeline and identify for reference, **do not auto-download**.
  * `1` (`*`) — Liked tune. Identify and save in library; optional manual download later.
  * `2` (`**`) — Really good tune. **Auto-queue for Soulseek download** once confirmed and officially released.
  * `3` (`***`) — Essential banger. **High-priority auto-queue for Soulseek download**; watch closely if still an unreleased `ID`.
* **Real-World Edge Annotations Found in the Doc:**
  * **Timestamp ranges:** e.g., `00:00 - 14:45`, `02:00 - 05:23`.
  * **Whole-video markers:** e.g., `"The song"`, `"Both Songs"` on single- or two-track performance clips.
  * **Per-set download suppression:** e.g., `"NO-download"` on concert DVDs/films like *Sigur Rós - Inni* where the video is kept whole without downloading individual tracks.
* **Set Lifecycle & Disk Reclamation:**
  * `LISTENING` / `INCOMPLETE` — Currently working through the set; remember last playback/mark position.
  * `AMAZING` — Top-tier set; automatically move physical file into `/mnt/ssd/Mixes/Favs/`.
  * `KEEP` — Keep physical file in `/mnt/ssd/Mixes/`.
  * `DELETE` — Extract/download all `**` and `***` tracks first, then safely move the multi-GB `.mp4` to OS Trash to reclaim SSD space.

---

## 2. Cross-Platform System Architecture (Windows + Linux + Android + Google Sheets)

### 2.1 High-Level Topology

```mermaid
flowchart TB
    subgraph Clients["Native Cross-Platform Clients (Flutter + Offline SQLite)"]
        AND["Android Native APK (MediaStore + Share Sheet)"]
        LIN["Linux Native Binary (GTK)"]
        WIN["Windows Native App (.exe)"]
    end

    GS[("Google Sheets (5 Tabs) + Google Drive Snippet Cache")]

    subgraph Engine["Desktop Companion Engine (Python 3.12 + FastAPI on Linux & Windows)"]
        SYNC["Sheets Two-Way Sync Worker"]
        SCAN["Watch-Root & fast_hash Linker (ffprobe)"]
        PIPE["Stages 0-3 Waterfall (Meta / API / Scrapers / Shazam)"]
        SLICE["FFmpeg ±10s Slicer + LAN mDNS & Drive Uploader"]
        SLDL["Soulseek Orchestrator (sldl)"]
        TRIAGE["Set Mover (Favs/) & Safe-Delete Guard"]
    end

    subgraph WinAI["Windows-Only Last-Resort Worker (Stage 4)"]
        AIQ["Polls AI_QUEUED Marks"]
        OLLAMA["Local Ollama + SearXNG"]
    end

    subgraph External["External Services (Over System-Wide VPN)"]
        WEB["YouTube Data API v3 / yt-dlp / 1001TL / mixes.wiki / RA / Setlist.fm"]
        FP["Shazam (shazamio) / AcoustID (fpcalc) / Optional Demucs"]
        PREV["Deezer / iTunes / YouTube Preview APIs"]
        SLSK["Soulseek Network"]
    end

    AND <-->|"OAuth PKCE + Sheets/Drive API"| GS
    LIN <-->|"OAuth PKCE + Sheets/Drive API"| GS
    WIN <-->|"OAuth PKCE + Sheets/Drive API"| GS

    SYNC <-->|"Batch Sync"| GS
    AND <-.->|"Home Wi-Fi mDNS Direct Audio"| SLICE
    AND <-.->|"Cellular Fallback (64kbps Opus)"| GS
    LIN <-->|"Local HTTP"| SLICE
    WIN <-->|"Local HTTP"| SLICE

    SCAN --> PIPE
    PIPE --> WEB
    PIPE --> SLICE
    SLICE --> FP
    PIPE --> PREV
    SLDL --> SLSK

    GS -->|"Marks.status == AI_QUEUED"| AIQ
    AIQ --> OLLAMA
    OLLAMA -->|"Quote-Verified Match"| GS
```

### 2.2 Two-Part Decoupled Design

1. **True-Native Cross-Platform Client (`Flutter`)**
   * **Stack:** **Flutter (Dart)** compiling natively to **Android (`.apk`)**, **Windows (`.exe`)**, and **Linux (native GTK binary)** from a single codebase (`apps/flutter_client/`).
   * **Why True Native Flutter Fits:** Launches instantaneously when you just want to open an app, tap a set, and drop a timestamp + star rating (`*`/`**`/`***`). Key native packages:
     * `drift` / `sqflite`: Full offline-first local SQLite database on every device (< 1s writes offline, background sync queue when online).
     * `just_audio`: Gapless A/B sample playback for local files, LAN Wi-Fi streams, and Google Drive Opus previews.
     * `google_sign_in` & `googleapis`: Direct Sheets API v4 + Drive API sync without needing a PC running.
     * `receive_sharing_intent` (Android): Share any YouTube/SoundCloud/Mixcloud link straight into Mix-ID from mobile.
   * *Note:* Rather than wrapping a browser UI in Capacitor/Tauri, pure Flutter avoids web-view overhead on Android and ships a lightweight native window on Linux and Windows.

2. **Desktop Companion Engine (`mix-id-engine` — Python 3.12 + FastAPI)**
   * Runs on **Linux** and **Windows** alongside your local media library (handles `ffprobe`, `ffmpeg`, `yt-dlp`, web scrapers, `shazamio`/`fpcalc`, `sldl`, and local file triage).
   * **Dual Snippet Transport (Wi-Fi + Android Cellular Data):**
     * **Home Wi-Fi Fast Path:** Advertises `_mixid._tcp.local.` via mDNS so the Android app discovers your Linux/Windows engine automatically on Wi-Fi and streams `±10s` slices directly over LAN HTTP (supporting live `-15s / +15s` context scrubbing directly from the `.mp4`).
     * **Android Cellular Fallback:** Whenever the Desktop Engine slices a `±10s` (`20s`) clip for any unconfirmed mark (`NEEDS_REVIEW` / `AI_QUEUED`), it encodes a compact `64 kbps` Opus file (~160 KB) and uploads it to `Mix-ID/snippets/<mark_id>.opus` in Google Drive (`snippet_drive_id`). When away from Wi-Fi, the Android app streams `snippet_drive_id` over mobile data. Confirmed marks are auto-pruned from Drive to keep cloud usage negligible.
   * **Windows-Only AI Worker (`[ai_worker]`):** Disabled on Linux (`enabled = false`), enabled on Windows (`enabled = true`), pulling `AI_QUEUED` marks asynchronously whenever the Windows machine is powered on.

---

### 2.3 Solving File Paths & Discovery Without Full-System Scans

Scanning `C:\`, `/`, or Android internal storage recursively is slow, drains battery, and gets blocked by Android Scoped Storage / OS permissions. Mix-ID solves cross-device file matching without **ever** scanning an entire filesystem:

1. **Layer 1 — Per-Device "Watch Roots" & OS Media Index**
   * **Linux & Windows:** In device settings, you configure 1–3 **Watch Root** folders once (defaulting to `/mnt/ssd/Mixes` on Linux and e.g. `D:\Mixes` on Windows). Walking Watch Roots with `os.scandir` and diffing `(file_size, mtime)` takes **< 1 second**. For files living elsewhere, you can drag-and-drop or pick a single file anytime via the OS file dialog.
   * **Android:** Never walks directory trees. Instead, it queries Android's pre-built **`MediaStore` index** (`MediaStore.Video` & `MediaStore.Audio` via `READ_MEDIA_VIDEO` / `READ_MEDIA_AUDIO`) in **< 50 ms**, plus optional Android SAF (`ACTION_OPEN_DOCUMENT_TREE`) for a specific folder if desired.
   * **Zero-File Logging (Common on Android):** You never need the `.mp4` locally on your phone just to log timestamps! Open any synced set from Google Sheets, paste/share a YouTube URL, or tap `+ Quick Set`, and log timestamps immediately.

2. **Layer 2 — Device-Local Path Table vs. Cloud Portable Identity**
   * Google Sheets **never** assumes an absolute path like `/mnt/ssd/Mixes/...` or `D:\Mixes\...` is valid across devices.
   * Each device maintains a private local SQLite table:
     ```sql
     device_files (
       set_id       TEXT PRIMARY KEY,
       local_uri    TEXT NOT NULL,  -- "/mnt/ssd/Mixes/..." or "D:\\Mixes\\..." or Android "content://media/..."
       file_size    INTEGER NOT NULL,
       mtime_ns     INTEGER NOT NULL,
       fast_hash    TEXT NOT NULL
     )
     ```
   * Meanwhile, `Sets` in Google Sheets stores **portable identity keys** (`fast_hash`, `youtube_id`, `duration_sec`, `title`, and `local_rel_path` as a clean relative hint inside the Mixes root such as `Favs/Heilung ｜ LIFA.mp4`).

3. **Layer 3 — 3-Tier Automatic Set-to-File Linker**
   When any device opens or scans its Watch Roots / `MediaStore`, it automatically binds local files to existing cloud `Sets` in three deterministic tiers:
   * **Tier 1 — `fast_hash` (< 2 ms Partial Content Fingerprint):** Computes `BLAKE3` / `SHA-256` over `(file_size_bytes + first 64 KB + middle 64 KB + last 64 KB)`. Reading only 192 KB takes `< 2 ms` even on a 3 GB `.mp4` and survives file renames, moves into `Favs/`, or copying the same file across Linux, Windows, and Android.
   * **Tier 2 — `youtube_id` + `duration_sec (±3s)`:** Links a `720p.mp4` on Linux with an audio-only `.m4a` or `1080p.mp4` of the same YouTube set on Windows or Android.
   * **Tier 3 — Normalized Stem + `duration_sec (±5s)`:** Strips resolution/format tags (`-(720p50)`, `[1080p]`, `(1)`) and normalizes full-width punctuation (`｜` -> `|`, `：` -> `:`) to match legacy downloads cleanly.

---

### 2.4 Authentication, OAuth & External Service Configuration (System-Wide VPN)

Because you run a **system-wide VPN** at the OS/TUN level, all Flutter and Python traffic inherits the VPN tunnel automatically — no per-adapter HTTP/SOCKS5 proxy plumbing is needed. Instead, configuration focuses cleanly on **credentials, OAuth, and VPN-resilient API access**, split into a shareable `config.toml` and a gitignored local `secrets.toml` + OS Keyring (`keyring` on Linux/Windows, Android Keystore on mobile):

1. **Single Free Google Cloud Project (Powers 3 APIs)**
   * Create one free GCP project and enable:
     1. **Google Sheets API v4** (database sync)
     2. **Google Drive API v3** (`drive.file` scope — private snippet cache)
     3. **YouTube Data API v3** (VPN-proof metadata & comments)
   * **Desktop OAuth 2.0:** Configured as a *Desktop App* client (`127.0.0.1` loopback redirect); refresh token stored in OS Keyring.
   * **Android OAuth 2.0:** Configured as an *Android* client bound to your app package ID + SHA-1 signing fingerprint (`google_sign_in` gives 1-tap login).

2. **YouTube Auth Strategy (Bulletproof Under Shared VPN IPs)**
   * Shared VPN exit nodes frequently trigger `"Sign in to confirm you're not a bot"` on unauthenticated `yt-dlp` scrapes. Mix-ID avoids this cleanly with a two-layer strategy:
     * **Primary (Official, Zero CAPTCHA):** **YouTube Data API v3** using your GCP credentials (`videos.list` for description/duration + `commentThreads.list` for pinned/top comments and replies). Costs only **1 quota unit per 100 comments** out of **10,000 free units/day** and never gets VPN-blocked.
     * **Fallback (`yt-dlp` for Age-Restricted / SoundCloud / Unlisted Sets):** Configured via `cookies_from_browser = "chrome"` (or `"firefox"` / `cookies.txt`) plus local `node` JS runtime for YouTube signature solving — reliable without relying on deprecated `yt-dlp` OAuth plugins.

3. **Soulseek (`sldl`) Credentials**
   * `soulseek_username`, `soulseek_password`, and optional `listen_port` stored strictly in local OS Keyring / `secrets.toml` (never synced to Google Sheets).

4. **Optional Free API Keys & Windows AI Block**
   * `acoustid_api_key`: Free registration at `acoustid.org` for Chromaprint (`fpcalc`) lookups.
   * `setlist_fm_api_key`: Optional free key for live concert setlists (e.g., Heilung, Radiohead, Arcade Fire).
   * `1001tl_cookie` (optional): Fallback session cookie if a VPN exit IP hits 1001Tracklists rate limits.
   * **Windows-Only `[ai_worker]` Config:**
     ```toml
     [ai_worker]
     enabled = true                 # false on Linux, true on Windows
     ollama_url = "http://localhost:11434"
     ollama_model = "qwen2.5:14b"
     searxng_url = "http://localhost:8080"
     ```

---

## 3. Google Sheets Free Cloud Database Design & Sync Protocol

### 3.1 Why Google Sheets Works Here
* **Zero cost & zero server maintenance:** No Firebase/Supabase quotas or self-hosted VPS required.
* **User-owned & inspectable:** Every table is readable, filterable, and manually fixable in Google Sheets at any time.
* **Direct mobile access:** Android talks straight to Google Sheets API v4 via OAuth 2.0 PKCE without needing any PC turned on to log timestamps.

### 3.2 Five-Tab Relational Schema

#### Tab 1: `Sets`
| Column | Type / Enum | Description |
| --- | --- | --- |
| `set_id` | `UUIDv7` | Primary key |
| `title` | `string` | Normalized set title |
| `artist` | `string` | DJ / performer / B2B artists |
| `event_or_series` | `string` | Festival, Boiler Room, Cercle, Tiny Desk, etc. |
| `source_url` | `url` | Origin YouTube / SoundCloud / Mixcloud URL |
| `youtube_id` | `string` | Extracted 11-char YouTube ID (if applicable) |
| `fast_hash` | `string?` | Portable 192 KB + size BLAKE3/SHA-256 fingerprint for instant cross-OS file linking |
| `local_rel_path` | `string` | Relative path hint inside Mixes root (e.g. `Favs/Heilung ｜ LIFA.mp4`) |
| `duration_sec` | `int` | Total duration in seconds |
| `verdict` | `LISTENING` \| `INCOMPLETE` \| `KEEP` \| `AMAZING` \| `DELETE` \| `DELETED` | Lifecycle status |
| `no_download_set` | `bool` | Suppresses track auto-downloading (e.g. concert films) |
| `tracklist_status` | `NONE` \| `PARTIAL` \| `COMPLETE` \| `NOT_FOUND` | Cached tracklist harvest state |
| `tracklist_source_url` | `url` | Best tracklist source URL found |
| `last_position_sec` | `int` | Resume timestamp for `INCOMPLETE` / `LISTENING` sets |
| `notes` | `string` | Free-form notes |
| `created_at` | `ISO-8601` | Creation timestamp |
| `updated_at` | `ISO-8601` | Last modification timestamp |

#### Tab 2: `Marks`
| Column | Type / Enum | Description |
| --- | --- | --- |
| `mark_id` | `UUIDv7` | Primary key |
| `set_id` | `UUIDv7` | FK -> `Sets.set_id` |
| `start_sec` | `int` | Start timestamp in seconds (`0` for whole-video marks) |
| `end_sec` | `int?` | Optional end timestamp for range marks (`00:00 - 14:45`) |
| `raw_label` | `string` | Original timestamp/label (`31:41`, `The song`, `Both Songs`) |
| `rating` | `0` \| `1` \| `2` \| `3` | `0`=OK, `1`=`*`, `2`=`**`, `3`=`***` |
| `status` | `PENDING` \| `AI_QUEUED` \| `NEEDS_REVIEW` \| `CONFIRMED` \| `UNRELEASED_ID` \| `MASHUP_CONFIRMED` \| `UNIDENTIFIED` | Identification state (`AI_QUEUED` waits for Windows AI worker) |
| `confirmed_track_id` | `UUIDv7?` | FK -> `Tracks.track_id` |
| `snippet_drive_id` | `string?` | Google Drive file ID of `±10s` Opus snippet (for cellular A/B playback) |
| `user_note` | `string` | Optional cue note |
| `created_device` | `string` | Device tag (`android`, `linux-desk`, `win-pc`, `gdoc-import`) |
| `created_at` | `ISO-8601` | Creation timestamp |
| `updated_at` | `ISO-8601` | Last modification timestamp |

#### Tab 3: `Candidates`
| Column | Type / Enum | Description |
| --- | --- | --- |
| `candidate_id` | `UUIDv7` | Primary key |
| `mark_id` | `UUIDv7` | FK -> `Marks.mark_id` |
| `rank` | `int` | Display order (`1`, `2`, `3`...) |
| `confidence` | `float` | `0.00` – `1.00` |
| `stage_source` | `MP4_META` \| `YT_API_COMMENTS` \| `YT_CHAPTERS` \| `1001TL` \| `MIXES_WIKI` \| `RA` \| `SETLIST_FM` \| `SHAZAM` \| `ACOUSTID` \| `ACRCLOUD` \| `OLLAMA_SEARXNG` | Which pipeline stage found this candidate |
| `raw_credit` | `string` | Unparsed line from source |
| `artist` | `string` | Parsed artist(s) |
| `title` | `string` | Parsed track title |
| `mix_name` | `string` | Remix / VIP / Edit / Club Mix |
| `track_kind` | `RELEASED` \| `UNRELEASED_ID` \| `MASHUP` \| `BOOTLEG_VIP` | Classification |
| `mashup_parts_json` | `json` | Structured list of mashup components if `MASHUP` |
| `preview_url` | `url` | Deezer / iTunes / YouTube preview URL |
| `preview_provider` | `DEEZER` \| `ITUNES` \| `YOUTUBE` \| `SOUNDCLOUD` \| `NONE` | Preview source |
| `external_url` | `url` | Source tracklist or release URL |
| `evidence_text` | `string` | Exact quote / timestamp / comment snippet proving match |
| `created_at` | `ISO-8601` | Creation timestamp |

#### Tab 4: `Tracks` (Canonical Deduplicated Favorites & Download Queue)
| Column | Type / Enum | Description |
| --- | --- | --- |
| `track_id` | `UUIDv7` | Primary key |
| `canonical_artist` | `string` | Clean primary artist(s) |
| `canonical_title` | `string` | Clean track title |
| `mix_or_version` | `string` | Remix / Edit / VIP if applicable |
| `track_kind` | `RELEASED` \| `UNRELEASED_ID` \| `MASHUP` \| `BOOTLEG_VIP` | Track category |
| `max_rating` | `0` \| `1` \| `2` \| `3` | Highest rating across **all** sets where this track appears |
| `duration_sec` | `int?` | Expected studio duration (used as Soulseek length guard) |
| `isrc` | `string?` | Optional ISRC from Deezer/MusicBrainz |
| `preview_url` | `url?` | Cached preview URL |
| `spotify_url` | `url?` | External link |
| `beatport_url` | `url?` | External link |
| `youtube_url` | `url?` | External link |
| `soulseek_query` | `string` | Normalized `Artist - Title (Mix)` query for `sldl` |
| `download_state` | `NOT_QUEUED` \| `QUEUED` \| `DOWNLOADING` \| `DOWNLOADED` \| `WATCHLIST_ID` \| `SNIPPET_ARCHIVED` \| `MANUAL_NEEDED` \| `SKIPPED` | Download lifecycle |
| `downloaded_rel_path` | `string?` | Relative path in downloaded music library |
| `last_id_check_at` | `ISO-8601?` | Last time Watchlist re-checked an `UNRELEASED_ID` |
| `updated_at` | `ISO-8601` | Last modification timestamp |

#### Tab 5: `SetTracklists` (Cached Full Set Cue Sheets)
| Column | Type / Enum | Description |
| --- | --- | --- |
| `set_id` | `UUIDv7` | FK -> `Sets.set_id` |
| `cue_index` | `int` | Order in set |
| `cue_start_sec` | `int?` | Cue start time in seconds (nullable for un-timestamped lists) |
| `cue_end_sec` | `int?` | Inferred end time (`next_cue.start_sec`) |
| `raw_entry` | `string` | Original tracklist line |
| `parsed_artist` | `string` | Parsed artist |
| `parsed_title` | `string` | Parsed title |
| `track_kind` | `RELEASED` \| `UNRELEASED_ID` \| `MASHUP` \| `BOOTLEG_VIP` | Classification |
| `is_overlay_w` | `bool` | True for `w/` acappella or DJ tool overlays |
| `source_url` | `url` | Origin URL of cue sheet |

### 3.3 Conflict-Free Multi-Device Sync & Quota Efficiency
* **Append-mostly `Marks` & `Candidates`:** Every new timestamp receives a unique `UUIDv7` client-side, so adding marks simultaneously on Android and Linux never collides.
* **Row-level Last-Write-Wins (LWW):** Edits to `Sets.verdict`, `Marks.rating`, or `Tracks.download_state` compare `updated_at` (UTC ISO-8601) plus `device_id` tie-breaker.
* **Batching & Quota Safety:** Clients buffer local edits for 5 seconds and issue single `spreadsheets.values.batchGet` / `batchUpdate` calls, keeping usage far below Google Sheets API's free 300 read/write requests per minute.

---

## 4. The 5-Stage Track Identification Waterfall Pipeline

Because **both Linux and Windows** run `ffprobe`, `ffmpeg`, web scrapers, and Shazam/AcoustID, while **only Windows** hosts `Ollama + SearXNG`, audio fingerprinting runs in **Stage 3** and local AI moves to **Stage 4 (Async Last-Resort Queue)**:

```mermaid
flowchart TD
    M["New Mark at Timestamp T (Linux or Windows)"] --> S0["Stage 0: Local Media Probe (ffprobe + Filename)"]
    S0 -->|"Has Cue Sheet at T?"| RESOLVE["Transition Window Resolver (±45s)"]
    S0 -->|"No Cue Sheet / Still ID"| S1["Stage 1: YouTube Data API v3 + yt-dlp Comments/Chapters"]
    S1 -->|"Found Tracklist Hero / Chapters"| RESOLVE
    S1 -->|"Missing or ID at T"| S2["Stage 2: Set Databases (1001TL / mixes.wiki / RA / Setlist.fm)"]
    S2 -->|"Found Match"| RESOLVE
    S2 -->|"Missing or ID at T"| S3["Stage 3: Audio Slice (ffmpeg ±10s) & Fingerprinting"]
    S3 -->|"Shazam -> AcoustID -> Optional Demucs"| CLASSIFY
    S3 -->|"All Stages 0-3 Failed or ID Only"| AIQ["Queue for Windows: Marks.status = AI_QUEUED"]
    AIQ -->|"Picked Up When Windows PC Runs"| S4["Stage 4 (Last Resort): Windows Ollama + SearXNG Search"]
    S4 -->|"Quote-Verified Match"| RESOLVE
    S4 -->|"Still Unresolved"| UNID["Mark UNIDENTIFIED / Keep Slice"]
    RESOLVE --> CLASSIFY["Classify: RELEASED / UNRELEASED_ID / MASHUP / BOOTLEG_VIP"]
    CLASSIFY --> PREVIEW["Fetch 30s Preview (Deezer / iTunes / YouTube) + Upload 64k Opus to Drive"]
    PREVIEW --> UI["Surface Candidates in A/B Verifier (NEEDS_REVIEW)"]
```

### Stage 0 — Local Media Probe (`ffprobe` + Filename Parser)
* Run `ffprobe -v quiet -print_format json -show_chapters -show_format` on files in Watch Roots.
* Extract origin URL from `format.tags.comment`, YouTube ID fallback from `[<11-char-id>]` filenames, embedded MP4 chapters, and `SET LIST` blocks in `format.tags.description`.
* Cache parsed cues into `SetTracklists` once per set so subsequent marks resolve in milliseconds.

### Stage 1 — Origin Platform Extraction (`YouTube Data API v3` + `yt-dlp`)
* **Primary (VPN-safe):** Call YouTube Data API v3 (`videos.list` + `commentThreads.list`) to pull description tracklists and top/pinned comments + replies without hitting VPN bot CAPTCHAs.
* **Fallback (`yt-dlp`):** Run `yt-dlp --skip-download --write-comments --dump-single-json` with configured browser cookies for SoundCloud, Mixcloud, or age-restricted YouTube sets.
* **"Tracklist Hero" Comment Detector:** Scores comments by timestamp token density (`\b(?:\d{1,2}:)?\d{1,2}:\d{2}\b`), pinned status, creator likes, and replies updating `"ID"` slots.
* **DJ Transition Window Resolver (`±45s`):** Whenever `|T - cue_boundary| <= 45s`, surfaces **both** outgoing and incoming tracks (plus any `w/` acappella/tool lines) ranked by proximity.

### Stage 2 — Specialist Set Databases
Triggered when Stage 1 yields no cue sheet or has `ID - ID` at `T`:
* **1001Tracklists (`1001tracklists.com`)** — Festival & mainstream electronic sets (Tomorrowland, Ultra, Cercle).
* **`mixes.wiki` & MixesDB Archive** — Underground techno, house, UK bass, Boiler Room, and Dekmantel sets (e.g., Ben UFO, Dixon, Four Tet, Maceo Plex).
* **Resident Advisor (`ra.co`) & TrackId.net** — Club mixes, podcasts, and community-tagged sets.
* **Setlist.fm** — Live concerts and bands in `/mnt/ssd/Mixes` (Heilung, Radiohead, Arcade Fire, Sigur Rós, Anathema, Within Temptation, Metro Boomin).

### Stage 3 — Physical Audio Slicing & Multi-Engine Fingerprinting *(Runs on Linux & Windows)*
Triggered immediately on whichever desktop runs the worker whenever Stages 0–2 fail or leave an `ID`:
* **Primary Slice (`±10s`):**
  ```bash
  ffmpeg -y -ss <max(0, T-10)> -to <T+10> -i "<mix_file>" -vn -ac 2 -ar 44100 -c:a libopus -b:a 64k "<snippet>.opus"
  ```
  *(Outputs a ~160 KB Opus file for local Wi-Fi + Google Drive A/B playback, plus a temporary WAV for fingerprinting).*
* **Smart Multi-Window Probing:** If `[T-10s, T+10s]` hits a crowd roar, beatless breakdown, or heavy blend and fails:
  1. Retry `[T+15s, T+35s]` (into the drop/main body).
  2. Retry `[T-25s, T-5s]` (before the transition).
* **Optional Stem-Assisted Retry (`Demucs`):** For stubborn mashups or vocal-over-instrumental blends, optionally isolate `vocals` and `other` stems via `htdemucs` and fingerprint each stem independently.
* **Fingerprint Waterfall:**
  1. **Shazam (`shazamio` / `songrec`)** — Free, keyless, top-tier accuracy on electronic music & remixes.
  2. **Chromaprint (`fpcalc`) + AcoustID / MusicBrainz** — Open-source, strong on live concerts, ambient/neoclassical, and rock/metal.
  3. **Optional Plug-in APIs (`ACRCloud` / `AudD`)** — Optional free-tier keys for deep Beatport/white-label promos.

### Stage 4 (Last Resort — Windows-Only Async Queue `AI_QUEUED`) — Local `Ollama + SearXNG`
Only runs when **all** faster/deterministic Stages 0–3 fail (or leave an unresolved `ID`):
1. Any machine (typically Linux) marks `Marks.status = AI_QUEUED` in Google Sheets rather than stalling or failing.
2. Whenever the **Windows machine** runs `mix-id-engine` (`[ai_worker].enabled = true`), it polls `Marks` where `status == AI_QUEUED` (prioritizing `***` and `**` marks first).
3. Queries local **SearXNG** JSON API (`/search?format=json`) across targeted searches (`"<Artist>" "<Event>" tracklist`, `"<Set Title>" "<MM:SS>"`, `site:reddit.com "<Set Title>" tracklist`, SoundCloud uploads/comments).
4. Extracts clean page text with `trafilatura` and prompts local **Ollama** (e.g., `qwen2.5:14b`) for strict structured JSON output.
5. **Strict Anti-Hallucination Guardrail:** Every candidate **must** pass programmatic substring verification of its `evidence_quote` against the fetched page text plus a valid `source_url`. Ollama is forbidden from guessing tracks from parametric memory.
6. Updates `Marks.status` to `NEEDS_REVIEW` (badged `"AI Investigated — Inspect Match"`) or `UNRELEASED_ID` / `UNIDENTIFIED`.

---

## 5. Handling Unreleased `ID`s, Mashups, VIPs, and Edits Safely

Misidentifying an unreleased `ID` or mashup leads to Soulseek downloading bogus YouTube rips or unrelated tracks. Mix-ID parses raw credits into four explicit classifications:

### 5.1 Pattern Detection Rules
* **`UNRELEASED_ID`:** Matches `ID - ID`, `<Artist> - ID`, `(ID Remix)`, `[Unreleased]`, `(unr)`, `[Working Title]`.
* **`MASHUP`:** Matches ` vs. `, ` x ` (joining distinct titles), `w/ ... (Acappella)`, `(DJ Name Mashup)`, `/w`.
* **`BOOTLEG_VIP`:** Matches `(VIP)`, `(Bootleg)`, `(Freddit)`, `(Live Edit)`, `(Private Edit)`, `(Rework)`.
* **`RELEASED`:** Standard `Artist - Title` or `Artist - Title (Named Remix)`.

### 5.2 Distinct Behavior Per Classification

| Classification | Auto-Queue to Soulseek? | Pipeline & UI Behavior |
| --- | --- | --- |
| **`RELEASED`** | **Yes** (if `**` or `***` and `no_download_set = false`) | Normalizes `soulseek_query` (`Artist - Title (Mix)`), records expected `duration_sec`, queues to `sldl`. |
| **`UNRELEASED_ID`** | **Blocked** (Never auto-searched) | Placed on **ID Watchlist**. Periodic background job re-checks 1001TL/SearXNG and re-Shazams the cached 20s audio snippet to detect official release! Offers 1-click **"Save Clean Set Cut"** (`ffmpeg` slice with adjustable handles + 500ms fade + `[Set Rip]` tags). |
| **`MASHUP`** | **User Choice** | Stored as parent + `components: [Track A, Track B]`. UI checkboxes: *Queue Mashup Edit (if circulating)*, *Queue Track A*, *Queue Track B*, or *Save Set Cut*. |
| **`BOOTLEG_VIP`** | **Conditional** | Searches SoundCloud/Bandcamp first (free download / `yt-dlp` audio option for public bootlegs), plus custom `sldl` query with relaxed duration tolerance. |

---

## 6. Sample Playback & Verification UX ("A/B Match Verifier")

Every pending identification is verified quickly on Android, Linux, or Windows before entering the Soulseek queue:

* **Side-by-Side Native A/B Player (`just_audio`):**
  * **Deck A ("In Set"):** Plays your `T - 10s` to `T + 10s` mix slice — streamed directly over **home Wi-Fi** (via mDNS from Linux/Windows, including `-15s / +15s` live scrubbing) or automatically from **Google Drive** (`snippet_drive_id`, ~160 KB `64 kbps` Opus) when on **Android cellular data**.
  * **Deck B ("Found Match"):** Plays a 30-second studio preview of each ranked candidate.
* **Zero-Key Preview Waterfall:**
  1. **Deezer Public Search API** (`https://api.deezer.com/search?q=...`) — Free, keyless, direct 30s MP3 preview URLs + ISRC + duration.
  2. **Apple iTunes Search API** (`https://itunes.apple.com/search?term=...&entity=song`) — Free, keyless, 30s M4A preview URLs.
  3. **YouTube / SoundCloud / Bandcamp Embed** — Fallback for underground dubs, VIPs, or bootlegs.
* **Fast Triage Controls (Keyboard Shortcuts & Mobile Swipe):**
  * `Enter` / **Confirm**: Locks `confirmed_track_id`, promotes `**`/`***` released tracks into `Tracks` (`QUEUED`), and prunes temporary Drive snippet.
  * `I` / **Unreleased ID**: Marks `UNRELEASED_ID`, adds to Watchlist.
  * `M` / **Mashup**: Opens component splitter for Track A / Track B.
  * `S` / **Re-slice +20s**: Shifts audio probe window and re-runs Shazam/AcoustID.

---

## 7. Set Triage, Safe Disk Cleanup & Soulseek CLI (`sldl`) Automation

### 7.1 Set Triage Engine
* **`INCOMPLETE` / `LISTENING`:** Pinned to the top of the home dashboard with `last_position_sec` so you pick up right where you paused.
* **`AMAZING`:** Moves the physical file from `/mnt/ssd/Mixes/<file>.mp4` into `/mnt/ssd/Mixes/Favs/<file>.mp4` and updates `Sets.local_rel_path` in Google Sheets (`fast_hash` preserves identity automatically).
* **`KEEP`:** Keeps the physical file in `/mnt/ssd/Mixes/`.
* **`DELETE` + Safe-Delete Guard:**
  * Before removing any multi-GB `.mp4`, verifies that **every** `**` and `***` mark on that set is in a terminal safe state (`DOWNLOADED`, `SNIPPET_ARCHIVED`, or explicitly `SKIPPED`—bypassed only if `no_download_set = true`).
  * Moves files to the **OS Trash** (`gio trash` on Linux, `send2trash` / Recycle Bin on Windows) rather than irreversible `rm`, and updates `Sets.verdict = DELETED`.

### 7.2 Playlist Builder & Adjustable Soulseek (`sldl`) Quality Waterfall
* **Smart Playlists & Views:**
  * *Ready for Soulseek (`**` & `***` Confirmed)*
  * *3-Star Bangers Only (`***`)*
  * *ID Watchlist (Waiting for Release)*
  * *Per-Set / Per-Artist Exports*
* **Export Formats:** `.csv` (native `sldl` input), `.m3u8` (standard player playlist), and `.txt`.
* **Adjustable Quality Profile (Default: `320` / `256` First -> First Available Higher or Lower):**
  * `sldl` (`fiso64/slsk-batchdl`) separates **Preferred ranking (`--pref-*`)** from **Hard rejection (`--cond`)**. Mix-ID configures it so `320` and `256` kbps files are always ranked #1, while **never rejecting** tracks that only exist in higher (`FLAC`/`WAV`) or lower (`192`/`160`/`128` kbps) formats:
    ```bash
    sldl queue.csv \
      --path "/path/to/Downloads/Mix-ID" \
      --pref-format "mp3,m4a,opus,flac" \
      --pref-min-bitrate 256 \
      --pref-max-bitrate 320 \
      --min-bitrate 96 \
      --length-tol 15 \
      --desperate \
      --print-results
    ```
  * **Adjustable in UI Settings:** Switch anytime between:
    * `320 / 256 Preferred (Any Fallback)` *(Default — prefers 320k/256k, grabs FLAC or <256k if needed)*
    * `FLAC / Lossless Preferred`
    * `320 Strict Only`
    * Optional toggle: **Auto-transcode `FLAC`/`WAV` fallbacks to `320 kbps` MP3** via `ffmpeg` after download.
  * **Anti-Mix-File Filter:** When `Tracks.track_kind != FULL_SET`, configures `sldl` title/path filters to reject matches containing `"live set"`, `"boiler room"`, `"tomorrowland"`, or `"full set"` and enforces `--length-tol` against `duration_sec` so Soulseek never pulls a 90-minute mix instead of a 4-minute single.
  * **Post-Run Sync:** Parses `sldl`'s result log, sets `download_state = DOWNLOADED`, saves `downloaded_rel_path`, flags misses as `MANUAL_NEEDED`, and regenerates `Mix-ID-Favorites.m3u8`.

---

## 8. Legacy Data Migration: Importing the Existing 1,950-Line `Mixes` Google Doc

A dedicated one-time script (`scripts/import_legacy_gdoc.py`) pre-populates the Google Sheets database from the existing doc (`1to1YyllwtQBz6ehNGP64gwlbtjtwnIyC1jkkABB5NeU`):

1. **Export & Parse Sections:** Fetch doc markdown/JSON via `gdocs`, split by set headers (`## ...` and standalone bold title blocks).
2. **Preserve Already-Identified Sets:** Sets with full tracklists (e.g., *Swedish House Mafia @ Tomorrowland 2025*, *Fred again.. Boiler Room*, *Tiësto @ Giza 2025*, *KREAM Liquid Lab Vol. 9*) import directly into `SetTracklists`, `Marks` (for lines carrying `*`/`**`/`***`), and `Tracks`.
3. **Parse Raw Timestamp Blocks:** Convert lines like `31:41 ***`, `00:00 - 14:45 In Maidjan **`, `The song`, and `Both Songs` into `Marks` with exact `start_sec`, `end_sec`, `rating`, and embedded YouTube `?t=...s` URLs. Handle markdown-escaped asterisks (`\*`, `\*\*`).
4. **Capture Set Verdicts & Flags:** Normalize `KEEP`, `KEEEP` -> `KEEP`, `DELETE`, `INCOMPLETE`, and `NO-download` -> `no_download_set = true`.
5. **Match to Physical Files:** Compute `fast_hash` + fuzzy-match parsed set titles against `/mnt/ssd/Mixes/` and `/mnt/ssd/Mixes/Favs/` (automatically marking files already inside `Favs/` as `AMAZING`).

---

## 9. Proposed Project Scaffold & Phased Implementation Roadmap

### 9.1 Proposed Repository Layout (`/mnt/ssd/Mixes/mix-id/`)

```text
mix-id/
├── PLAN.md
├── README.md
├── apps/
│   └── flutter_client/         # True-native Flutter app (Android APK, Linux GTK, Windows .exe)
├── services/
│   └── engine/                 # Python 3.12 FastAPI + Stages 0-3 + Stage 4 Windows AI worker + FFmpeg + sldl
├── packages/
│   └── schema/                 # Shared JSON Schema / Dart + Pydantic models for the 5 Sheet tabs
├── scripts/
│   └── import_legacy_gdoc.py   # Legacy Google Doc -> Google Sheets migration script
└── data/                       # Gitignored: local SQLite cache, snippets, sldl logs, secrets.toml
```

### 9.2 Implementation Milestones

| Milestone | Scope | Key Deliverable |
| --- | --- | --- |
| **M1: Foundation, Sheets Schema, Auth & Doc Importer** | Single GCP project setup (Sheets, Drive, YouTube Data API v3), `config.toml`/`secrets.toml` + Keyring, Watch-Root `ffprobe` + `fast_hash` scanner, and `import_legacy_gdoc.py`. | All existing sets, `fast_hash` keys, timestamps, ratings, and verdicts imported cleanly into Google Sheets. |
| **M2: True-Native Flutter Client (Android, Linux, Windows)** | Offline-first SQLite (`drift`), Google OAuth PKCE, Android `MediaStore` + Share Sheet, Watch-Root folder picker, and 1-tap timestamp + `0`/`*`/`**`/`***` logger. | Open native app on any device and log/sync sets & timestamps in < 1 second, online or offline. |
| **M3: Core Track ID Pipeline (Stages 0–3) & Dual-Transport A/B Verifier** | `ffprobe` probe + YouTube API v3 / `yt-dlp` comments + 1001TL/`mixes.wiki`/RA/Setlist.fm + `ffmpeg ±10s` slicer + `shazamio`/`fpcalc` + Wi-Fi mDNS & Drive Opus sync + `just_audio` A/B Verifier. | Stages 0–3 resolve tracklists & audio fingerprints on both Linux & Windows, with A/B preview over Wi-Fi or mobile data. |
| **M4: Windows-Only Last-Resort AI Worker (`AI_QUEUED`)** | Stage 4 worker polling `AI_QUEUED` marks on Windows via local `Ollama + SearXNG` with `trafilatura` + strict quote-grounded verification. | Tough unknown tracks queue seamlessly from any device and get deep-investigated when Windows runs. |
| **M5: Adjustable Soulseek (`sldl`) Runner & Playlist Exporter** | Smart filter views, `.csv`/`.m3u8` exporter, `sldl` runner (`320`/`256` preferred + first-available fallback + anti-full-set guard), and automatic `DOWNLOADED` sync. | Confirmed `**` and `***` tracks auto-download cleanly into your offline library. |
| **M6: Set Triage Automation & ID Watchlist** | `Favs/` auto-mover (`AMAZING`), Safe-Delete guard + OS Trash (`DELETE`), and periodic `UNRELEASED_ID` release checker. | Full closed loop from listening -> ID -> download -> safe SSD cleanup. |

---

## 10. Locked-In Configuration & Architectural Decisions

| Decision Area | Finalized Choice |
| --- | --- |
| **Client Stack (Windows, Linux, Android)** | **True-native Flutter** app with offline SQLite (`drift`) + Android `MediaStore` & Share Sheet. |
| **File Discovery & Cross-OS Paths** | **Watch Roots** (Linux/Windows) + **Android `MediaStore`**, bound via `fast_hash` (192 KB partial hash) + `youtube_id` + normalized title/duration in a local `device_files` table (zero full-disk scans). |
| **Local AI (`Ollama + SearXNG`) Role** | **Stage 4 Last Resort** via async `Marks.status = AI_QUEUED`, processed exclusively by the **Windows** engine when online. |
| **Audio Snippet Delivery** | **Dual transport:** Fast direct streaming over **home Wi-Fi (mDNS)** + automatic tiny (`64 kbps` Opus, ~160 KB) **Google Drive** upload for **Android cellular data**. |
| **Soulseek (`sldl`) Quality Target** | **Adjustable in UI;** default prefers **`320` / `256` kbps** first and accepts the **first available higher (`FLAC`) or lower fallback** (blocking only `< 96 kbps` stubs and full DJ sets). |
| **Networking & Auth** | Assumes **system-wide OS VPN** (no per-adapter proxy config); uses **1 free GCP project** (Sheets + Drive + **YouTube Data API v3** primary to beat VPN bot blocks) + `yt-dlp` browser cookies fallback + OS Keyring for `sldl`. |
