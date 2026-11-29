import 'package:flutter/material.dart';
import 'package:just_audio/just_audio.dart';
import 'package:url_launcher/url_launcher.dart';

import '../models/mix_models.dart';
import '../state/app_controller.dart';

class VerifyScreen extends StatefulWidget {
  final AppController ctrl;
  const VerifyScreen({super.key, required this.ctrl});

  @override
  State<VerifyScreen> createState() => _VerifyScreenState();
}

class _VerifyScreenState extends State<VerifyScreen> {
  final AudioPlayer _deckA = AudioPlayer();
  final AudioPlayer _deckB = AudioPlayer();
  String _statusFilter = 'NEEDS_REVIEW';
  String? _playingKey;

  @override
  void dispose() {
    _deckA.dispose();
    _deckB.dispose();
    super.dispose();
  }

  Future<void> _playDeckA(Mark m, {int offsetSec = 0}) async {
    await _deckB.pause();
    if (widget.ctrl.engineOnline) {
      await _deckA.setUrl(widget.ctrl.engine.snippetUrl(m.markId, offsetSec: offsetSec));
    } else if (m.snippetDriveId.isNotEmpty) {
      final headers = await widget.ctrl.mobileAuth.getAuthHeaders();
      await _deckA.setUrl(
        widget.ctrl.mobileAuth.driveSnippetDownloadUrl(m.snippetDriveId),
        headers: headers,
      );
    } else {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('No Wi-Fi engine or Drive snippet available yet.')),
        );
      }
      return;
    }
    setState(() => _playingKey = 'A:${m.markId}');
    await _deckA.play();
  }

  Future<void> _playDeckB(Candidate c) async {
    await _deckA.pause();
    if (widget.ctrl.engineOnline && c.trackKind != 'UNRELEASED_ID') {
      await _deckB.setUrl(widget.ctrl.engine.candidatePreviewUrl(c.candidateId));
      setState(() => _playingKey = 'B:${c.candidateId}');
      await _deckB.play();
      return;
    }
    if (c.previewUrl.isEmpty || c.previewProvider == 'YOUTUBE') {
      if (c.externalUrl.isNotEmpty) {
        await launchUrl(Uri.parse(c.externalUrl), mode: LaunchMode.externalApplication);
      }
      return;
    }
    await _deckB.setUrl(c.previewUrl);
    setState(() => _playingKey = 'B:${c.candidateId}');
    await _deckB.play();
  }

  @override
  Widget build(BuildContext context) {
    final queue = widget.ctrl.marks.where((m) => m.status == _statusFilter).toList();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              const Text('A/B Match Verifier', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
              const Spacer(),
              DropdownButton<String>(
                value: _statusFilter,
                items: const [
                  DropdownMenuItem(value: 'NEEDS_REVIEW', child: Text('Needs Review')),
                  DropdownMenuItem(value: 'PENDING', child: Text('Pending ID')),
                  DropdownMenuItem(value: 'AI_QUEUED', child: Text('Windows AI Queue')),
                ],
                onChanged: (v) => setState(() => _statusFilter = v ?? 'NEEDS_REVIEW'),
              ),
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
                    return Card(
                      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Text(
                                  m.rating == 0 ? 'OK' : '★' * m.rating,
                                  style: const TextStyle(color: Colors.amber, fontWeight: FontWeight.bold),
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: Text(
                                    '${m.setTitle} @ ${m.rawLabel.isNotEmpty ? m.rawLabel : formatSeconds(m.startSec)}',
                                    style: const TextStyle(fontWeight: FontWeight.w600),
                                  ),
                                ),
                                if (widget.ctrl.engineOnline)
                                  TextButton(
                                    onPressed: () async {
                                      await widget.ctrl.engine.queueMarkForAi(m.markId);
                                      await widget.ctrl.refreshFromEngine();
                                    },
                                    child: const Text('Queue AI'),
                                  ),
                              ],
                            ),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 8,
                              children: [
                                FilledButton.tonalIcon(
                                  onPressed: () => _playDeckA(m),
                                  icon: Icon(_playingKey == 'A:${m.markId}' ? Icons.graphic_eq : Icons.play_arrow),
                                  label: const Text('Deck A: Mix ±10s'),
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
                                children: [
                                  OutlinedButton.icon(
                                    onPressed: () => _playDeckB(c),
                                    icon: const Icon(Icons.headphones),
                                    label: Text(c.previewProvider == 'YOUTUBE' ? 'Open Video' : 'Deck B: 30s Preview'),
                                  ),
                                  FilledButton(
                                    onPressed: widget.ctrl.engineOnline
                                        ? () async {
                                            await widget.ctrl.engine.confirmMark(
                                              m.markId,
                                              artist: c.artist,
                                              title: c.title,
                                              mixName: c.mixName,
                                              trackKind: c.trackKind,
                                            );
                                            await widget.ctrl.refreshFromEngine();
                                          }
                                        : null,
                                    child: const Text('Confirm'),
                                  ),
                                  OutlinedButton(
                                    onPressed: widget.ctrl.engineOnline
                                        ? () async {
                                            await widget.ctrl.engine.confirmMark(
                                              m.markId,
                                              artist: c.artist.isEmpty ? 'Unknown' : c.artist,
                                              title: 'ID',
                                              trackKind: 'UNRELEASED_ID',
                                            );
                                            await widget.ctrl.refreshFromEngine();
                                          }
                                        : null,
                                    child: const Text('Mark ID'),
                                  ),
                                ],
                              ),
                            ],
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
