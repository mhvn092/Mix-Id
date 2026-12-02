import 'package:flutter/material.dart';

import '../models/mix_models.dart';
import '../services/preview_player.dart';
import '../state/app_controller.dart';

class SetDetailScreen extends StatefulWidget {
  final AppController ctrl;
  final MixSet setItem;
  const SetDetailScreen({super.key, required this.ctrl, required this.setItem});

  @override
  State<SetDetailScreen> createState() => _SetDetailScreenState();
}

class _SetDetailScreenState extends State<SetDetailScreen> {
  final _scrollCtrl = ScrollController();
  final _tsCtrl = TextEditingController();
  final _noteCtrl = TextEditingController();
  final _preview = PreviewPlayer();
  final _updatingMarks = <String>{};
  late MixSet _set;
  List<Mark> _marks = [];
  List<SetTracklistCue> _cues = [];
  bool _loading = false;
  bool _identifyingAll = false;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _set = widget.setItem;
    _marks = widget.ctrl.marks.where((m) => m.setId == _set.setId).toList()
      ..sort((a, b) => a.startSec.compareTo(b.startSec));
    _loadDetail(scrollToTop: true);
  }

  @override
  void dispose() {
    _scrollCtrl.dispose();
    _tsCtrl.dispose();
    _noteCtrl.dispose();
    _preview.dispose();
    super.dispose();
  }

  Future<void> _playMark(Mark mark, Track? track) async {
    try {
      if (_preview.value == mark.markId) {
        await _preview.stop();
      } else if (widget.ctrl.engineOnline) {
        await _preview.play(mark.markId, widget.ctrl.engine.markPreviewUrl(mark.markId));
      } else if (track != null && track.previewUrl.isNotEmpty) {
        await _preview.play(mark.markId, track.previewUrl);
      } else if (mark.snippetDriveId.isNotEmpty) {
        final auth = widget.ctrl.mobileAuth;
        final headers = await auth.getAuthHeaders();
        if (!mounted) return;
        await _preview.play(
          mark.markId,
          auth.driveSnippetDownloadUrl(mark.snippetDriveId),
          headers: headers,
        );
      }
    } catch (e) {
      if (mounted) setState(() => _error = 'Audio playback failed: $e');
    }
  }

  Future<void> _changeMark(Mark mark, Future<void> Function() action) async {
    if (!_updatingMarks.add(mark.markId)) return;
    setState(() => _error = '');
    try {
      await action();
      if (mounted) await _loadDetail();
    } catch (e) {
      if (mounted) setState(() => _error = 'Update failed: $e');
    } finally {
      if (mounted) setState(() => _updatingMarks.remove(mark.markId));
    }
  }

  Future<void> _changeRating(Mark mark, int rating) => _changeMark(mark, () async {
    final updated = await widget.ctrl.changeMarkRating(mark, rating);
    if (mounted && !widget.ctrl.engineOnline) {
      setState(() {
        _marks = [for (final m in _marks) m.markId == updated.markId ? updated : m];
      });
    }
  });

  Future<void> _queueMark(Mark mark, Track? track, List<Candidate> candidates) async {
    if (track != null) {
      await _changeMark(mark, () async {
        await widget.ctrl.engine.updateTrackState(track.trackId, 'QUEUED');
        await widget.ctrl.refreshFromEngine();
      });
      return;
    }
    final picked = await showDialog<Candidate>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Confirm and queue a match'),
        children: [
          for (final candidate in candidates)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, candidate),
              child: Text('${candidate.artist} - ${candidate.title}'
                  '${candidate.mixName.isEmpty ? "" : " (${candidate.mixName})"}'),
            ),
        ],
      ),
    );
    if (!mounted || picked == null) return;
    await _changeMark(mark, () async {
      await widget.ctrl.engine.confirmMark(
        mark.markId,
        artist: picked.artist,
        title: picked.title,
        mixName: picked.mixName,
        trackKind: picked.trackKind,
        queueDownload: true,
      );
      await widget.ctrl.refreshFromEngine();
    });
  }

  Future<void> _loadDetail({bool scrollToTop = false}) async {
    if (!widget.ctrl.engineOnline) return;
    setState(() => _loading = true);
    try {
      final detail = await widget.ctrl.engine.getSetDetail(_set.setId);
      if (!mounted) return;
      setState(() {
        _set = detail.set;
        _marks = detail.marks;
        _cues = detail.tracklist;
      });
      if (scrollToTop && _scrollCtrl.hasClients) {
        _scrollCtrl.jumpTo(0);
      }
    } catch (e) {
      if (mounted) setState(() => _error = 'Load set failed: $e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _logRating(int rating) async {
    final raw = _tsCtrl.text.trim().isEmpty ? '0:00' : _tsCtrl.text.trim();
    final sec = parseTimestampToSeconds(raw);
    try {
      final created = await widget.ctrl.addTimestampMark(
        setId: _set.setId,
        startSec: sec,
        rawLabel: raw,
        rating: rating,
        note: _noteCtrl.text.trim(),
      );
      _tsCtrl.clear();
      _noteCtrl.clear();
      if (!widget.ctrl.engineOnline) {
        setState(() => _marks = [created, ..._marks]);
      } else {
        await _loadDetail();
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Logged $raw (${rating == 0 ? "OK" : "★" * rating})')),
        );
      }
    } catch (e) {
      setState(() => _error = 'Log timestamp failed: $e');
    }
  }

  Future<void> _changeVerdict(String verdict, {bool trashFile = false}) async {
    try {
      setState(() => _error = '');
      if (widget.ctrl.engineOnline) {
        final updated = await widget.ctrl.engine.updateSetVerdict(
          _set.setId,
          verdict,
          trashFile: trashFile,
        );
        _set = updated;
        await widget.ctrl.refreshFromEngine();
      }
      if (mounted) {
        setState(() {});
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Updated verdict -> $verdict')),
        );
      }
    } catch (e) {
      setState(() => _error = 'Blocked: $e');
    }
  }

  Future<void> _toggleManualDone(bool value) async {
    if (!widget.ctrl.engineOnline) return;
    try {
      setState(() => _error = '');
      final updated = await widget.ctrl.engine.setManualDone(_set.setId, value);
      _set = updated;
      await widget.ctrl.refreshFromEngine();
      if (mounted) {
        setState(() {});
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              value
                  ? 'Marked "${_set.title}" as IDed & Downloaded'
                  : 'Cleared manual IDed & Downloaded override',
            ),
          ),
        );
      }
    } catch (e) {
      setState(() => _error = 'Update failed: $e');
    }
  }

  Future<void> _extractTracklist() async {
    setState(() {
      _error = '';
      _loading = true;
    });
    try {
      final res = await widget.ctrl.engine.extractSetTracklist(_set.setId);
      await widget.ctrl.refreshFromEngine();
      await _loadDetail();
      final cuesFound = (res['cues_found'] as num?)?.toInt() ?? 0;
      final matched = (res['marks_matched'] as num?)?.toInt() ?? 0;
      final ytErr = (res['youtube_error'] ?? '').toString();
      if (cuesFound > 0) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Extracted $cuesFound cue(s), matched $matched mark(s)!')),
          );
        }
      } else {
        setState(() {
          _error = ytErr.isNotEmpty
              ? ytErr
              : 'No online tracklist found on YouTube / mixes.wiki / setlist.fm. Use Identify All to fingerprint audio.';
        });
      }
    } catch (e) {
      setState(() => _error = 'Extract failed: $e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _identifyAll() async {
    setState(() {
      _error = '';
      _identifyingAll = true;
    });
    try {
      final res = await widget.ctrl.engine.resolveAllForSet(_set.setId);
      await widget.ctrl.refreshFromEngine();
      await _loadDetail();
      final errs = (res['errors'] as List?)?.map((e) => e.toString()).toList() ?? const [];
      if (errs.isNotEmpty) {
        setState(() => _error = errs.join(' | '));
      } else if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Identify All done: ${res['needs_review'] ?? 0} ready for A/B review, ${res['ai_queued'] ?? 0} queued for AI.',
            ),
          ),
        );
      }
    } catch (e) {
      setState(() => _error = 'Identify All failed: $e');
    } finally {
      if (mounted) setState(() => _identifyingAll = false);
    }
  }

  Future<void> _queueCueTrack(SetTracklistCue cue, {required bool confirm}) async {
    try {
      final tsSec = cue.cueStartSec ?? 0;
      final tsText = cue.cueStartSec != null ? formatSeconds(tsSec) : '#${cue.cueIndex + 1}';
      final m = await widget.ctrl.addTimestampMark(
        setId: _set.setId,
        startSec: tsSec,
        rawLabel: tsText,
        rating: confirm ? 0 : 2,
        note: cue.rawEntry,
      );
      if (confirm && cue.parsedArtist.isNotEmpty && cue.parsedTitle.isNotEmpty) {
        await widget.ctrl.engine.confirmMark(
          m.markId,
          artist: cue.parsedArtist,
          title: cue.parsedTitle,
          cueIndex: cue.cueIndex,
          queueDownload: true,
        );
      }
      await widget.ctrl.refreshFromEngine();
      await _loadDetail();
    } catch (e) {
      setState(() => _error = 'Cue action failed: $e');
    }
  }

  Future<void> _editMarkTrack(Mark mark, Track? track) async {
    final c0 = mark.candidates.isNotEmpty ? mark.candidates.first : null;
    final artistCtrl = TextEditingController(
      text: track?.canonicalArtist ?? c0?.artist ?? '',
    );
    final titleCtrl = TextEditingController(
      text: track?.canonicalTitle ?? c0?.title ?? '',
    );
    final mixCtrl = TextEditingController(
      text: track?.mixOrVersion ?? c0?.mixName ?? '',
    );
    var kind = track?.trackKind ?? c0?.trackKind ?? 'RELEASED';
    final ts = mark.rawLabel.isNotEmpty ? mark.rawLabel : formatSeconds(mark.startSec);
    final action = await showDialog<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text('Mark / Edit Track at $ts'),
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
            OutlinedButton(onPressed: () => Navigator.of(ctx).pop('confirm'), child: const Text('Confirm')),
            if (kind != 'UNRELEASED_ID')
              FilledButton(onPressed: () => Navigator.of(ctx).pop('queue'), child: const Text('Confirm & Queue')),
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
    if (action == null || title.isEmpty) return;
    await _changeMark(mark, () async {
      await widget.ctrl.engine.confirmMark(
        mark.markId,
        artist: artist.isNotEmpty ? artist : 'Unknown',
        title: title,
        mixName: mix,
        trackKind: kind,
        queueDownload: action == 'queue',
      );
      await widget.ctrl.refreshFromEngine();
    });
  }

  Future<void> _pickCueForMark(Mark m) async {
    if (_cues.isEmpty) return;
    final ts = m.rawLabel.isNotEmpty ? m.rawLabel : formatSeconds(m.startSec);
    var query = '';
    final picked = await showDialog<SetTracklistCue>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final q = query.trim().toLowerCase();
          final filtered = _cues.where((c) {
            if (q.isEmpty) return true;
            return c.rawEntry.toLowerCase().contains(q) ||
                c.parsedArtist.toLowerCase().contains(q) ||
                c.parsedTitle.toLowerCase().contains(q);
          }).toList()
            ..sort((a, b) {
              final da = a.cueStartSec == null ? 999999 : (a.cueStartSec! - m.startSec).abs();
              final db = b.cueStartSec == null ? 999999 : (b.cueStartSec! - m.startSec).abs();
              final aNear = da <= 90 ? 0 : 1;
              final bNear = db <= 90 ? 0 : 1;
              if (aNear != bNear) return aNear.compareTo(bNear);
              return a.cueIndex.compareTo(b.cueIndex);
            });
          return AlertDialog(
            title: Text('Pick Cue ID for $ts'),
            content: SizedBox(
              width: 520,
              height: 420,
              child: Column(
                children: [
                  TextField(
                    autofocus: true,
                    decoration: const InputDecoration(
                      hintText: 'Filter cues by artist, title, or timestamp...',
                      prefixIcon: Icon(Icons.search),
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                    onChanged: (v) => setDialogState(() => query = v),
                  ),
                  const SizedBox(height: 8),
                  Expanded(
                    child: ListView.separated(
                      itemCount: filtered.length,
                      separatorBuilder: (_, __) => const Divider(height: 1),
                      itemBuilder: (_, i) {
                        final cue = filtered[i];
                        final cueTs = cue.cueStartSec != null
                            ? formatSeconds(cue.cueStartSec!)
                            : '#${cue.cueIndex + 1}';
                        final label = (cue.parsedArtist.isNotEmpty && cue.parsedTitle.isNotEmpty)
                            ? '${cue.parsedArtist} - ${cue.parsedTitle}'
                            : cue.rawEntry;
                        final isNear = cue.cueStartSec != null &&
                            (cue.cueStartSec! - m.startSec).abs() <= 90;
                        return ListTile(
                          dense: true,
                          title: Text('$cueTs — $label'),
                          trailing: isNear
                              ? const Chip(label: Text('Near'), visualDensity: VisualDensity.compact)
                              : null,
                          onTap: () => Navigator.of(ctx).pop(cue),
                        );
                      },
                    ),
                  ),
                ],
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: const Text('Cancel'),
              ),
            ],
          );
        },
      ),
    );
    if (picked == null) return;
    var artist = picked.parsedArtist.trim();
    var title = picked.parsedTitle.trim();
    if (artist.isEmpty || title.isEmpty) {
      final parts = picked.rawEntry.split(' - ');
      if (parts.length >= 2) {
        artist = parts.first.trim();
        title = parts.sublist(1).join(' - ').trim();
      } else {
        artist = 'Unknown';
        title = picked.rawEntry.trim();
      }
    }
    try {
      await widget.ctrl.engine.confirmMark(
        m.markId, artist: artist, title: title, cueIndex: picked.cueIndex,
      );
      await widget.ctrl.refreshFromEngine();
      await _loadDetail();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Confirmed $ts as $artist - $title')),
        );
      }
    } catch (e) {
      setState(() => _error = 'Assign cue failed: $e');
    }
  }

  Widget _markTile(Mark mark) {
    final ctrl = widget.ctrl;
    final track = mark.confirmedTrack ??
        ctrl.tracks.where((t) => t.trackId == mark.confirmedTrackId).firstOrNull;
    final candidate = mark.candidates.firstOrNull;
    final identified = mark.status == 'CONFIRMED' || mark.status == 'MASHUP_CONFIRMED';
    final trackLabel = track != null
        ? '${track.canonicalArtist} - ${track.canonicalTitle}'
            '${track.mixOrVersion.isEmpty ? "" : " (${track.mixOrVersion})"}'
        : (candidate == null ? '' : '${candidate.artist} - ${candidate.title}');
    final ts = mark.rawLabel.isNotEmpty ? mark.rawLabel : formatSeconds(mark.startSec);
    final busy = _updatingMarks.contains(mark.markId);
    final queueable = mark.candidates
        .where((c) => isDownloadableTrackKind(c.trackKind) && c.title.trim().isNotEmpty)
        .toList();
    final canQueue = ctrl.engineOnline &&
        (track?.canQueue ?? (mark.status != 'UNRELEASED_ID' && queueable.isNotEmpty));
    return ListTile(
      leading: ValueListenableBuilder(
        valueListenable: _preview,
        builder: (context, playing, _) => IconButton(
          tooltip: playing == mark.markId
              ? 'Stop preview'
              : identified ? 'Play track preview' : 'Play mix clip',
          icon: Icon(playing == mark.markId ? Icons.stop : Icons.play_arrow),
          onPressed: ctrl.engineOnline ||
                  (track?.previewUrl.isNotEmpty ?? false) ||
                  mark.snippetDriveId.isNotEmpty
              ? () => _playMark(mark, track)
              : null,
        ),
      ),
      title: Text(trackLabel.isEmpty ? ts : '$ts — $trackLabel'),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text([
            mark.status,
            if (track != null) track.downloadState,
            if (mark.userNote.isNotEmpty) mark.userNote,
          ].join(' • ')),
          Wrap(
            spacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              PopupMenuButton<int>(
                tooltip: 'Change rating',
                enabled: !busy,
                initialValue: mark.rating,
                onSelected: (rating) => _changeRating(mark, rating),
                itemBuilder: (context) => [
                  for (var rating = 0; rating <= 3; rating++)
                    PopupMenuItem(value: rating, child: Text(rating == 0 ? 'OK' : '★' * rating)),
                ],
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 12),
                  child: Text(
                    mark.rating == 0 ? 'OK' : '★' * mark.rating,
                    style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                  ),
                ),
              ),
              if (canQueue)
                OutlinedButton(
                  onPressed: busy ? null : () => _queueMark(mark, track, queueable),
                  child: Text(track == null ? 'Confirm & queue' : 'Queue'),
                ),
              if (ctrl.engineOnline && mark.status != 'CONFIRMED')
                IconButton(
                  tooltip: 'Bypass cues -> Shazam audio',
                  icon: const Icon(Icons.graphic_eq),
                  onPressed: busy
                      ? null
                      : () => _changeMark(mark, () async {
                            final result = await ctrl.engine.resolveMark(mark.markId, shazamOnly: true);
                            await ctrl.refreshFromEngine();
                            final error = (result['error'] ?? '').toString();
                            if (error.isNotEmpty && mounted) {
                              setState(() => _error = error);
                            } else if (mounted) {
                              final cands = (result['candidates'] as List?)?.length ?? 0;
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(content: Text('Shazam found $cands match(es) — check A/B Review or row!')),
                              );
                            }
                          }),
                ),
              if (ctrl.engineOnline)
                IconButton(
                  tooltip: 'Mark / Edit track',
                  icon: const Icon(Icons.edit),
                  onPressed: busy ? null : () => _editMarkTrack(mark, track),
                ),
              if (_cues.isNotEmpty && ctrl.engineOnline)
                IconButton(
                  tooltip: 'Pick ID from cues',
                  icon: const Icon(Icons.playlist_add_check),
                  onPressed: busy ? null : () => _pickCueForMark(mark),
                ),
              if (ctrl.engineOnline && (mark.status == 'PENDING' || mark.status == 'UNIDENTIFIED'))
                OutlinedButton(
                  onPressed: busy ? null : () => _changeMark(mark, () async {
                    final result = await ctrl.engine.resolveMark(mark.markId);
                    await ctrl.refreshFromEngine();
                    final error = (result['error'] ?? '').toString();
                    if (error.isNotEmpty && mounted) setState(() => _error = error);
                  }),
                  child: const Text('Identify'),
                ),
            ],
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final pendingCount = _marks.where((m) => m.status == 'PENDING' || m.status == 'UNIDENTIFIED').length;

    return Scaffold(
      appBar: AppBar(
        title: Text(_set.title, overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(
            tooltip: 'Refresh Set',
            onPressed: _loading ? null : () => _loadDetail(scrollToTop: true),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: ListView(
        controller: _scrollCtrl,
        padding: const EdgeInsets.all(14),
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(_set.title, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                    const SizedBox(height: 2),
                    Text(
                      '${_set.localRelPath.isNotEmpty ? _set.localRelPath : (_set.sourceUrl.isNotEmpty ? _set.sourceUrl : "No local file")} • ${_cues.length} cue(s)',
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 13),
                    ),
                  ],
                ),
              ),
              Chip(label: Text(_set.verdict)),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final entry in const [
                ('AMAZING', 'Amazing -> Favs'),
                ('KEEP', 'Keep'),
                ('INCOMPLETE', 'Incomplete'),
                ('ARCHIVED', 'Archive Set'),
                ('DELETE', 'Delete (Safe Trash)'),
              ])
                ChoiceChip(
                  label: Text(entry.$2),
                  selected: _set.verdict == entry.$1,
                  onSelected: (_) => _changeVerdict(entry.$1, trashFile: entry.$1 == 'DELETE'),
                ),
              if (widget.ctrl.engineOnline)
                FilterChip(
                  label: const Text('Manual IDed & Downloaded'),
                  selected: _set.manualDone,
                  onSelected: _toggleManualDone,
                ),
              if (widget.ctrl.engineOnline && (_set.sourceUrl.isNotEmpty || _set.youtubeId.isNotEmpty))
                OutlinedButton.icon(
                  onPressed: _loading ? null : _extractTracklist,
                  icon: const Icon(Icons.playlist_add_check),
                  label: const Text('Extract YT / DB Cues'),
                ),
              if (widget.ctrl.engineOnline && pendingCount > 0)
                FilledButton.icon(
                  onPressed: _identifyingAll ? null : _identifyAll,
                  icon: _identifyingAll
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.auto_awesome),
                  label: Text(_identifyingAll ? 'Identifying...' : 'Identify All ($pendingCount)'),
                ),
            ],
          ),
          if (_error.isNotEmpty) ...[
            const SizedBox(height: 12),
            Card(
              color: Colors.red.shade900.withAlpha(110),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  children: [
                    const Icon(Icons.error_outline, color: Colors.redAccent),
                    const SizedBox(width: 8),
                    Expanded(child: Text(_error)),
                    TextButton(onPressed: () => setState(() => _error = ''), child: const Text('Dismiss')),
                  ],
                ),
              ),
            ),
          ],
          const SizedBox(height: 14),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('QUICK TIMESTAMP LOGGER', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  const SizedBox(height: 8),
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
                      Expanded(child: FilledButton.tonal(onPressed: () => _logRating(3), child: const Text('★★★'))),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          if (_marks.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Text('No timestamps logged yet.'),
            )
          else
            Card(
              child: Column(
                children: [
                  for (final m in _marks) ...[
                    _markTile(m),
                    const Divider(height: 1),
                  ],
                ],
              ),
            ),
          if (_cues.isNotEmpty) ...[
            const SizedBox(height: 14),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'EXTRACTED SET TRACKLIST (${_cues.length})',
                      style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    for (final cue in _cues) ...[
                      ListTile(
                        dense: true,
                        title: Text(
                          '${cue.cueStartSec != null ? formatSeconds(cue.cueStartSec!) : "#${cue.cueIndex + 1}"} — ${(cue.parsedArtist.isNotEmpty && cue.parsedTitle.isNotEmpty) ? "${cue.parsedArtist} - ${cue.parsedTitle}" : cue.rawEntry}',
                        ),
                        trailing: (cue.parsedArtist.isNotEmpty &&
                                cue.parsedTitle.isNotEmpty &&
                                isDownloadableTrackKind(cue.trackKind))
                            ? FilledButton.tonal(
                                onPressed: widget.ctrl.engineOnline ? () => _queueCueTrack(cue, confirm: true) : null,
                                child: const Text('Confirm & queue'),
                              )
                            : OutlinedButton(
                                onPressed: () => _queueCueTrack(cue, confirm: false),
                                child: const Text('+ Mark'),
                              ),
                      ),
                      const Divider(height: 1),
                    ],
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
