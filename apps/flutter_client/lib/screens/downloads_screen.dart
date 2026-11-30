import 'dart:async';

import 'package:flutter/material.dart';

import '../state/app_controller.dart';

class DownloadsScreen extends StatefulWidget {
  final AppController ctrl;
  const DownloadsScreen({super.key, required this.ctrl});

  @override
  State<DownloadsScreen> createState() => _DownloadsScreenState();
}

class _DownloadsScreenState extends State<DownloadsScreen> {
  String _stateFilter = 'QUEUED';
  bool _runningSldl = false;
  String _sldlLogs = '';
  Timer? _pollTimer;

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
    super.dispose();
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
    final list = widget.ctrl.tracks
        .where((t) => _stateFilter.isEmpty || t.downloadState == _stateFilter)
        .toList();

    return Column(
      children: [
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
                    return ListTile(
                      leading: Text(
                        t.maxRating > 0 ? '★' * t.maxRating : 'OK',
                        style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                      ),
                      title: Text('${t.canonicalArtist} - ${t.canonicalTitle}'),
                      subtitle: Text(t.soulseekQuery.isNotEmpty ? t.soulseekQuery : t.trackKind),
                      trailing: Wrap(
                        spacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Chip(label: Text(t.downloadState)),
                          if (widget.ctrl.engineOnline && t.canQueue)
                            OutlinedButton(
                              onPressed: () => _updateTrack(t.trackId, 'QUEUED'),
                              child: const Text('Queue'),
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
