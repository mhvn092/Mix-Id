import 'dart:convert';

import 'package:http/http.dart' as http;

import '../models/mix_models.dart';

class EngineClient {
  String baseUrl;
  final http.Client _http;

  EngineClient({this.baseUrl = 'http://127.0.0.1:8765', http.Client? client})
      : _http = client ?? http.Client();

  Uri _u(String path, [Map<String, String>? query]) =>
      Uri.parse(baseUrl.replaceAll(RegExp(r'/$'), '') + path)
          .replace(queryParameters: query);

  Future<bool> ping() async {
    try {
      final res = await _http.get(_u('/health')).timeout(const Duration(seconds: 3));
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  Future<List<MixSet>> listSets() async {
    final res = await _http.get(_u('/sets'));
    _ensureOk(res);
    final list = jsonDecode(res.body) as List;
    return list.map((e) => MixSet.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<List<EnrichedSetRow>> listSetsEnriched() async {
    final res = await _http.get(_u('/sets/enriched'));
    _ensureOk(res);
    final list = jsonDecode(res.body) as List;
    return list.map((e) => EnrichedSetRow.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<SetDetailData> getSetDetail(String setId) async {
    final res = await _http.get(_u('/sets/$setId'));
    _ensureOk(res);
    final j = jsonDecode(res.body) as Map<String, dynamic>;
    final s = MixSet.fromJson(j['set'] as Map<String, dynamic>);
    final mList = <Mark>[];
    for (final row in ((j['marks_with_candidates'] as List?) ?? const [])) {
      final r = row as Map<String, dynamic>;
      final rawCands = (r['candidates'] as List?) ?? const [];
      final cands = rawCands.map((c) => Candidate.fromJson(c as Map<String, dynamic>)).toList();
      final rawTrack = r['confirmed_track'];
      final ct = rawTrack is Map<String, dynamic> ? Track.fromJson(rawTrack) : null;
      mList.add(
        Mark.fromJson(
          r['mark'] as Map<String, dynamic>,
          setTitle: s.title,
          cands: cands,
          confirmedTrack: ct,
        ),
      );
    }
    final cues = ((j['tracklist'] as List?) ?? const [])
        .map((c) => SetTracklistCue.fromJson(c as Map<String, dynamic>))
        .toList();
    return SetDetailData(set: s, marks: mList, tracklist: cues);
  }

  Future<Map<String, dynamic>> createSetFromUrl(String url, {String title = ''}) async {
    final res = await _http.post(
      _u('/sets/from-url'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'url': url, 'title': title}),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<List<FolderPreviewItem>> previewFolder(String folder) async {
    final res = await _http.post(
      _u('/scan/preview'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'folder': folder}),
    );
    _ensureOk(res);
    final j = jsonDecode(res.body) as Map<String, dynamic>;
    final items = (j['items'] as List?) ?? const [];
    return items.map((it) => FolderPreviewItem.fromJson(it as Map<String, dynamic>)).toList();
  }

  Future<Map<String, dynamic>> importSelectedFiles(String root, List<String> paths) async {
    final res = await _http.post(
      _u('/scan/import'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'root': root, 'paths': paths}),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<MixSet> createSet({
    required String title,
    String artist = '',
    String sourceUrl = '',
  }) async {
    final res = await _http.post(
      _u('/sets'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'title': title, 'artist': artist, 'source_url': sourceUrl}),
    );
    _ensureOk(res);
    return MixSet.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<MixSet> updateSetVerdict(
    String setId,
    String verdict, {
    bool trashFile = false,
  }) async {
    final res = await _http.patch(
      _u('/sets/$setId'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'verdict': verdict, 'trash_file': trashFile}),
    );
    _ensureOk(res);
    final body = jsonDecode(res.body) as Map<String, dynamic>;
    return MixSet.fromJson(body['set'] as Map<String, dynamic>);
  }

  Future<MixSet> setManualDone(String setId, bool manualDone) async {
    return updateSetFlags(setId, manualDone: manualDone);
  }

  Future<MixSet> updateSetFlags(
    String setId, {
    bool? manualDone,
    bool? hideIded,
    bool? hideFavsDownloaded,
  }) async {
    final res = await _http.patch(
      _u('/sets/$setId'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        if (manualDone != null) 'manual_done': manualDone,
        if (hideIded != null) 'hide_ided': hideIded,
        if (hideFavsDownloaded != null) 'hide_favs_downloaded': hideFavsDownloaded,
      }),
    );
    _ensureOk(res);
    final body = jsonDecode(res.body) as Map<String, dynamic>;
    return MixSet.fromJson(body['set'] as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> startBatchIdentify(List<String> setIds) async {
    final res = await _http.post(
      _u('/sets/identify-batch'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'set_ids': setIds}),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getBatchIdentifyStatus() async {
    final res = await _http.get(_u('/sets/identify-batch/status'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> stopBatchIdentify() async {
    final res = await _http.post(_u('/sets/identify-batch/stop'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<List<Mark>> listMarks({String? status}) async {
    final res = await _http.get(
      _u('/marks', status != null && status.isNotEmpty ? {'status': status} : null),
    );
    _ensureOk(res);
    final list = jsonDecode(res.body) as List;
    return list.map((e) {
      final row = e as Map<String, dynamic>;
      final rawCands = (row['candidates'] as List?) ?? const [];
      final cands =
          rawCands.map((c) => Candidate.fromJson(c as Map<String, dynamic>)).toList();
      final rawTrack = row['confirmed_track'];
      final ct = rawTrack is Map<String, dynamic> ? Track.fromJson(rawTrack) : null;
      return Mark.fromJson(
        row['mark'] as Map<String, dynamic>,
        setTitle: (row['set_title'] ?? '') as String,
        cands: cands,
        confirmedTrack: ct,
      );
    }).toList();
  }

  Future<Mark> addMark(
    String setId, {
    required int startSec,
    required String rawLabel,
    required int rating,
    String userNote = '',
    String device = 'flutter',
  }) async {
    final res = await _http.post(
      _u('/sets/$setId/marks'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'start_sec': startSec,
        'raw_label': rawLabel,
        'rating': rating,
        'user_note': userNote,
        'created_device': device,
      }),
    );
    _ensureOk(res);
    return Mark.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> resolveMark(String markId, {bool shazamOnly = false}) async {
    final res = await _http.post(
      _u('/marks/$markId/resolve', shazamOnly ? {'shazam_only': 'true'} : null),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Mark> updateMarkRating(String markId, int rating) async {
    final res = await _http.patch(
      _u('/marks/$markId'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'rating': rating}),
    );
    _ensureOk(res);
    return Mark.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> saveSetCut(String markId, {String artist = '', String title = ''}) async {
    final res = await _http.post(
      _u('/marks/$markId/save-cut'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'artist': artist, 'title': title}),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> exportM3u8() async {
    final res = await _http.post(_u('/soulseek/m3u8'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> runAiWorker() async {
    final res = await _http.post(_u('/ai-worker/run'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> extractSetTracklist(String setId) async {
    final res = await _http.post(_u('/sets/$setId/extract-tracklist'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> resolveAllForSet(String setId) async {
    final res = await _http.post(_u('/sets/$setId/resolve-all'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> resliceMark(String markId, {int offsetShiftSec = 20}) async {
    final res = await _http.post(
      _u('/marks/$markId/reslice'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'offset_shift_sec': offsetShiftSec}),
    );
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> checkIdWatchlist() async {
    final res = await _http.post(_u('/tracks/check-ids'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<void> updateTrackState(String trackId, String downloadState) async {
    await updateTrack(trackId, {'download_state': downloadState});
  }

  Future<void> updateTrack(String trackId, Map<String, dynamic> fields) async {
    final res = await _http.patch(
      _u('/tracks/$trackId'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(fields),
    );
    _ensureOk(res);
  }

  Future<void> queueMarkForAi(String markId) async {
    final res = await _http.post(_u('/marks/$markId/queue-ai'));
    _ensureOk(res);
  }

  Future<void> confirmMark(
    String markId, {
    required String artist,
    required String title,
    String mixName = '',
    String trackKind = 'RELEASED',
    bool queueDownload = false,
    int? cueIndex,
  }) async {
    final res = await _http.post(
      _u('/marks/$markId/confirm'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'artist': artist,
        'title': title,
        'mix_name': mixName,
        'track_kind': trackKind,
        'queue_download': queueDownload,
        if (cueIndex != null) 'cue_index': cueIndex,
      }),
    );
    _ensureOk(res);
  }

  String snippetUrl(String markId, {int offsetSec = 0}) =>
      _u('/marks/$markId/snippet', offsetSec != 0 ? {'offset_sec': '$offsetSec'} : null)
          .toString();

  String candidatePreviewUrl(String candidateId) =>
      _u('/candidates/$candidateId/preview').toString();

  String markPreviewUrl(String markId) => _u('/marks/$markId/preview').toString();

  Future<List<Track>> listTracks({String? downloadState}) async {
    final res = await _http.get(
      _u('/tracks', downloadState != null ? {'download_state': downloadState} : null),
    );
    _ensureOk(res);
    final list = jsonDecode(res.body) as List;
    return list.map((e) => Track.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Map<String, dynamic>> scanWatchRoots() async {
    final res = await _http.post(_u('/scan'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> exportSldl() async {
    final res = await _http.post(_u('/soulseek/export'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> runSldl() async {
    final res = await _http.post(_u('/soulseek/run'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getSldlStatus() async {
    final res = await _http.get(_u('/soulseek/status'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> syncSoulseekDownloads() async {
    final res = await _http.post(_u('/soulseek/sync'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  String trackAudioUrl(String trackId) => _u('/tracks/$trackId/audio').toString();

  String trackPreviewUrl(String trackId) => _u('/tracks/$trackId/preview').toString();

  // --- In-App OAuth & Settings ---

  Future<AuthStatus> getGoogleAuthStatus() async {
    final res = await _http.get(_u('/auth/google/status'));
    _ensureOk(res);
    return AuthStatus.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<void> uploadClientSecrets(String jsonContent) async {
    final res = await _http.post(
      _u('/auth/google/client-secrets'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'json_content': jsonContent}),
    );
    _ensureOk(res);
  }

  Future<void> startGoogleLogin() async {
    final res = await _http.post(_u('/auth/google/login'));
    _ensureOk(res);
  }

  Future<void> logoutGoogle() async {
    final res = await _http.post(_u('/auth/google/logout'));
    _ensureOk(res);
  }

  Future<Map<String, dynamic>> initGoogleSheet() async {
    final res = await _http.post(_u('/auth/google/init-sheet'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> syncWithEngine() async {
    final res = await _http.post(_u('/sync'));
    _ensureOk(res);
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<EngineSettings> getSettings() async {
    final res = await _http.get(_u('/settings'));
    _ensureOk(res);
    return EngineSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<EngineSettings> updateSettings(Map<String, dynamic> patch) async {
    final res = await _http.put(
      _u('/settings'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(patch),
    );
    _ensureOk(res);
    return EngineSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  void _ensureOk(http.Response res) {
    if (res.statusCode >= 400) {
      String msg = res.reasonPhrase ?? 'HTTP ${res.statusCode}';
      try {
        final j = jsonDecode(res.body);
        if (j is Map && j['detail'] != null) msg = j['detail'].toString();
      } catch (_) {}
      throw Exception(msg);
    }
  }
}
