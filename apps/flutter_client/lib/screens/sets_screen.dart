import 'dart:async';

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
  String _subtab = 'all';
  bool _batchRunning = false;
  int _batchCompleted = 0;
  int _batchTotal = 0;
  String _batchCurrentTitle = '';
  String _batchLogs = '';
  Timer? _batchTimer;

  @override
  void initState() {
    super.initState();
    if (widget.ctrl.engineOnline) {
      unawaited(_syncBatchStatus());
    }
  }

  @override
  void dispose() {
    _batchTimer?.cancel();
    super.dispose();
  }

  Future<void> _syncBatchStatus() async {
    try {
      final res = await widget.ctrl.engine.getBatchIdentifyStatus();
      final running = res['running'] == true;
      final completed = (res['completed_sets'] as num?)?.toInt() ?? 0;
      final total = (res['total_sets'] as num?)?.toInt() ?? 0;
      final current = (res['current_set_title'] ?? '').toString();
      final logs = (res['logs'] ?? '').toString().trim();
      final prevCompleted = _batchCompleted;
      if (!mounted) return;
      setState(() {
        _batchRunning = running;
        _batchCompleted = completed;
        _batchTotal = total;
        _batchCurrentTitle = current;
        if (logs.isNotEmpty) _batchLogs = logs;
      });
      if (completed > prevCompleted) {
        await widget.ctrl.refreshFromEngine();
      }
      if (running && _batchTimer == null) {
        _startBatchPolling();
      } else if (!running && _batchTimer != null) {
        _batchTimer?.cancel();
        _batchTimer = null;
        await widget.ctrl.refreshFromEngine();
      }
    } catch (_) {
      _batchTimer?.cancel();
      _batchTimer = null;
      if (mounted) setState(() => _batchRunning = false);
    }
  }

  void _startBatchPolling() {
    _batchTimer?.cancel();
    _batchTimer = Timer.periodic(const Duration(milliseconds: 1500), (_) {
      if (mounted) unawaited(_syncBatchStatus());
    });
  }

  Future<void> _startIdentifyFiltered(List<EnrichedSetRow> targetRows) async {
    final ids = targetRows
        .where((r) => r.pendingCount > 0)
        .map((r) => r.set.setId)
        .toList();
    if (ids.isEmpty) return;
    try {
      final res = await widget.ctrl.engine.startBatchIdentify(ids);
      final running = res['running'] == true;
      if (!mounted) return;
      setState(() {
        _batchRunning = running;
        _batchCompleted = (res['completed_sets'] as num?)?.toInt() ?? 0;
        _batchTotal = (res['total_sets'] as num?)?.toInt() ?? ids.length;
        _batchCurrentTitle = (res['current_set_title'] ?? '').toString();
        _batchLogs = (res['logs'] ?? '').toString().trim();
      });
      if (running) _startBatchPolling();
    } catch (e) {
      widget.ctrl.reportError('Batch identify failed: $e');
    }
  }

  Future<void> _showFolderImporterDialog() async {
    if (!widget.ctrl.engineOnline) {
      widget.ctrl.reportError('Start the local engine (`mix-id serve`) to browse & import folders.');
      return;
    }
    final defaultRoot = widget.ctrl.settings.watchRoots.isNotEmpty
        ? widget.ctrl.settings.watchRoots.first
        : '/mnt/ssd/Mixes';
    final folderCtrl = TextEditingController(text: defaultRoot);
    List<FolderPreviewItem> items = [];
    bool loading = false;
    String dialogErr = '';

    Future<void> loadPreview(StateSetter setDialogState) async {
      setDialogState(() {
        loading = true;
        dialogErr = '';
      });
      try {
        items = await widget.ctrl.engine.previewFolder(folderCtrl.text.trim());
      } catch (e) {
        dialogErr = '$e';
      } finally {
        setDialogState(() => loading = false);
      }
    }

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          if (items.isEmpty && !loading && dialogErr.isEmpty) {
            Future.microtask(() => loadPreview(setDialogState));
          }
          final selectedCount = items.where((i) => i.selected).length;
          return AlertDialog(
            title: const Text('Selective Folder Importer'),
            content: SizedBox(
              width: 640,
              height: 440,
              child: Column(
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: folderCtrl,
                          decoration: const InputDecoration(
                            labelText: 'Folder Path',
                            border: OutlineInputBorder(),
                            isDense: true,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      OutlinedButton(
                        onPressed: () async {
                          final pickedDir = await FilePicker.platform.getDirectoryPath();
                          if (pickedDir != null) {
                            folderCtrl.text = pickedDir;
                            await loadPreview(setDialogState);
                          }
                        },
                        child: const Text('Browse'),
                      ),
                      const SizedBox(width: 8),
                      FilledButton.tonal(
                        onPressed: () => loadPreview(setDialogState),
                        child: const Text('Preview'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      TextButton(
                        onPressed: () => setDialogState(() {
                          for (final it in items) {
                            it.selected = !it.alreadyImported;
                          }
                        }),
                        child: const Text('Select All New'),
                      ),
                      TextButton(
                        onPressed: () => setDialogState(() {
                          for (final it in items) {
                            it.selected = false;
                          }
                        }),
                        child: const Text('Clear'),
                      ),
                      const Spacer(),
                      Text('${items.length} files • $selectedCount selected'),
                    ],
                  ),
                  if (dialogErr.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Text(dialogErr, style: const TextStyle(color: Colors.redAccent)),
                    ),
                  Expanded(
                    child: loading
                        ? const Center(child: CircularProgressIndicator())
                        : ListView.builder(
                            itemCount: items.length,
                            itemBuilder: (c, idx) {
                              final it = items[idx];
                              return CheckboxListTile(
                                value: it.selected,
                                onChanged: (v) => setDialogState(() => it.selected = v ?? false),
                                title: Text(it.relPath, maxLines: 1, overflow: TextOverflow.ellipsis),
                                subtitle: Text('${it.sizeMb} MB${it.inFavs ? " • Favs/" : ""}'),
                                secondary: Chip(label: Text(it.alreadyImported ? 'Imported' : 'New')),
                              );
                            },
                          ),
                  ),
                ],
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
              FilledButton(
                onPressed: selectedCount == 0
                    ? null
                    : () async {
                        final paths = items.where((i) => i.selected).map((i) => i.path).toList();
                        try {
                          final res = await widget.ctrl.engine.importSelectedFiles(
                            folderCtrl.text.trim(),
                            paths,
                          );
                          await widget.ctrl.refreshFromEngine();
                          if (ctx.mounted) Navigator.pop(ctx);
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(
                                content: Text(
                                  'Imported ${res['created_sets']} new, ${res['linked_existing']} linked.',
                                ),
                              ),
                            );
                          }
                        } catch (e) {
                          setDialogState(() => dialogErr = '$e');
                        }
                      },
                child: Text('Import Selected ($selectedCount)'),
              ),
            ],
          );
        },
      ),
    );
  }

  Future<void> _showAddSetDialog() async {
    final titleCtrl = TextEditingController();
    final urlCtrl = TextEditingController();
    String? pickedPath;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Add Set / File / URL'),
          content: SizedBox(
            width: 460,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: titleCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Set Title (auto-filled for files/URLs if blank)',
                  ),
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
                  label: Text(
                    pickedPath == null ? 'Pick Local Audio/Video File' : pickedPath!,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
          ],
        ),
      ),
    );

    if (confirmed == true &&
        (titleCtrl.text.trim().isNotEmpty || urlCtrl.text.trim().isNotEmpty || pickedPath != null)) {
      try {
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
      } catch (e) {
        widget.ctrl.reportError('Add Set failed: $e');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = widget.ctrl.enrichedSets;
    bool isActive(EnrichedSetRow r) =>
        r.set.verdict != 'ARCHIVED' && r.set.verdict != 'DELETED';
    bool isIded(EnrichedSetRow r) =>
        isActive(r) &&
        !r.set.hideIded &&
        (r.set.manualDone || (r.marksCount > 0 && r.confirmedCount == r.marksCount));
    bool isFavsDownloaded(EnrichedSetRow r) =>
        isActive(r) &&
        !r.set.hideFavsDownloaded &&
        (r.set.manualDone || (r.favsCount > 0 && r.undownloadedCount == 0));
    bool isIdedAndDownloaded(EnrichedSetRow r) =>
        isIded(r) && isFavsDownloaded(r);

    final counts = <String, int>{
      'unlistened': rows.where((r) => r.subtabCategory == 'unlistened').length,
      'in_progress': rows.where((r) => r.subtabCategory == 'in_progress').length,
      'listened': rows.where((r) => r.subtabCategory == 'listened').length,
      'ided': rows.where(isIded).length,
      'favs_downloaded': rows.where(isFavsDownloaded).length,
      'ready': rows.where(isIdedAndDownloaded).length,
      'archive': rows.where((r) => r.subtabCategory == 'archive').length,
      'all': rows.length,
    };

    final filtered = rows.where((r) {
      if (_subtab == 'ided') {
        if (!isIded(r)) return false;
      } else if (_subtab == 'favs_downloaded') {
        if (!isFavsDownloaded(r)) return false;
      } else if (_subtab == 'ready') {
        if (!isIdedAndDownloaded(r)) return false;
      } else if (_subtab != 'all' && r.subtabCategory != _subtab) {
        return false;
      }
      final q = _search.toLowerCase();
      if (q.isEmpty) return true;
      return r.set.title.toLowerCase().contains(q) ||
          r.set.localRelPath.toLowerCase().contains(q);
    }).toList();

    final filteredPendingSets = filtered.where((r) => r.pendingCount > 0).length;

    return Scaffold(
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 12, 12, 6),
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 340,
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
                if (widget.ctrl.engineOnline && filteredPendingSets > 0)
                  FilledButton.icon(
                    onPressed: _batchRunning ? null : () => _startIdentifyFiltered(filtered),
                    icon: _batchRunning
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.auto_awesome),
                    label: Text(
                      _batchRunning
                          ? 'Batch ($_batchCompleted/$_batchTotal)'
                          : 'Identify Filtered ($filteredPendingSets)',
                    ),
                  ),
                OutlinedButton.icon(
                  onPressed: _showFolderImporterDialog,
                  icon: const Icon(Icons.folder_open),
                  label: const Text('Import Folder'),
                ),
                FilledButton.tonalIcon(
                  onPressed: _showAddSetDialog,
                  icon: const Icon(Icons.add),
                  label: const Text('Add File / URL'),
                ),
              ],
            ),
          ),
          if (_batchLogs.isNotEmpty || _batchRunning)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.fromLTRB(12, 0, 12, 6),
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
                      Text(
                        _batchRunning
                            ? 'IDENTIFYING FILTERED ($_batchCompleted/$_batchTotal) • $_batchCurrentTitle'
                            : 'BATCH IDENTIFY COMPLETE ($_batchCompleted/$_batchTotal)',
                        style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold),
                      ),
                      const Spacer(),
                      if (_batchRunning)
                        TextButton(
                          onPressed: () async {
                            await widget.ctrl.engine.stopBatchIdentify();
                            await _syncBatchStatus();
                          },
                          child: const Text('Stop'),
                        )
                      else
                        TextButton(
                          onPressed: () => setState(() => _batchLogs = ''),
                          child: const Text('Clear'),
                        ),
                    ],
                  ),
                  if (_batchLogs.isNotEmpty)
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxHeight: 110),
                      child: SingleChildScrollView(
                        child: SelectableText(
                          _batchLogs,
                          style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            child: Row(
              children: [
                for (final entry in const [
                  ('all', 'All'),
                  ('unlistened', 'Unlistened'),
                  ('in_progress', 'In Progress'),
                  ('listened', 'Listened / Active'),
                  ('ided', 'IDed'),
                  ('favs_downloaded', 'Favs Downloaded'),
                  ('ready', 'IDed & Downloaded'),
                  ('archive', 'Archive'),
                ]) ...[
                  ChoiceChip(
                    label: Text('${entry.$2} (${counts[entry.$1] ?? 0})'),
                    selected: _subtab == entry.$1,
                    onSelected: (_) => setState(() => _subtab = entry.$1),
                  ),
                  const SizedBox(width: 8),
                ],
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            child: filtered.isEmpty
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          widget.ctrl.engineOnline
                              ? 'No sets match this filter.'
                              : 'Offline and no local sets cached yet.',
                          style: const TextStyle(fontSize: 15),
                        ),
                        const SizedBox(height: 12),
                        Wrap(
                          spacing: 8,
                          children: [
                            if (!widget.ctrl.engineOnline)
                              FilledButton.icon(
                                onPressed: widget.ctrl.refreshFromEngine,
                                icon: const Icon(Icons.refresh),
                                label: const Text('Reconnect Engine'),
                              ),
                            OutlinedButton.icon(
                              onPressed: _showFolderImporterDialog,
                              icon: const Icon(Icons.folder_open),
                              label: const Text('Import Folder'),
                            ),
                            OutlinedButton.icon(
                              onPressed: _showAddSetDialog,
                              icon: const Icon(Icons.add),
                              label: const Text('Add File / URL'),
                            ),
                          ],
                        ),
                      ],
                    ),
                  )
                : ListView.separated(
                    itemCount: filtered.length,
                    separatorBuilder: (_, __) => const Divider(height: 1),
                    itemBuilder: (ctx, i) {
                      final r = filtered[i];
                      final s = r.set;
                      final metaParts = <String>[
                        s.localRelPath.isNotEmpty
                            ? s.localRelPath
                            : (s.sourceUrl.isNotEmpty ? s.sourceUrl : 'Doc entry (no local file)'),
                        if (r.marksCount > 0) '${r.confirmedCount}/${r.marksCount} marks done',
                        if (r.marksCount > 0 && r.undownloadedCount > 0) '${r.undownloadedCount} fav(s) to download',
                        if (r.cuesCount > 0) '${r.cuesCount} cues',
                        if (r.readyToArchive) 'Ready for Archive',
                      ];
                      final allIded = !s.hideIded &&
                          (s.manualDone || (r.marksCount > 0 && r.confirmedCount == r.marksCount));
                      final favsDone = !s.hideFavsDownloaded &&
                          (s.manualDone || (r.favsCount > 0 && r.undownloadedCount == 0));
                      return ListTile(
                        title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis),
                        subtitle: Text(
                          metaParts.join(' • '),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        trailing: Wrap(
                          spacing: 6,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            if (allIded)
                              Chip(
                                label: const Text('IDed'),
                                backgroundColor: const Color(0xFF1B3B2B),
                                side: BorderSide.none,
                                deleteIcon: const Icon(Icons.close, size: 15),
                                deleteButtonTooltipMessage: 'Remove IDed tag',
                                onDeleted: widget.ctrl.engineOnline
                                    ? () async {
                                        try {
                                          await widget.ctrl.engine.updateSetFlags(
                                            s.setId,
                                            hideIded: true,
                                            manualDone: false,
                                          );
                                          await widget.ctrl.refreshFromEngine();
                                        } catch (e) {
                                          widget.ctrl.reportError('Remove IDed tag failed: $e');
                                        }
                                      }
                                    : null,
                              ),
                            if (favsDone)
                              Chip(
                                label: const Text('Favs Downloaded'),
                                backgroundColor: const Color(0xFF19354F),
                                side: BorderSide.none,
                                deleteIcon: const Icon(Icons.close, size: 15),
                                deleteButtonTooltipMessage: 'Remove Favs Downloaded tag',
                                onDeleted: widget.ctrl.engineOnline
                                    ? () async {
                                        try {
                                          await widget.ctrl.engine.updateSetFlags(
                                            s.setId,
                                            hideFavsDownloaded: true,
                                            manualDone: false,
                                          );
                                          await widget.ctrl.refreshFromEngine();
                                        } catch (e) {
                                          widget.ctrl.reportError('Remove tag failed: $e');
                                        }
                                      }
                                    : null,
                              ),
                            if ((r.readyToArchive || allIded) &&
                                s.verdict != 'ARCHIVED' &&
                                widget.ctrl.engineOnline)
                              FilledButton.tonal(
                                onPressed: () async {
                                  try {
                                    await widget.ctrl.engine.updateSetVerdict(s.setId, 'ARCHIVED');
                                    await widget.ctrl.refreshFromEngine();
                                    if (ctx.mounted) {
                                      ScaffoldMessenger.of(ctx).showSnackBar(
                                        SnackBar(content: Text('Closed & archived "${s.title}"')),
                                      );
                                    }
                                  } catch (e) {
                                    widget.ctrl.reportError('Close set failed: $e');
                                  }
                                },
                                child: Text(r.readyToArchive ? 'Close Set' : 'Archive'),
                              ),
                            Chip(label: Text(s.verdict)),
                            if (widget.ctrl.engineOnline)
                              PopupMenuButton<String>(
                                tooltip: 'Set completion actions',
                                onSelected: (action) async {
                                  try {
                                    if (action == 'toggle_manual_done') {
                                      await widget.ctrl.engine.setManualDone(s.setId, !s.manualDone);
                                    } else if (action == 'hide_ided') {
                                      await widget.ctrl.engine.updateSetFlags(
                                        s.setId,
                                        hideIded: !s.hideIded,
                                      );
                                    } else if (action == 'hide_favs_dl') {
                                      await widget.ctrl.engine.updateSetFlags(
                                        s.setId,
                                        hideFavsDownloaded: !s.hideFavsDownloaded,
                                      );
                                    } else if (action == 'restore_tags') {
                                      await widget.ctrl.engine.updateSetFlags(
                                        s.setId,
                                        hideIded: false,
                                        hideFavsDownloaded: false,
                                      );
                                    } else if (action == 'archive') {
                                      await widget.ctrl.engine.updateSetVerdict(s.setId, 'ARCHIVED');
                                    }
                                    await widget.ctrl.refreshFromEngine();
                                  } catch (e) {
                                    widget.ctrl.reportError('Set update failed: $e');
                                  }
                                },
                                itemBuilder: (_) => [
                                  PopupMenuItem(
                                    value: 'toggle_manual_done',
                                    child: Text(
                                      s.manualDone
                                          ? 'Clear Manual IDed & Downloaded'
                                          : 'Mark IDed & Downloaded',
                                    ),
                                  ),
                                  if (allIded || s.hideIded)
                                    PopupMenuItem(
                                      value: 'hide_ided',
                                      child: Text(s.hideIded ? 'Restore IDed Tag' : 'Remove IDed Tag'),
                                    ),
                                  if (favsDone || s.hideFavsDownloaded)
                                    PopupMenuItem(
                                      value: 'hide_favs_dl',
                                      child: Text(
                                        s.hideFavsDownloaded
                                            ? 'Restore Favs Downloaded Tag'
                                            : 'Remove Favs Downloaded Tag',
                                      ),
                                    ),
                                  if (s.hideIded || s.hideFavsDownloaded)
                                    const PopupMenuItem(
                                      value: 'restore_tags',
                                      child: Text('Restore All Hidden Tags'),
                                    ),
                                  if (s.verdict != 'ARCHIVED')
                                    const PopupMenuItem(
                                      value: 'archive',
                                      child: Text('Close & Archive Set'),
                                    ),
                                ],
                              ),
                          ],
                        ),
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
        label: const Text('Add Set / File'),
      ),
    );
  }
}
