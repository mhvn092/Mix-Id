# Mix-ID Native Flutter Client

Cross-platform true-native UI targeting **Android (`.apk`)**, **Linux (GTK)**, and **Windows (`.exe`)** from a single Dart codebase.

## Implemented Features
- **Offline-first SQLite (`sqflite` / `sqflite_common_ffi`):** Add sets and log `OK` / `★` / `★★` / `★★★` timestamps instantaneously on any device, even offline.
- **In-App Google OAuth & Sheet Provisioning (`Settings`):**
  - **Android:** Native `google_sign_in` + direct `SheetsApi` v4 & `DriveApi` v3 sync/playback when away from home Wi-Fi.
  - **Linux / Windows:** 1-click **"Sign in with Google"** triggering the Companion Engine's loopback OAuth 2.0 PKCE flow and `file_picker` upload for `client_secret.json`.
- **A/B Match Verifier (`just_audio`):** Deck A plays your `±10s` mix slice (over home Wi-Fi LAN or cellular Google Drive Opus), Deck B plays 30s studio previews.
- **Soulseek & Triage Controls:** Adjustable quality waterfall (`320 / 256 Preferred`), `sldl` CSV export/runner, `AMAZING -> Favs/` move, and Safe-Delete verification.

## Building & Running (Once Flutter SDK 3.24+ Is Installed)

> **Note:** On networks where `storage.googleapis.com` returns `403` to CLI downloads, download the Flutter SDK bundle via browser or switch VPN exit node before running `flutter pub get`.

```bash
cd apps/flutter_client
flutter create . --platforms=android,linux,windows --org com.mhvn --project-name mix_id_client
flutter pub get
flutter analyze
flutter test

# Linux (requires: sudo apt install clang cmake ninja-build pkg-config libgtk-3-dev liblzma-dev)
flutter run -d linux

# Android APK
flutter build apk --release

# Windows (.exe)
flutter build windows --release
```
