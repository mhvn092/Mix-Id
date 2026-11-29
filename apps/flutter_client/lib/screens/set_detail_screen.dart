import 'package:flutter/material.dart';

import '../models/mix_models.dart';
import '../state/app_controller.dart';

class SetDetailScreen extends StatefulWidget {
  final AppController ctrl;
  final MixSet setItem;
  const SetDetailScreen({super.key, required this.ctrl, required this.setItem});

  @override
  State<SetDetailScreen> createState() => _SetDetailScreenState();
}

class _SetDetailScreenState extends State<SetDetailScreen> {
  final _tsCtrl = TextEditingController();
  final _noteCtrl = TextEditingController();
  late String _verdict;

  @override
  void initState() {
    super.initState();
    _verdict = widget.setItem.verdict;
  }

  Future<void> _logRating(int rating) async {
    final raw = _tsCtrl.text.trim().isEmpty ? '0:00' : _tsCtrl.text.trim();
    final sec = parseTimestampToSeconds(raw);
    await widget.ctrl.addTimestampMark(
      setId: widget.setItem.setId,
      startSec: sec,
      rawLabel: raw,
      rating: rating,
      note: _noteCtrl.text.trim(),
    );
    _tsCtrl.clear();
    _noteCtrl.clear();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Logged $raw (${rating == 0 ? "OK" : "★" * rating})')),
      );
      setState(() {});
    }
  }

  Future<void> _changeVerdict(String verdict, {bool trashFile = false}) async {
    try {
      if (widget.ctrl.engineOnline) {
        await widget.ctrl.engine.updateSetVerdict(
          widget.setItem.setId,
          verdict,
          trashFile: trashFile,
        );
        await widget.ctrl.refreshFromEngine();
      }
      setState(() => _verdict = verdict);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Blocked: $e')));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final setMarks =
        widget.ctrl.marks.where((m) => m.setId == widget.setItem.setId).toList();

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.setItem.title),
        actions: [
          if (widget.ctrl.engineOnline)
            IconButton(
              tooltip: 'Extract Tracklist Cues',
              icon: const Icon(Icons.playlist_add_check),
              onPressed: () async {
                final res = await widget.ctrl.engine.extractSetTracklist(widget.setItem.setId);
                await widget.ctrl.refreshFromEngine();
                if (context.mounted) {
                  final err = (res['youtube_error'] ?? '').toString();
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text(
                        (res['cues_found'] ?? 0) > 0
                            ? 'Extracted ${res['cues_found']} cues'
                            : (err.isNotEmpty ? err : 'No online cues found'),
                      ),
                    ),
                  );
                }
                if (mounted) setState(() {});
              },
            ),
          if (widget.ctrl.engineOnline &&
              setMarks.any((m) => m.status == 'PENDING' || m.status == 'UNIDENTIFIED'))
            IconButton(
              tooltip: 'Identify All Pending',
              icon: const Icon(Icons.auto_awesome),
              onPressed: () async {
                final res = await widget.ctrl.engine.resolveAllForSet(widget.setItem.setId);
                await widget.ctrl.refreshFromEngine();
                if (context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text('Identified ${res['needs_review'] ?? 0} tracks'),
                    ),
                  );
                }
                if (mounted) setState(() {});
              },
            ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              children: [
                Wrap(
                  spacing: 8,
                  children: [
                    for (final v in ['LISTENING', 'INCOMPLETE', 'KEEP', 'AMAZING', 'ARCHIVED', 'DELETE'])
                      ChoiceChip(
                        label: Text(v == 'AMAZING' ? 'AMAZING -> Favs' : v),
                        selected: _verdict == v,
                        onSelected: (_) => _changeVerdict(v, trashFile: v == 'DELETE'),
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    SizedBox(
                      width: 130,
                      child: TextField(
                        controller: _tsCtrl,
                        decoration: const InputDecoration(
                          labelText: 'MM:SS',
                          border: OutlineInputBorder(),
                          isDense: true,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: _noteCtrl,
                        decoration: const InputDecoration(
                          labelText: 'Note (optional)',
                          border: OutlineInputBorder(),
                          isDense: true,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(child: OutlinedButton(onPressed: () => _logRating(0), child: const Text('OK'))),
                    const SizedBox(width: 6),
                    Expanded(child: OutlinedButton(onPressed: () => _logRating(1), child: const Text('★'))),
                    const SizedBox(width: 6),
                    Expanded(child: FilledButton.tonal(onPressed: () => _logRating(2), child: const Text('★★'))),
                    const SizedBox(width: 6),
                    Expanded(child: FilledButton(onPressed: () => _logRating(3), child: const Text('★★★'))),
                  ],
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            child: ListView.builder(
              itemCount: setMarks.length,
              itemBuilder: (ctx, i) {
                final m = setMarks[i];
                final ct = m.confirmedTrack;
                final c0 = m.candidates.isNotEmpty ? m.candidates.first : null;
                final trackLabel = ct != null
                    ? '${ct.canonicalArtist} - ${ct.canonicalTitle}'
                    : (c0 != null ? '${c0.artist} - ${c0.title}' : '');
                final baseTs = m.rawLabel.isNotEmpty ? m.rawLabel : formatSeconds(m.startSec);
                return ListTile(
                  leading: Text(
                    m.rating == 0 ? 'OK' : '★' * m.rating,
                    style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                  ),
                  title: Text(
                    trackLabel.isNotEmpty ? '$baseTs — $trackLabel' : baseTs,
                  ),
                  subtitle: Text('${m.status} ${m.userNote}'.trim()),
                  trailing: widget.ctrl.engineOnline &&
                          (m.status == 'PENDING' || m.status == 'UNIDENTIFIED' || m.status == 'AI_QUEUED')
                      ? TextButton(
                          onPressed: () async {
                            await widget.ctrl.engine.resolveMark(m.markId);
                            await widget.ctrl.refreshFromEngine();
                            setState(() {});
                          },
                          child: const Text('Identify'),
                        )
                      : (m.status == 'CONFIRMED' || m.status == 'MASHUP_CONFIRMED'
                          ? const Icon(Icons.check_circle, color: Colors.green)
                          : null),
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
