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
                            _sldlLogs = 'Running Soulseek (sldl)...';
                          });
                          try {
                            final res = await widget.ctrl.engine.runSldl();
                            await widget.ctrl.refreshFromEngine();
                            final logs = (res['logs'] ?? '').toString().trim();
                            if (mounted) {
                              setState(() {
                                _sldlLogs = logs.isNotEmpty
                                    ? logs
                                    : 'Soulseek finished: ${res['downloaded']}/${res['queued']}';
                              });
                              ScaffoldMessenger.of(this.context).showSnackBar(
                                SnackBar(content: Text('Soulseek finished: ${res['downloaded']}/${res['queued']}')),
                              );
                            }
                          } catch (e) {
                            if (mounted) {
                              setState(() => _sldlLogs = 'Soulseek failed:\n$e');
                            }
                            widget.ctrl.reportError('Soulseek failed: $e');
                          } finally {
                            if (mounted) setState(() => _runningSldl = false);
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
