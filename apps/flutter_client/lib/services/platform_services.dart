import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// A link or media file handed to Mix-ID by Android's share sheet.
class SharedPayload {
  final String kind; // text | file | files
  final String value;
  final String name;
  final List<String> files;

  const SharedPayload({
    required this.kind,
    this.value = '',
    this.name = '',
    this.files = const [],
  });

  factory SharedPayload.fromMap(Map<dynamic, dynamic> map) {
    final rawFiles = (map['files'] as List?)?.map((e) => '$e').toList() ?? const <String>[];
    return SharedPayload(
      kind: '${map['kind'] ?? 'text'}',
      value: '${map['value'] ?? ''}',
      name: '${map['name'] ?? ''}',
      files: rawFiles,
    );
  }

  bool get isUrl => kind == 'text' && (value.startsWith('http://') || value.startsWith('https://'));
}

class ShareService {
  static const _channel = MethodChannel('mix_id/share');
  final StreamController<SharedPayload> _events = StreamController<SharedPayload>.broadcast();
  Stream<SharedPayload> get events => _events.stream;

  Future<SharedPayload?> init() async {
    if (!Platform.isAndroid) return null;
    _channel.setMethodCallHandler((call) async {
      if (call.method == 'onShare' && call.arguments is Map) {
        _events.add(SharedPayload.fromMap(call.arguments as Map));
      }
      return null;
    });
    try {
      final initial = await _channel.invokeMethod<Map>('getInitialShare');
      if (initial != null) return SharedPayload.fromMap(initial);
    } catch (e) {
      debugPrint('Share intake unavailable: $e');
    }
    return null;
  }

  Future<void> dispose() async {
    await _events.close();
  }
}

class DiscoveredEngine {
  final String name;
  final String host;
  final int port;

  const DiscoveredEngine({required this.name, required this.host, required this.port});

  String get url => 'http://$host:$port';
}

/// Android NSD/mDNS lookup for `_mixid._tcp.` advertised by the desktop engine.
class EngineDiscoveryService {
  static const _channel = MethodChannel('mix_id/discovery');

  Future<List<DiscoveredEngine>> discover() async {
    if (!Platform.isAndroid) return const [];
    try {
      final rows = await _channel.invokeMethod<List>('discover') ?? const [];
      return rows
          .cast<Map>()
          .map(
            (r) => DiscoveredEngine(
              name: '${r['name'] ?? 'Mix-ID'}',
              host: '${r['host'] ?? ''}',
              port: (r['port'] as num?)?.toInt() ?? 8765,
            ),
          )
          .where((e) => e.host.isNotEmpty)
          .toList();
    } on PlatformException catch (e) {
      debugPrint('mDNS discovery failed: ${e.message}');
      return const [];
    }
  }
}

class AndroidMediaItem {
  final String uri;
  final String path;
  final String name;
  final int size;
  final String mime;

  const AndroidMediaItem({
    required this.uri,
    required this.path,
    required this.name,
    required this.size,
    required this.mime,
  });

  bool get isVideo => mime.startsWith('video/');
  String get playablePath => path.isNotEmpty ? path : uri;
}

/// Android MediaStore index: fast, scoped-storage-friendly listing of local mixes.
class AndroidMediaService {
  static const _channel = MethodChannel('mix_id/media');

  Future<bool> hasPermission() async {
    if (!Platform.isAndroid) return false;
    try {
      return await _channel.invokeMethod<bool>('hasPermission') ?? false;
    } on PlatformException {
      return false;
    }
  }

  Future<bool> requestPermission() async {
    if (!Platform.isAndroid) return false;
    try {
      return await _channel.invokeMethod<bool>('requestPermission') ?? false;
    } on PlatformException {
      return false;
    }
  }

  Future<List<AndroidMediaItem>> scan() async {
    if (!Platform.isAndroid) return const [];
    final rows = await _channel.invokeMethod<List>('scan') ?? const [];
    return rows
        .cast<Map>()
        .map(
          (r) => AndroidMediaItem(
            uri: '${r['uri'] ?? ''}',
            path: '${r['path'] ?? ''}',
            name: '${r['name'] ?? ''}',
            size: (r['size'] as num?)?.toInt() ?? 0,
            mime: '${r['mime'] ?? ''}',
          ),
        )
        .toList();
  }
}
