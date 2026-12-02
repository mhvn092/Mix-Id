import 'dart:async';

import 'package:flutter/material.dart';

import '../models/mix_models.dart';
import '../services/preview_player.dart';
import '../state/app_controller.dart';

class DownloadsScreen extends StatefulWidget {
  final AppController ctrl;
  const DownloadsScreen({super.key, required this.ctrl});

  @override
  State<DownloadsScreen> createState() => _DownloadsScreenState();
}

class _DownloadsScreenState extends State<DownloadsScreen> {
  String _stateFilter = 'QUEUED';
  String _query = '';
  bool _runningSldl = false;
  bool _syncingDownloads = false;
  String _sldlLogs = '';
  Timer? _pollTimer;
  final PreviewPlayer _player = PreviewPlayer();
  final TextEditingController _searchCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    if (widget.ctrl.engineOnline) {
      unawaited(_syncSldlStatus());
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _player.dispose();
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _playTrack(Track t) async {
    final key = t.trackId;
    if (_player.value == key) {
      await _player.stop();
      return;
    }
    final url = widget.ctrl.engineOnline
        ? widget.ctrl.engine.trackPreviewUrl(t.trackId)
        : t.previewUrl;
    if (url.isEmpty) {
      widget.ctrl.reportError('No audio file or preview URL available for this track.');
      return;
    }
    try {
      await _player.play(key, url);
    } catch (e) {
      widget.ctrl.reportError('Audio playback failed: $e');
    }
  }

  Future<void> _editTrack(Track t) async {
    final artistCtrl = TextEditingController(text: t.canonicalArtist);
    final titleCtrl = TextEditingController(text: t.canonicalTitle);
    final mixCtrl = TextEditingController(text: t.mixOrVersion);
    var kind = t.trackKind;
    final action = await showDialog<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Edit / Mark Track'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: artistCtrl,
                  decoration: const InputDecoration(labelText: 'Artist', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: titleCtrl,
                  decoration: const InputDecoration(labelText: 'Title', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: mixCtrl,
                  decoration: const InputDecoration(labelText: 'Mix / Remix (optional)', border: OutlineInputBorder(), isDense: true),
                ),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  value: kind,
                  decoration: const InputDecoration(labelText: 'Track Kind', border: OutlineInputBorder(), isDense: true),
                  items: const [
                    DropdownMenuItem(value: 'RELEASED', child: Text('RELEASED')),
                    DropdownMenuItem(value: 'BOOTLEG_VIP', child: Text('BOOTLEG_VIP')),
                    DropdownMenuItem(value: 'MASHUP', child: Text('MASHUP')),
                    DropdownMenuItem(value: 'UNRELEASED_ID', child: Text('UNRELEASED_ID (Watchlist)')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => kind = v);
                  },
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Cancel')),
            OutlinedButton(onPressed: () => Navigator.of(ctx).pop('save'), child: const Text('Save')),
            if (kind != 'UNRELEASED_ID')
              FilledButton(onPressed: () => Navigator.of(ctx).pop('queue'), child: const Text('Save & Queue')),
          ],
        ),
      ),
    );
    final artist = artistCtrl.text.trim();
    final title = titleCtrl.text.trim();
    final mix = mixCtrl.text.trim();
    artistCtrl.dispose();
    titleCtrl.dispose();
    mixCtrl.dispose();
    if (action == null) return;
    try {
      await widget.ctrl.engine.updateTrack(t.trackId, {
        'canonical_artist': artist,
        'canonical_title': title,
        'mix_or_version': mix,
        'track_kind': kind,
        if (action == 'queue') 'download_state': 'QUEUED',
      });
      await widget.ctrl.refreshFromEngine();
    } catch (e) {
      widget.ctrl.reportError('Update track failed: $e');
    }
  }

  Future<void> _matchDownloaded() async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _syncingDownloads = true);
    try {
      final res = await widget.ctrl.engine.syncSoulseekDownloads();
      await widget.ctrl.refreshFromEngine();
      final logs = (res['logs'] ?? '').toString().trim();
      if (mounted) {
        setState(() {
          if (logs.isNotEmpty) _sldlLogs = logs;
        });
        messenger.showSnackBar(
          SnackBar(content: Text('Matched ${res['matched']}/${res['checked']} downloaded track(s)')),
        );
      }
    } catch (e) {
      widget.ctrl.reportError('Match downloads failed: $e');
    } finally {
      if (mounted) setState(() => _syncingDownloads = false);
    }
  }

  Future<void> _syncSldlStatus() async {
    try {
      final res = await widget.ctrl.engine.getSldlStatus();
      final running = res['running'] == true;
      final logs = (res['logs'] ?? '').toString().trim();
      if (!mounted) return;
      setState(() {
        _runningSldl = running;
        if (logs.isNotEmpty) _sldlLogs = logs;
      });
      if (running && _pollTimer == null) {
        _startPolling();
      } else if (!running && _pollTimer != null) {
        _pollTimer?.cancel();
        _pollTimer = null;
        await widget.ctrl.refreshFromEngine();
        if (mounted) {
          final err = (res['error'] ?? '').toString();
          if (err.isNotEmpty) {
            widget.ctrl.reportError('Soulseek failed: $err');
          } else {
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text('Soulseek finished: ${res['downloaded']}/${res['queued']}')),
            );
          }
        }
      }
    } catch (_) {
      _pollTimer?.cancel();
      _pollTimer = null;
      if (mounted) setState(() => _runningSldl = false);
    }
  }

  void _startPolling() {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(milliseconds: 1200), (_) {
      if (mounted) unawaited(_syncSldlStatus());
    });
  }

  Future<void> _updateTrack(String trackId, String state) async {
    try {
      await widget.ctrl.engine.updateTrackState(trackId, state);
      await widget.ctrl.refreshFromEngine();
    } catch (e) {
      widget.ctrl.reportError('Update track failed: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final q = _query.trim().toLowerCase();
    final list = widget.ctrl.tracks.where((t) {
      if (_stateFilter.isNotEmpty && t.downloadState != _stateFilter) return false;
      if (q.isEmpty) return true;
      return t.canonicalArtist.toLowerCase().contains(q) ||
          t.canonicalTitle.toLowerCase().contains(q) ||
          t.mixOrVersion.toLowerCase().contains(q) ||
          t.soulseekQuery.toLowerCase().contains(q) ||
          t.downloadedRelPath.toLowerCase().contains(q);
    }).toList();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 12, 12, 4),
          child: TextField(
            controller: _searchCtrl,
            decoration: InputDecoration(
              hintText: 'Search artist, track, Soulseek query, or downloaded file...',
              prefixIcon: const Icon(Icons.search),
              suffixIcon: _query.isNotEmpty
                  ? IconButton(
                      tooltip: 'Clear search',
                      icon: const Icon(Icons.clear),
                      onPressed: () {
                        _searchCtrl.clear();
                        setState(() => _query = '');
                      },
                    )
                  : null,
              border: const OutlineInputBorder(),
              isDense: true,
            ),
            onChanged: (v) => setState(() => _query = v),
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(12),
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              for (final entry in const [
                ('QUEUED', 'Queued'),
                ('WATCHLIST_ID', 'ID Watchlist'),
                ('DOWNLOADED', 'Downloaded'),
                ('SNIPPET_ARCHIVED', 'Set Cuts'),
                ('NOT_QUEUED', 'Not Queued'),
                ('SKIPPED', 'Skipped'),
                ('', 'All'),
              ])
                ChoiceChip(
                  label: Text(entry.$2),
                  selected: _stateFilter == entry.$1,
                  onSelected: (_) => setState(() => _stateFilter = entry.$1),
                ),
              if (widget.ctrl.engineOnline) ...[
                OutlinedButton(
                  onPressed: () async {
                    try {
                      final res = await widget.ctrl.engine.checkIdWatchlist();
                      await widget.ctrl.refreshFromEngine();
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text('Checked ${res['checked']} IDs: ${res['newly_identified']} newly identified'),
                          ),
                        );
                      }
                    } catch (e) {
                      widget.ctrl.reportError('ID Check failed: $e');
                    }
                  },
                  child: const Text('Check IDs'),
                ),
                OutlinedButton(
                  onPressed: () async {
                    try {
                      final res = await widget.ctrl.engine.exportSldl();
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text('Exported ${res['exported']} tracks to ${res['csv_path']}')),
                        );
                      }
                    } catch (e) {
                      widget.ctrl.reportError('Export CSV failed: $e');
                    }
                  },
                  child: const Text('Export CSV'),
                ),
                OutlinedButton(
                  onPressed: () async {
                    try {
                      final res = await widget.ctrl.engine.exportM3u8();
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text('Exported ${res['exported']} tracks to ${res['m3u8_path']}')),
                        );
                      }
                    } catch (e) {
                      widget.ctrl.reportError('Export .m3u8 failed: $e');
                    }
                  },
                  child: const Text('Export .m3u8'),
                ),
                OutlinedButton.icon(
                  onPressed: _syncingDownloads ? null : _matchDownloaded,
                  icon: _syncingDownloads
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.sync),
                  label: const Text('Match Downloaded'),
                ),
                FilledButton.icon(
                  onPressed: _runningSldl
                      ? null
                      : () async {
                          setState(() {
                            _runningSldl = true;
                            _sldlLogs = 'Starting Soulseek (sldl)...';
                          });
                          try {
                            final res = await widget.ctrl.engine.runSldl();
                            final running = res['running'] == true;
                            final logs = (res['logs'] ?? '').toString().trim();
                            if (mounted) {
                              setState(() {
                                _runningSldl = running;
                                if (logs.isNotEmpty) _sldlLogs = logs;
                              });
                            }
                            if (running) {
                              _startPolling();
                            } else {
                              await widget.ctrl.refreshFromEngine();
                              if (mounted) {
                                ScaffoldMessenger.of(this.context).showSnackBar(
                                  SnackBar(content: Text('Soulseek finished: ${res['downloaded']}/${res['queued']}')),
                                );
                              }
                            }
                          } catch (e) {
                            if (mounted) {
                              setState(() {
                                _runningSldl = false;
                                _sldlLogs = 'Soulseek failed:\n$e';
                              });
                            }
                            widget.ctrl.reportError('Soulseek failed: $e');
                          }
                        },
                  icon: _runningSldl
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.download),
                  label: Text(_runningSldl ? 'Running...' : 'Run Soulseek'),
                ),
              ],
            ],
          ),
        ),
        if (_sldlLogs.isNotEmpty)
          Container(
            width: double.infinity,
            margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: const Color(0xFF0E1320),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: Colors.white12),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const Text(
                      'SOULSEEK LOGS',
                      style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold, letterSpacing: 1),
                    ),
                    const Spacer(),
                    TextButton(
                      onPressed: _runningSldl ? null : () => setState(() => _sldlLogs = ''),
                      child: const Text('Clear'),
                    ),
                  ],
                ),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxHeight: 180),
                  child: SingleChildScrollView(
                    child: SelectableText(
                      _sldlLogs,
                      style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                    ),
                  ),
                ),
              ],
            ),
          ),
        Expanded(
          child: list.isEmpty
              ? const Center(child: Text('No tracks in this filter.'))
              : ListView.separated(
                  itemCount: list.length,
                  separatorBuilder: (_, __) => const Divider(height: 1),
                  itemBuilder: (ctx, i) {
                    final t = list[i];
                    final canPlay = widget.ctrl.engineOnline || t.previewUrl.isNotEmpty;
                    final subtitleParts = <String>[
                      if (t.soulseekQuery.isNotEmpty) t.soulseekQuery else t.trackKind,
                      if (t.downloadedRelPath.isNotEmpty) t.downloadedRelPath,
                    ];
                    return ListTile(
                      leading: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          ValueListenableBuilder<String?>(
                            valueListenable: _player,
                            builder: (_, playingKey, __) {
                              final isPlaying = playingKey == t.trackId;
                              return IconButton(
                                tooltip: !canPlay
                                    ? 'No local file or preview'
                                    : (isPlaying ? 'Stop' : 'Play'),
                                onPressed: canPlay ? () => _playTrack(t) : null,
                                icon: Icon(isPlaying ? Icons.stop : Icons.play_arrow),
                              );
                            },
                          ),
                          Text(
                            t.maxRating > 0 ? '★' * t.maxRating : 'OK',
                            style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                          ),
                        ],
                      ),
                      title: Text('${t.canonicalArtist} - ${t.canonicalTitle}'),
                      subtitle: Text(
                        subtitleParts.join(' • '),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      trailing: Wrap(
                        spacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Chip(label: Text(t.downloadState)),
                          if (widget.ctrl.engineOnline)
                            IconButton(
                              tooltip: 'Edit / Mark Released',
                              icon: const Icon(Icons.edit),
                              onPressed: () => _editTrack(t),
                            ),
                          if (widget.ctrl.engineOnline && t.canQueue)
                            OutlinedButton(
                              onPressed: () => _updateTrack(t.trackId, 'QUEUED'),
                              child: const Text('Queue'),
                            ),
                          if (widget.ctrl.engineOnline && t.downloadState == 'DOWNLOADED')
                            IconButton(
                              tooltip: 'Wrong file -> Delete & Re-queue',
                              icon: const Icon(Icons.replay),
                              onPressed: () async {
                                try {
                                  await widget.ctrl.engine.updateTrack(t.trackId, {
                                    'download_state': 'QUEUED',
                                    'delete_file': true,
                                  });
                                  await widget.ctrl.refreshFromEngine();
                                } catch (e) {
                                  widget.ctrl.reportError('Re-queue failed: $e');
                                }
                              },
                            ),
                          if (widget.ctrl.engineOnline && t.downloadState != 'DOWNLOADED')
                            OutlinedButton(
                              onPressed: () => _updateTrack(t.trackId, 'DOWNLOADED'),
                              child: const Text('✓ Downloaded'),
                            ),
                          if (widget.ctrl.engineOnline && t.downloadState == 'QUEUED')
                            TextButton(
                              onPressed: () => _updateTrack(t.trackId, 'SKIPPED'),
                              child: const Text('Skip'),
                            ),
                        ],
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}
