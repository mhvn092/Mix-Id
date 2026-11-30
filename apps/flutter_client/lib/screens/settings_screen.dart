import 'dart:async';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../state/app_controller.dart';

class SettingsScreen extends StatefulWidget {
  final AppController ctrl;
  const SettingsScreen({super.key, required this.ctrl});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _engineUrlCtrl = TextEditingController();
  final _engineRootCtrl = TextEditingController();
  final _sheetIdCtrl = TextEditingController();
  final _downloadDirCtrl = TextEditingController();
  final _slskUserCtrl = TextEditingController();
  final _slskPassCtrl = TextEditingController();
  final _ytApiKeyCtrl = TextEditingController();
  final _ollamaUrlCtrl = TextEditingController();
  final _ollamaModelCtrl = TextEditingController();
  final _searxngUrlCtrl = TextEditingController();

  late List<String> _watchRoots;
  late String _qualityProfile;
  late String _ytBrowser;
  late bool _aiEnabled;
  Timer? _pollTimer;

  @override
  void initState() {
    super.initState();
    _loadFields();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    super.dispose();
  }

  void _loadFields() {
    final s = widget.ctrl.settings;
    _engineUrlCtrl.text = widget.ctrl.engine.baseUrl;
    _engineRootCtrl.text = widget.ctrl.engineRoot;
    _sheetIdCtrl.text = widget.ctrl.mobileSpreadsheetId.isNotEmpty
        ? widget.ctrl.mobileSpreadsheetId
        : s.spreadsheetId;
    _downloadDirCtrl.text = s.downloadDir;
    _slskUserCtrl.text = s.soulseekUsername;
    _ollamaUrlCtrl.text = s.ollamaUrl;
    _ollamaModelCtrl.text = s.ollamaModel;
    _searxngUrlCtrl.text = s.searxngUrl;
    _watchRoots = List<String>.from(s.watchRoots);
    _qualityProfile = s.soulseekQualityProfile;
    _ytBrowser = s.youtubeCookiesFromBrowser;
    _aiEnabled = s.aiWorkerEnabled;
  }

  Future<void> _signInWithGoogle() async {
    if (widget.ctrl.isAndroid && !widget.ctrl.engineOnline) {
      try {
        final acc = await widget.ctrl.mobileAuth.signIn();
        if (acc == null && mounted) {
          widget.ctrl.reportError('Google Sign-In was cancelled.');
        }
        if (mounted) setState(() {});
      } catch (e) {
        final msg = e.toString();
        if (msg.contains('10:') || msg.contains('sign_in_failed')) {
          widget.ctrl.reportError(
            'Android Google Sign-In blocked (ApiException 10). Add an Android OAuth Client ID in Google Cloud Console for com.example.mix_id_client with SHA-1 21:FB:DC:2C:F2:D2:95:7B:59:DA:13:2D:9D:8F:C4:28:0C:33:32:87 (keep app in Testing mode with your email in Test Users), OR sync via your Desktop Engine over Wi-Fi.',
          );
        } else {
          widget.ctrl.reportError('Android Google Sign-In failed: $e');
        }
      }
      return;
    }
    try {
      await widget.ctrl.engine.startGoogleLogin();
      _pollTimer?.cancel();
      _pollTimer = Timer.periodic(const Duration(seconds: 2), (t) async {
        final st = await widget.ctrl.engine.getGoogleAuthStatus();
        if (st.signedIn || st.flowState == 'error') {
          t.cancel();
          await widget.ctrl.refreshFromEngine();
          if (mounted) setState(_loadFields);
        }
      });
    } catch (e) {
      widget.ctrl.reportError('Google Sign-In failed: $e');
    }
  }

  Future<void> _pickClientSecret() async {
    final picked = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: ['json'],
    );
    if (picked == null || picked.files.single.path == null) return;
    final jsonContent = await File(picked.files.single.path!).readAsString();
    await widget.ctrl.engine.uploadClientSecrets(jsonContent);
    await widget.ctrl.refreshFromEngine();
    setState(() {});
  }

  Future<void> _saveEngineSettings() async {
    try {
      await widget.ctrl.setEngineUrl(_engineUrlCtrl.text);
      await widget.ctrl.setEngineRoot(_engineRootCtrl.text);
      await widget.ctrl.setMobileSpreadsheetId(_sheetIdCtrl.text);
      if (widget.ctrl.engineOnline) {
        await widget.ctrl.engine.updateSettings({
          'watch_roots': _watchRoots,
          'download_dir': _downloadDirCtrl.text.trim(),
          'spreadsheet_id': _sheetIdCtrl.text.trim(),
          'soulseek_quality_profile': _qualityProfile,
          'soulseek_username': _slskUserCtrl.text.trim(),
          if (_slskPassCtrl.text.isNotEmpty) 'soulseek_password': _slskPassCtrl.text,
          if (_ytApiKeyCtrl.text.isNotEmpty) 'youtube_api_key': _ytApiKeyCtrl.text.trim(),
          'youtube_cookies_from_browser': _ytBrowser,
          'ai_worker_enabled': _aiEnabled,
          'ai_worker_ollama_url': _ollamaUrlCtrl.text.trim(),
          'ai_worker_ollama_model': _ollamaModelCtrl.text.trim(),
          'ai_worker_searxng_url': _searxngUrlCtrl.text.trim(),
        });
        _slskPassCtrl.clear();
        await widget.ctrl.refreshFromEngine();
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Settings saved!')));
      }
    } catch (e) {
      widget.ctrl.reportError('Save settings failed: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = widget.ctrl.authStatus;
    final mobileAcc = widget.ctrl.mobileAuth.currentAccount;
    final email = auth.email.isNotEmpty ? auth.email : (mobileAcc?.email ?? '');
    final isSignedIn = auth.signedIn || mobileAcc != null;

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Google Account & Sheets Sync', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
                const SizedBox(height: 6),
                Text(isSignedIn ? 'Signed in as $email' : 'Not signed in yet'),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    if (widget.ctrl.engineOnline)
                      OutlinedButton.icon(
                        onPressed: _pickClientSecret,
                        icon: const Icon(Icons.key),
                        label: Text(auth.hasClientSecrets ? 'Replace client_secret.json' : 'Pick client_secret.json'),
                      ),
                    FilledButton.icon(
                      onPressed: _signInWithGoogle,
                      icon: const Icon(Icons.login),
                      label: const Text('Sign in with Google'),
                    ),
                    FilledButton.tonal(
                      onPressed: () async {
                        if (widget.ctrl.engineOnline) {
                          await widget.ctrl.engine.initGoogleSheet();
                          await widget.ctrl.refreshFromEngine();
                          setState(_loadFields);
                        } else if (widget.ctrl.isAndroid) {
                          final sid = await widget.ctrl.mobileAuth.createMixIdSpreadsheet();
                          await widget.ctrl.setMobileSpreadsheetId(sid);
                          setState(_loadFields);
                        }
                      },
                      child: const Text('Create & Link Mix-ID Sheet'),
                    ),
                    OutlinedButton(
                      onPressed: widget.ctrl.syncAll,
                      child: const Text('Sync Now'),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _sheetIdCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Google Spreadsheet ID',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                if (auth.spreadsheetUrl.isNotEmpty)
                  TextButton(
                    onPressed: () => launchUrl(Uri.parse(auth.spreadsheetUrl)),
                    child: const Text('Open Spreadsheet in Browser'),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Engine, Watch Roots, Soulseek & Windows AI', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
                const SizedBox(height: 10),
                TextField(
                  controller: _engineUrlCtrl,
                  decoration: const InputDecoration(labelText: 'Companion Engine URL', border: OutlineInputBorder(), isDense: true),
                ),
                if (!widget.ctrl.isAndroid) ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: _engineRootCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Bundled Engine Data Folder (blank = auto)',
                      helperText: 'Holds config.toml, the SQLite database, snippets and engine.log.',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      OutlinedButton.icon(
                        onPressed: () async {
                          final dir = await FilePicker.platform.getDirectoryPath();
                          if (dir != null) setState(() => _engineRootCtrl.text = dir);
                        },
                        icon: const Icon(Icons.folder_open),
                        label: const Text('Choose Engine Folder'),
                      ),
                      const SizedBox(width: 8),
                      FilledButton.tonalIcon(
                        onPressed: () async {
                          await widget.ctrl.retryEngine();
                          if (mounted) setState(_loadFields);
                        },
                        icon: const Icon(Icons.play_arrow),
                        label: Text(widget.ctrl.engineOnline ? 'Restart Check' : 'Start Bundled Engine'),
                      ),
                    ],
                  ),
                ],
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  children: [
                    for (final r in _watchRoots)
                      Chip(
                        label: Text(r),
                        onDeleted: () => setState(() => _watchRoots.remove(r)),
                      ),
                    if (!widget.ctrl.isAndroid)
                      ActionChip(
                        avatar: const Icon(Icons.add),
                        label: const Text('Add Watch Folder'),
                        onPressed: () async {
                          final dir = await FilePicker.platform.getDirectoryPath();
                          if (dir != null && !_watchRoots.contains(dir)) {
                            setState(() => _watchRoots.add(dir));
                          }
                        },
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _qualityProfile,
                  decoration: const InputDecoration(labelText: 'Soulseek Quality Target', border: OutlineInputBorder(), isDense: true),
                  items: const [
                    DropdownMenuItem(value: '320_256_preferred', child: Text('320 / 256 Preferred (Any Valid Fallback)')),
                    DropdownMenuItem(value: 'flac_preferred', child: Text('FLAC / Lossless Preferred')),
                    DropdownMenuItem(value: '320_strict', child: Text('320 kbps MP3 Strict Only')),
                  ],
                  onChanged: (v) => setState(() => _qualityProfile = v ?? '320_256_preferred'),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _downloadDirCtrl,
                  decoration: const InputDecoration(labelText: 'Soulseek Download Folder', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _slskUserCtrl,
                        decoration: const InputDecoration(labelText: 'Soulseek Username', border: OutlineInputBorder(), isDense: true),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: _slskPassCtrl,
                        obscureText: true,
                        decoration: const InputDecoration(labelText: 'Soulseek Password', border: OutlineInputBorder(), isDense: true),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _ytBrowser,
                  decoration: const InputDecoration(labelText: 'YouTube Cookies Browser (yt-dlp fallback)', border: OutlineInputBorder(), isDense: true),
                  items: const [
                    DropdownMenuItem(value: '', child: Text('None (Use YouTube Data API v3)')),
                    DropdownMenuItem(value: 'chrome', child: Text('chrome')),
                    DropdownMenuItem(value: 'firefox', child: Text('firefox')),
                    DropdownMenuItem(value: 'brave', child: Text('brave')),
                    DropdownMenuItem(value: 'edge', child: Text('edge')),
                  ],
                  onChanged: (v) => setState(() => _ytBrowser = v ?? ''),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _ytApiKeyCtrl,
                  obscureText: true,
                  decoration: const InputDecoration(
                    labelText: 'YouTube Data API v3 Key (optional, VPN-safe)',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                SwitchListTile(
                  value: _aiEnabled,
                  onChanged: (v) => setState(() => _aiEnabled = v),
                  title: const Text('Enable Windows Last-Resort AI Worker (Ollama + SearXNG)'),
                ),
                TextField(
                  controller: _ollamaUrlCtrl,
                  decoration: const InputDecoration(labelText: 'Ollama URL', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _ollamaModelCtrl,
                  decoration: const InputDecoration(labelText: 'Ollama Model', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _searxngUrlCtrl,
                  decoration: const InputDecoration(labelText: 'SearXNG URL', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 14),
                FilledButton(onPressed: _saveEngineSettings, child: const Text('Save Settings')),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
