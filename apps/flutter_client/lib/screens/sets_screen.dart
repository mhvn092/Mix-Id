import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../models/mix_models.dart';
import '../state/app_controller.dart';
import 'set_detail_screen.dart';

class SetsScreen extends StatefulWidget {
  final AppController ctrl;
  const SetsScreen({super.key, required this.ctrl});

  @override
  State<SetsScreen> createState() => _SetsScreenState();
}

class _SetsScreenState extends State<SetsScreen> {
  String _search = '';
  String _verdictFilter = '';

  Future<void> _showAddSetDialog() async {
    final titleCtrl = TextEditingController();
    final urlCtrl = TextEditingController();
    String? pickedPath;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Add Set'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: titleCtrl,
                decoration: const InputDecoration(labelText: 'Set Title'),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: urlCtrl,
                decoration: const InputDecoration(labelText: 'YouTube / SoundCloud URL (optional)'),
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: () async {
                  final res = await FilePicker.platform.pickFiles(type: FileType.media);
                  if (res != null && res.files.single.path != null) {
                    setDialogState(() {
                      pickedPath = res.files.single.path;
                      if (titleCtrl.text.trim().isEmpty) {
                        titleCtrl.text = res.files.single.name;
                      }
                    });
                  }
                },
                icon: const Icon(Icons.video_file_outlined),
                label: Text(pickedPath == null ? 'Pick Local Media File' : pickedPath!),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
          ],
        ),
      ),
    );

    if (confirmed == true && titleCtrl.text.trim().isNotEmpty) {
      final created = await widget.ctrl.addSet(
        titleCtrl.text.trim(),
        sourceUrl: urlCtrl.text.trim(),
        localPath: pickedPath,
      );
      if (mounted) {
        Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => SetDetailScreen(ctrl: widget.ctrl, setItem: created)),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final sets = widget.ctrl.sets.where((s) {
      final matchesVerdict = _verdictFilter.isEmpty || s.verdict == _verdictFilter;
      final q = _search.toLowerCase();
      final matchesSearch = q.isEmpty ||
          s.title.toLowerCase().contains(q) ||
          s.localRelPath.toLowerCase().contains(q);
      return matchesVerdict && matchesSearch;
    }).toList();

    return Scaffold(
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    decoration: const InputDecoration(
                      prefixIcon: Icon(Icons.search),
                      hintText: 'Search sets or files...',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                    onChanged: (v) => setState(() => _search = v),
                  ),
                ),
                const SizedBox(width: 8),
                DropdownButton<String>(
                  value: _verdictFilter,
                  items: const [
                    DropdownMenuItem(value: '', child: Text('All')),
                    DropdownMenuItem(value: 'INCOMPLETE', child: Text('Incomplete')),
                    DropdownMenuItem(value: 'LISTENING', child: Text('Listening')),
                    DropdownMenuItem(value: 'AMAZING', child: Text('Amazing')),
                    DropdownMenuItem(value: 'KEEP', child: Text('Keep')),
                    DropdownMenuItem(value: 'ARCHIVED', child: Text('Archive')),
                    DropdownMenuItem(value: 'DELETE', child: Text('Delete')),
                  ],
                  onChanged: (v) => setState(() => _verdictFilter = v ?? ''),
                ),
                if (widget.ctrl.engineOnline)
                  IconButton(
                    tooltip: 'Scan Watch Roots',
                    onPressed: () async {
                      await widget.ctrl.engine.scanWatchRoots();
                      await widget.ctrl.refreshFromEngine();
                    },
                    icon: const Icon(Icons.folder_copy_outlined),
                  ),
              ],
            ),
          ),
          Expanded(
            child: ListView.separated(
              itemCount: sets.length,
              separatorBuilder: (_, __) => const Divider(height: 1),
              itemBuilder: (ctx, i) {
                final s = sets[i];
                return ListTile(
                  title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis),
                  subtitle: Text(
                    s.localRelPath.isNotEmpty
                        ? s.localRelPath
                        : (s.sourceUrl.isNotEmpty ? s.sourceUrl : 'No local file linked'),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  trailing: Chip(label: Text(s.verdict)),
                  onTap: () => Navigator.push(
                    ctx,
                    MaterialPageRoute(
                      builder: (_) => SetDetailScreen(ctrl: widget.ctrl, setItem: s),
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _showAddSetDialog,
        icon: const Icon(Icons.add),
        label: const Text('Add Set'),
      ),
    );
  }
}
