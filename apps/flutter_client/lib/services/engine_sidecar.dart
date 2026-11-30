import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

/// Starts (and stops) the Mix-ID companion engine that ships beside the desktop app.
///
/// Android stays a thin client; Linux/Windows get a self-contained server so the user never has
/// to remember `mix-id serve`. An already-running engine is reused instead of spawning a second one.
class EngineSidecar {
  Process? _process;
  IOSink? _logSink;
  StreamSubscription<List<int>>? _stdoutSub;
  StreamSubscription<List<int>>? _stderrSub;
  bool _logClosed = false;
  bool _spawned = false;
  String? root;
  String? lastError;

  bool get spawned => _spawned;

  Future<SidecarResult> ensureRunning({
    required String baseUrl,
    String? preferredRoot,
  }) async {
    if (kIsWeb || Platform.isAndroid || Platform.isIOS) {
      return const SidecarResult(started: false);
    }
    if (await _isHealthy(baseUrl)) {
      lastError = null;
      return SidecarResult(started: false, root: root, alreadyRunning: true);
    }

    final resolvedRoot = await _resolveRoot(preferredRoot);
    root = resolvedRoot;
    await _ensureConfig(resolvedRoot, baseUrl);

    final executable = _resolveEngineExecutable(resolvedRoot);
    if (executable == null) {
      lastError = 'Bundled engine not found. Reinstall Mix-ID or run it from the repository.';
      return SidecarResult(started: false, root: resolvedRoot, error: lastError);
    }

    final uri = Uri.tryParse(baseUrl);
    final port = uri?.hasPort == true ? uri!.port : 8765;
    final logDir = Directory(p.join(resolvedRoot, 'logs'))..createSync(recursive: true);
    final logFile = File(p.join(logDir.path, 'engine.log'));
    _logClosed = false;
    _logSink = logFile.openWrite(mode: FileMode.append);
    _logSink!.writeln('\n=== ${DateTime.now().toIso8601String()} starting ${executable.path} ===');

    try {
      _process = await Process.start(
        executable.path,
        executable.args,
        workingDirectory: resolvedRoot,
        environment: {
          'MIX_ID_ROOT': resolvedRoot,
          'MIX_ID_PORT': '$port',
          'PYTHONUNBUFFERED': '1',
        },
        includeParentEnvironment: true,
        runInShell: false,
      );
      _spawned = true;
      _stdoutSub = _process!.stdout.listen(_appendLog);
      _stderrSub = _process!.stderr.listen(_appendLog);
      unawaited(_process!.exitCode.then((code) {
        _spawned = false;
        if (!_logClosed) {
          _logSink?.writeln('=== engine exited with code $code ===');
        }
      }));
    } catch (e) {
      lastError = 'Could not launch the bundled engine: $e';
      return SidecarResult(started: false, root: resolvedRoot, error: lastError);
    }

    final deadline = DateTime.now().add(const Duration(seconds: 40));
    while (DateTime.now().isBefore(deadline)) {
      if (await _isHealthy(baseUrl)) {
        lastError = null;
        return SidecarResult(started: true, root: resolvedRoot);
      }
      if (_process == null || !_spawned) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 400));
    }

    lastError = _tailLog(logFile);
    return SidecarResult(started: false, root: resolvedRoot, error: lastError);
  }

  void _appendLog(List<int> data) {
    if (_logClosed || _logSink == null) return;
    try {
      _logSink!.add(data);
    } catch (_) {
      // Sink may already be closing/closed during shutdown.
    }
  }

  Future<void> stop() async {
    final proc = _process;
    _process = null;
    _spawned = false;
    _logClosed = true;
    await _stdoutSub?.cancel();
    await _stderrSub?.cancel();
    _stdoutSub = null;
    _stderrSub = null;
    if (proc != null) {
      proc.kill(ProcessSignal.sigterm);
    }
    try {
      await _logSink?.flush();
      await _logSink?.close();
    } catch (_) {
      // Ignore if already closed.
    }
    _logSink = null;
    if (proc == null) return;
    try {
      await proc.exitCode.timeout(const Duration(seconds: 4));
    } on TimeoutException {
      proc.kill(ProcessSignal.sigkill);
    }
  }

  Future<bool> _isHealthy(String baseUrl) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 2);
    try {
      final req = await client.getUrl(Uri.parse('${baseUrl.replaceAll(RegExp(r'/$'), '')}/health'));
      final res = await req.close().timeout(const Duration(seconds: 3));
      await res.drain<void>();
      return res.statusCode == 200;
    } catch (_) {
      return false;
    } finally {
      client.close(force: true);
    }
  }

  Future<String> _resolveRoot(String? preferredRoot) async {
    if (preferredRoot != null && preferredRoot.trim().isNotEmpty) {
      final dir = Directory(preferredRoot.trim());
      await dir.create(recursive: true);
      return dir.path;
    }
    final envRoot = Platform.environment['MIX_ID_ROOT'];
    if (envRoot != null && envRoot.trim().isNotEmpty) {
      return envRoot.trim();
    }
    final repo = _findRepoRoot();
    if (repo != null) return repo;
    final support = await getApplicationSupportDirectory();
    final dir = Directory(p.join(support.path, 'engine'));
    await dir.create(recursive: true);
    return dir.path;
  }

  String? _findRepoRoot() {
    final starts = <Directory>[
      File(Platform.resolvedExecutable).parent,
      Directory.current,
    ];
    for (final start in starts) {
      var dir = start;
      for (var i = 0; i < 10; i++) {
        if (File(p.join(dir.path, 'config.toml')).existsSync() &&
            Directory(p.join(dir.path, 'services', 'engine')).existsSync()) {
          return dir.path;
        }
        final parent = dir.parent;
        if (parent.path == dir.path) break;
        dir = parent;
      }
    }
    return null;
  }

  _EngineCommand? _resolveEngineExecutable(String resolvedRoot) {
    final exeDir = File(Platform.resolvedExecutable).parent;
    final name = Platform.isWindows ? 'mix-id-engine.exe' : 'mix-id-engine';
    for (final candidate in [
      p.join(exeDir.path, 'engine', name),
      p.join(exeDir.path, name),
    ]) {
      if (File(candidate).existsSync()) return _EngineCommand(candidate, const ['serve']);
    }

    final repo = _findRepoRoot();
    final venv = repo == null
        ? null
        : Platform.isWindows
            ? p.join(repo, 'services', 'engine', '.venv', 'Scripts', 'mix-id.exe')
            : p.join(repo, 'services', 'engine', '.venv', 'bin', 'mix-id');
    if (venv != null && File(venv).existsSync()) {
      return _EngineCommand(venv, const ['serve']);
    }
    return null;
  }

  Future<void> _ensureConfig(String resolvedRoot, String baseUrl) async {
    final config = File(p.join(resolvedRoot, 'config.toml'));
    if (config.existsSync()) return;
    final home = Platform.environment['HOME'] ??
        Platform.environment['USERPROFILE'] ??
        Directory.current.path;
    final downloads = p.join(home, 'Downloads', 'Mix-ID');
    final port = Uri.tryParse(baseUrl)?.hasPort == true ? Uri.parse(baseUrl).port : 8765;
    final device = Platform.localHostname;
    config.writeAsStringSync('''
# Generated on first launch by the Mix-ID desktop client. Edit freely.
device_name = "${device.replaceAll('"', '')}"
watch_roots = ["${home.replaceAll('\\', '\\\\')}"]
favs_subdir = "Favs"
download_dir = "${downloads.replaceAll('\\', '\\\\')}"
data_dir = "./data"

[google]
spreadsheet_id = ""
drive_snippets_folder_id = ""
upload_drive_snippets = true
client_secrets_file = "./data/client_secret.json"

[youtube]
use_data_api = true
cookies_from_browser = ""
cookies_file = ""

[soulseek]
quality_profile = "320_256_preferred"
transcode_flac_to_mp3_320 = false
length_tolerance_sec = 15
sldl_binary = "sldl"

[ai_worker]
enabled = false
ollama_url = "http://localhost:11434"
ollama_model = "qwen2.5:14b"
searxng_url = "http://localhost:8080"
poll_interval_sec = 60

[server]
host = "0.0.0.0"
port = $port
enable_mdns = true

[scheduler]
enabled = true
startup_delay_sec = 60
watchlist_interval_sec = 21600
check_ai_queue = true
''');
  }

  String _tailLog(File logFile) {
    try {
      final lines = logFile.readAsLinesSync();
      return lines.reversed.take(8).toList().reversed.join('\n');
    } catch (_) {
      return 'Engine did not become healthy. See ${logFile.path}';
    }
  }
}

class SidecarResult {
  final bool started;
  final bool alreadyRunning;
  final String? root;
  final String? error;

  const SidecarResult({
    required this.started,
    this.alreadyRunning = false,
    this.root,
    this.error,
  });
}

class _EngineCommand {
  final String path;
  final List<String> args;
  const _EngineCommand(this.path, this.args);
}
