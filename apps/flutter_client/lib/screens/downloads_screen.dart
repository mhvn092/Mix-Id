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
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              for (final entry in const [
                ('QUEUED', 'Queued (** & ***)'),
                ('WATCHLIST_ID', 'ID Watchlist'),
                ('DOWNLOADED', 'Downloaded'),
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
                    final res = await widget.ctrl.engine.exportSldl();
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('Exported ${res['exported']} tracks to ${res['csv_path']}')),
                      );
                    }
                  },
                  child: const Text('Export CSV'),
                ),
                FilledButton.icon(
                  onPressed: () async {
                    final res = await widget.ctrl.engine.runSldl();
                    await widget.ctrl.refreshFromEngine();
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('Soulseek finished: ${res['downloaded']}/${res['queued']}')),
                      );
                    }
                  },
                  icon: const Icon(Icons.download),
                  label: const Text('Run sldl'),
                ),
              ],
            ],
          ),
        ),
        Expanded(
          child: ListView.separated(
            itemCount: list.length,
            separatorBuilder: (_, __) => const Divider(height: 1),
            itemBuilder: (ctx, i) {
              final t = list[i];
              return ListTile(
                leading: Text(
                  '★' * t.maxRating,
                  style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                ),
                title: Text('${t.canonicalArtist} - ${t.canonicalTitle}'),
                subtitle: Text(t.soulseekQuery.isNotEmpty ? t.soulseekQuery : t.trackKind),
                trailing: Chip(label: Text(t.downloadState)),
              );
            },
          ),
        ),
      ],
    );
  }
}
