# Mix-ID Native Flutter Client (Milestone 2)

Cross-platform true-native UI targeting **Android (`.apk`)**, **Linux (GTK)**, and **Windows (`.exe`)** from a single Dart codebase.

## Planned Key Packages
- `drift` + `sqlite3_flutter_libs` — Offline-first local SQLite database & `device_files` cache
- `just_audio` — Gapless A/B audio player (local files, LAN mDNS streams, Google Drive Opus previews)
- `google_sign_in` + `googleapis` — Direct OAuth 2.0 PKCE + Google Sheets API v4 / Drive API sync
- `receive_sharing_intent` — Android Share Sheet listener for YouTube/SoundCloud/Mixcloud links
- `photo_manager` / Android `MediaStore` channel — `< 50 ms` media index lookup without full-disk scans

## Prerequisites
Install the Flutter SDK (3.24+) and verify with:
```bash
flutter doctor
```
Then scaffold and build inside `apps/flutter_client/` against the canonical schema in `../../packages/schema/schema.json` and the companion REST API served by `services/engine/`.
