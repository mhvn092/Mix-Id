import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:just_audio/just_audio.dart';

class PreviewPlayer extends ValueNotifier<String?> {
  PreviewPlayer() : super(null);

  final AudioPlayer? _player = Platform.isLinux ? null : AudioPlayer();
  Process? _process;
  int _request = 0;

  Future<void> play(String key, String url,
      {Map<String, String>? headers}) async {
    final request = ++_request;
    _process?.kill();
    _process = null;
    value = key;
    try {
      final player = _player;
      if (player != null) {
        await player.stop();
        if (request != _request) return;
        await player.setUrl(url, headers: headers);
        if (request != _request) return;
        await player.play();
      } else {
        final process = await Process.start('ffplay', [
          '-nodisp',
          '-autoexit',
          '-loglevel',
          'error',
          if (headers != null && headers.isNotEmpty) ...[
            '-headers',
            headers.entries
                .map((header) => '${header.key}: ${header.value}\r\n')
                .join(),
          ],
          url,
        ]);
        if (request != _request) {
          process.kill();
          return;
        }
        _process = process;
        final error = await process.stderr.transform(utf8.decoder).join();
        final exitCode = await process.exitCode;
        if (request == _request && (exitCode != 0 || error.isNotEmpty)) {
          throw StateError(error.trim().isEmpty
              ? 'ffplay exited with $exitCode'
              : error.trim());
        }
      }
    } catch (_) {
      if (request == _request) rethrow;
    } finally {
      if (request == _request) {
        _process = null;
        value = null;
      }
    }
  }

  Future<void> stop() async {
    _request++;
    _process?.kill();
    _process = null;
    value = null;
    await _player?.stop();
  }

  @override
  void dispose() {
    _request++;
    _process?.kill();
    _player?.dispose();
    super.dispose();
  }
}
