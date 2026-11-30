import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../models/mix_models.dart';
import '../services/preview_player.dart';
import '../state/app_controller.dart';

class VerifyScreen extends StatefulWidget {
  final AppController ctrl;
  const VerifyScreen({super.key, required this.ctrl});

  @override
  State<VerifyScreen> createState() => _VerifyScreenState();
}

class _VerifyScreenState extends State<VerifyScreen> {
  final _preview = PreviewPlayer();
  String _statusFilter = 'NEEDS_REVIEW';
  String? get _playingKey => _preview.value;
  final Map<String, TextEditingController> _artistCtrls = {};
  final Map<String, TextEditingController> _titleCtrls = {};
  final Map<String, TextEditingController> _mixCtrls = {};
  final Map<String, String> _kindValues = {};

  @override
  void dispose() {
    _preview.dispose();
    for (final c in _artistCtrls.values) {
      c.dispose();
    }
    for (final c in _titleCtrls.values) {
      c.dispose();
    }
    for (final c in _mixCtrls.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _stopPlayback() => _preview.stop();

  Future<void> _playUrl(String key, String url, {Map<String, String>? headers}) async {
    try {
      await _preview.play(key, url, headers: headers);
    } catch (e) {
      widget.ctrl.reportError('Audio playback failed: $e');
    }
  }

  Future<void> _playDeckA(Mark m, {int offsetSec = 0}) async {
    if (_playingKey == 'A:${m.markId}' && offsetSec == 0) {
      await _stopPlayback();
      return;
    }
    if (widget.ctrl.engineOnline) {
      await _playUrl('A:${m.markId}', widget.ctrl.engine.snippetUrl(m.markId, offsetSec: offsetSec));
    } else if (m.snippetDriveId.isNotEmpty) {
      final headers = await widget.ctrl.mobileAuth.getAuthHeaders();
      await _playUrl(
        'A:${m.markId}',
        widget.ctrl.mobileAuth.driveSnippetDownloadUrl(m.snippetDriveId),
        headers: headers,
      );
    } else {
      widget.ctrl.reportError('No Wi-Fi engine or Drive snippet available yet.');
    }
  }

  Future<void> _playDeckB(Candidate c) async {
    if (_playingKey == 'B:${c.candidateId}') {
      await _stopPlayback();
      return;
    }
    if (widget.ctrl.engineOnline && c.trackKind != 'UNRELEASED_ID') {
      await _playUrl('B:${c.candidateId}', widget.ctrl.engine.candidatePreviewUrl(c.candidateId));
      return;
    }
    if (c.previewUrl.isEmpty || c.previewProvider == 'YOUTUBE') {
      if (c.externalUrl.isNotEmpty) {
        await launchUrl(Uri.parse(c.externalUrl), mode: LaunchMode.externalApplication);
      }
      return;
    }
    await _playUrl('B:${c.candidateId}', c.previewUrl);
  }

  Future<void> _confirmCandidate(Mark mark, Candidate candidate, {bool queueDownload = false}) async {
    try {
      await widget.ctrl.engine.confirmMark(
        mark.markId,
        artist: candidate.artist,
        title: candidate.title,
        mixName: candidate.mixName,
        trackKind: candidate.trackKind,
        queueDownload: queueDownload,
      );
      await widget.ctrl.refreshFromEngine();
    } catch (e) {
      widget.ctrl.reportError('Confirm failed: $e');
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: _preview,
    builder: (context, _) => _buildContent(context),
  );

  Widget _buildContent(BuildContext context) {
    final queue = widget.ctrl.marks.where((m) => m.status == _statusFilter).toList();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              const Text('A/B Match Verifier', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
              DropdownButton<String>(
                value: _statusFilter,
                items: const [
                  DropdownMenuItem(value: 'NEEDS_REVIEW', child: Text('Needs Review')),
                  DropdownMenuItem(value: 'PENDING', child: Text('Pending ID')),
                  DropdownMenuItem(value: 'AI_QUEUED', child: Text('Windows AI Queue')),
                  DropdownMenuItem(value: 'UNIDENTIFIED', child: Text('Unidentified')),
                  DropdownMenuItem(value: 'UNRELEASED_ID', child: Text('ID Watchlist')),
                  DropdownMenuItem(value: 'CONFIRMED', child: Text('Confirmed')),
                ],
                onChanged: (v) => setState(() => _statusFilter = v ?? 'NEEDS_REVIEW'),
              ),
              if (widget.ctrl.engineOnline) ...[
                OutlinedButton(
                  onPressed: () async {
                    try {
                      final res = await widget.ctrl.engine.runAiWorker();
                      await widget.ctrl.refreshFromEngine();
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text('AI processed ${res['processed']} marks.')),
                        );
                      }
                    } catch (e) {
                      widget.ctrl.reportError('Windows AI: $e');
                    }
                  },
                  child: const Text('Run Windows AI'),
                ),
                if (_playingKey != null)
                  OutlinedButton.icon(
                    onPressed: _stopPlayback,
                    icon: const Icon(Icons.stop),
                    label: const Text('Stop Audio'),
                  ),
              ],
            ],
          ),
        ),
        Expanded(
          child: queue.isEmpty
              ? const Center(child: Text('No marks in this queue.'))
              : ListView.builder(
                  itemCount: queue.length,
                  itemBuilder: (ctx, i) {
                    final m = queue[i];
                    final c0 = m.candidates.isNotEmpty ? m.candidates.first : null;
                    final ct = m.confirmedTrack;
                    final aCtrl = _artistCtrls.putIfAbsent(
                      m.markId,
                      () => TextEditingController(text: ct?.canonicalArtist ?? c0?.artist ?? ''),
                    );
                    final tCtrl = _titleCtrls.putIfAbsent(
                      m.markId,
                      () => TextEditingController(text: ct?.canonicalTitle ?? c0?.title ?? ''),
                    );
                    final mixCtrl = _mixCtrls.putIfAbsent(
                      m.markId,
                      () => TextEditingController(text: ct?.mixOrVersion ?? c0?.mixName ?? ''),
                    );
                    final kind = _kindValues[m.markId] ?? 'RELEASED';

                    return Card(
                      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Wrap(
                              spacing: 8,
                              runSpacing: 6,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                Text(
                                  m.rating == 0 ? 'OK' : '★' * m.rating,
                                  style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                                ),
                                Text(
                                  '${m.setTitle} @ ${m.rawLabel.isNotEmpty ? m.rawLabel : formatSeconds(m.startSec)}',
                                  style: const TextStyle(fontWeight: FontWeight.w600),
                                ),
                                if (widget.ctrl.engineOnline) ...[
                                  OutlinedButton(
                                    onPressed: () async {
                                      try {
                                        final res = await widget.ctrl.engine.resliceMark(m.markId, offsetShiftSec: -20);
                                        await widget.ctrl.refreshFromEngine();
                                        final err = (res['error'] ?? '').toString();
                                        if (err.isNotEmpty) widget.ctrl.reportError(err);
                                      } catch (e) {
                                        widget.ctrl.reportError('Re-slice -20s failed: $e');
                                      }
                                    },
                                    child: const Text('Re-slice -20s'),
                                  ),
                                  OutlinedButton(
                                    onPressed: () async {
                                      try {
                                        final res = await widget.ctrl.engine.resliceMark(m.markId, offsetShiftSec: 20);
                                        await widget.ctrl.refreshFromEngine();
                                        final err = (res['error'] ?? '').toString();
                                        if (err.isNotEmpty) widget.ctrl.reportError(err);
                                      } catch (e) {
                                        widget.ctrl.reportError('Re-slice +20s failed: $e');
                                      }
                                    },
                                    child: const Text('Re-slice +20s'),
                                  ),
                                  OutlinedButton(
                                    onPressed: () async {
                                      try {
                                        final res = await widget.ctrl.engine.saveSetCut(
                                          m.markId,
                                          artist: aCtrl.text.trim(),
                                          title: tCtrl.text.trim(),
                                        );
                                        await widget.ctrl.refreshFromEngine();
                                        if (ctx.mounted) {
                                          ScaffoldMessenger.of(ctx).showSnackBar(
                                            SnackBar(content: Text('Saved cut: ${res['cut_path']}')),
                                          );
                                        }
                                      } catch (e) {
                                        widget.ctrl.reportError('Save Set Cut failed: $e');
                                      }
                                    },
                                    child: const Text('Save Set Cut'),
                                  ),
                                  TextButton(
                                    onPressed: () async {
                                      try {
                                        await widget.ctrl.engine.queueMarkForAi(m.markId);
                                        await widget.ctrl.refreshFromEngine();
                                      } catch (e) {
                                        widget.ctrl.reportError('Queue AI failed: $e');
                                      }
                                    },
                                    child: const Text('Queue AI'),
                                  ),
                                ],
                              ],
                            ),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 8,
                              children: [
                                FilledButton.tonalIcon(
                                  onPressed: () => _playDeckA(m),
                                  icon: Icon(_playingKey == 'A:${m.markId}' ? Icons.stop : Icons.play_arrow),
                                  label: Text(_playingKey == 'A:${m.markId}' ? 'Stop Deck A' : 'Deck A: Mix ±10s'),
                                ),
                                if (widget.ctrl.engineOnline) ...[
                                  OutlinedButton(
                                    onPressed: () => _playDeckA(m, offsetSec: -15),
                                    child: const Text('-15s'),
                                  ),
                                  OutlinedButton(
                                    onPressed: () => _playDeckA(m, offsetSec: 15),
                                    child: const Text('+15s'),
                                  ),
                                ],
                              ],
                            ),
                            for (final c in m.candidates) ...[
                              const Divider(),
                              Text(
                                '${c.artist} - ${c.title} ${c.mixName.isNotEmpty ? "(${c.mixName})" : ""}',
                                style: const TextStyle(fontWeight: FontWeight.bold),
                              ),
                              Text('${c.stageSource} • ${c.trackKind} • ${c.evidenceText}'),
                              const SizedBox(height: 6),
                              Wrap(
                                spacing: 8,
                                runSpacing: 6,
                                children: [
                                  OutlinedButton.icon(
                                    onPressed: () => _playDeckB(c),
                                    icon: Icon(_playingKey == 'B:${c.candidateId}' ? Icons.stop : Icons.headphones),
                                    label: Text(
                                      _playingKey == 'B:${c.candidateId}'
                                          ? 'Stop Preview'
                                          : (c.previewProvider == 'YOUTUBE' ? 'Open Video' : 'Deck B: 30s Preview'),
                                    ),
                                  ),
                                  FilledButton(
                                    onPressed: widget.ctrl.engineOnline
                                        ? () => _confirmCandidate(m, c)
                                        : null,
                                    child: const Text('Confirm'),
                                  ),
                                  if (isDownloadableTrackKind(c.trackKind) && c.title.trim().isNotEmpty)
                                    OutlinedButton(
                                      onPressed: widget.ctrl.engineOnline
                                          ? () => _confirmCandidate(m, c, queueDownload: true)
                                          : null,
                                      child: const Text('Confirm & queue'),
                                    ),
                                  if (c.mashupParts.length > 1)
                                    OutlinedButton(
                                      onPressed: widget.ctrl.engineOnline
                                          ? () async {
                                              try {
                                                for (final part in c.mashupParts) {
                                                  await widget.ctrl.engine.confirmMark(
                                                    m.markId,
                                                    artist: part['artist'] ?? 'Unknown',
                                                    title: part['title'] ?? 'Track',
                                                    mixName: part['mix_name'] ?? '',
                                                  );
                                                }
                                                await widget.ctrl.refreshFromEngine();
                                              } catch (e) {
                                                widget.ctrl.reportError('Split mashup failed: $e');
                                              }
                                            }
                                          : null,
                                      child: Text('Split Mashup (${c.mashupParts.length})'),
                                    ),
                                  OutlinedButton(
                                    onPressed: widget.ctrl.engineOnline
                                        ? () async {
                                            try {
                                              await widget.ctrl.engine.confirmMark(
                                                m.markId,
                                                artist: c.artist.isEmpty ? 'Unknown' : c.artist,
                                                title: 'ID',
                                                trackKind: 'UNRELEASED_ID',
                                              );
                                              await widget.ctrl.refreshFromEngine();
                                            } catch (e) {
                                              widget.ctrl.reportError('Mark ID failed: $e');
                                            }
                                          }
                                        : null,
                                    child: const Text('Mark ID'),
                                  ),
                                ],
                              ),
                            ],
                            const Divider(),
                            Wrap(
                              spacing: 8,
                              runSpacing: 8,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                SizedBox(
                                  width: 150,
                                  child: TextField(
                                    controller: aCtrl,
                                    decoration: const InputDecoration(labelText: 'Artist', isDense: true),
                                  ),
                                ),
                                SizedBox(
                                  width: 170,
                                  child: TextField(
                                    controller: tCtrl,
                                    decoration: const InputDecoration(labelText: 'Title', isDense: true),
                                  ),
                                ),
                                SizedBox(
                                  width: 120,
                                  child: TextField(
                                    controller: mixCtrl,
                                    decoration: const InputDecoration(labelText: 'Mix/Remix', isDense: true),
                                  ),
                                ),
                                DropdownButton<String>(
                                  value: kind,
                                  items: const [
                                    DropdownMenuItem(value: 'RELEASED', child: Text('RELEASED')),
                                    DropdownMenuItem(value: 'BOOTLEG_VIP', child: Text('BOOTLEG_VIP')),
                                    DropdownMenuItem(value: 'MASHUP', child: Text('MASHUP')),
                                    DropdownMenuItem(value: 'UNRELEASED_ID', child: Text('UNRELEASED_ID')),
                                  ],
                                  onChanged: (v) => setState(() => _kindValues[m.markId] = v ?? 'RELEASED'),
                                ),
                                FilledButton.tonal(
                                  onPressed: widget.ctrl.engineOnline
                                      ? () async {
                                          try {
                                            await widget.ctrl.engine.confirmMark(
                                              m.markId,
                                              artist: aCtrl.text.trim().isEmpty ? 'Unknown' : aCtrl.text.trim(),
                                              title: tCtrl.text.trim().isEmpty ? 'Track' : tCtrl.text.trim(),
                                              mixName: mixCtrl.text.trim(),
                                              trackKind: kind,
                                            );
                                            await widget.ctrl.refreshFromEngine();
                                          } catch (e) {
                                            widget.ctrl.reportError('Manual save failed: $e');
                                          }
                                        }
                                      : null,
                                  child: const Text('Save Manual'),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}
