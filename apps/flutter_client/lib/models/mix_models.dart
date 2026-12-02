import 'dart:convert';
import 'dart:math';

final _rng = Random.secure();

String generateUuid7() {
  final ms = DateTime.now().toUtc().millisecondsSinceEpoch;
  final bytes = List<int>.generate(16, (_) => _rng.nextInt(256));
  bytes[0] = (ms >> 40) & 0xFF;
  bytes[1] = (ms >> 32) & 0xFF;
  bytes[2] = (ms >> 24) & 0xFF;
  bytes[3] = (ms >> 16) & 0xFF;
  bytes[4] = (ms >> 8) & 0xFF;
  bytes[5] = ms & 0xFF;
  bytes[6] = (bytes[6] & 0x0F) | 0x70;
  bytes[8] = (bytes[8] & 0x3F) | 0x80;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}

String utcNowIso() => '${DateTime.now().toUtc().toIso8601String().split('.').first}Z';

String formatSeconds(int sec) {
  final s = sec < 0 ? 0 : sec;
  final h = s ~/ 3600;
  final m = (s % 3600) ~/ 60;
  final r = s % 60;
  final mm = m.toString().padLeft(2, '0');
  final ss = r.toString().padLeft(2, '0');
  return h > 0 ? '$h:$mm:$ss' : '$mm:$ss';
}

int parseTimestampToSeconds(String raw) {
  final cleaned = raw.trim();
  if (cleaned.isEmpty) return 0;
  final parts = cleaned.split(':').map((p) => int.tryParse(p.trim())).toList();
  if (parts.any((p) => p == null)) return 0;
  if (parts.length == 3) return parts[0]! * 3600 + parts[1]! * 60 + parts[2]!;
  if (parts.length == 2) return parts[0]! * 60 + parts[1]!;
  return parts.first ?? 0;
}

class MixSet {
  final String setId;
  final String title;
  final String artist;
  final String eventOrSeries;
  final String sourceUrl;
  final String youtubeId;
  final String fastHash;
  final String localRelPath;
  final int durationSec;
  final String verdict;
  final bool noDownloadSet;
  final bool manualDone;
  final bool hideIded;
  final bool hideFavsDownloaded;
  final String tracklistStatus;
  final String tracklistSourceUrl;
  final int lastPositionSec;
  final String notes;
  final String createdAt;
  final String updatedAt;

  const MixSet({
    required this.setId,
    required this.title,
    this.artist = '',
    this.eventOrSeries = '',
    this.sourceUrl = '',
    this.youtubeId = '',
    this.fastHash = '',
    this.localRelPath = '',
    this.durationSec = 0,
    this.verdict = 'LISTENING',
    this.noDownloadSet = false,
    this.manualDone = false,
    this.hideIded = false,
    this.hideFavsDownloaded = false,
    this.tracklistStatus = 'NONE',
    this.tracklistSourceUrl = '',
    this.lastPositionSec = 0,
    this.notes = '',
    required this.createdAt,
    required this.updatedAt,
  });

  static const headers = [
    'set_id', 'title', 'artist', 'event_or_series', 'source_url', 'youtube_id',
    'fast_hash', 'local_rel_path', 'duration_sec', 'verdict', 'no_download_set',
    'tracklist_status', 'tracklist_source_url', 'last_position_sec', 'notes',
    'created_at', 'updated_at',
  ];

  factory MixSet.fromJson(Map<String, dynamic> j) => MixSet(
        setId: (j['set_id'] ?? '') as String,
        title: (j['title'] ?? '') as String,
        artist: (j['artist'] ?? '') as String,
        eventOrSeries: (j['event_or_series'] ?? '') as String,
        sourceUrl: (j['source_url'] ?? '') as String,
        youtubeId: (j['youtube_id'] ?? '') as String,
        fastHash: (j['fast_hash'] ?? '') as String,
        localRelPath: (j['local_rel_path'] ?? '') as String,
        durationSec: (j['duration_sec'] as num?)?.toInt() ?? 0,
        verdict: (j['verdict'] ?? 'LISTENING') as String,
        noDownloadSet: j['no_download_set'] == true || j['no_download_set'] == 1,
        manualDone: j['manual_done'] == true || j['manual_done'] == 1,
        hideIded: j['hide_ided'] == true || j['hide_ided'] == 1,
        hideFavsDownloaded:
            j['hide_favs_downloaded'] == true || j['hide_favs_downloaded'] == 1,
        tracklistStatus: (j['tracklist_status'] ?? 'NONE') as String,
        tracklistSourceUrl: (j['tracklist_source_url'] ?? '') as String,
        lastPositionSec: (j['last_position_sec'] as num?)?.toInt() ?? 0,
        notes: (j['notes'] ?? '') as String,
        createdAt: (j['created_at'] ?? utcNowIso()) as String,
        updatedAt: (j['updated_at'] ?? utcNowIso()) as String,
      );

  factory MixSet.fromSheetRow(List<Object?> row) {
    String s(int idx) => idx < row.length && row[idx] != null ? row[idx].toString() : '';
    return MixSet(
      setId: s(0).isEmpty ? generateUuid7() : s(0),
      title: s(1),
      artist: s(2),
      eventOrSeries: s(3),
      sourceUrl: s(4),
      youtubeId: s(5),
      fastHash: s(6),
      localRelPath: s(7),
      durationSec: int.tryParse(s(8)) ?? 0,
      verdict: s(9).isEmpty ? 'LISTENING' : s(9),
      noDownloadSet: s(10).toLowerCase() == 'true',
      tracklistStatus: s(11).isEmpty ? 'NONE' : s(11),
      tracklistSourceUrl: s(12),
      lastPositionSec: int.tryParse(s(13)) ?? 0,
      notes: s(14),
      createdAt: s(15).isEmpty ? utcNowIso() : s(15),
      updatedAt: s(16).isEmpty ? utcNowIso() : s(16),
    );
  }

  List<String> toSheetRow() => [
        setId, title, artist, eventOrSeries, sourceUrl, youtubeId, fastHash,
        localRelPath, durationSec.toString(), verdict,
        noDownloadSet ? 'true' : 'false', tracklistStatus, tracklistSourceUrl,
        lastPositionSec.toString(), notes, createdAt, updatedAt,
      ];

  Map<String, dynamic> toMap() => {
        'set_id': setId,
        'title': title,
        'artist': artist,
        'event_or_series': eventOrSeries,
        'source_url': sourceUrl,
        'youtube_id': youtubeId,
        'fast_hash': fastHash,
        'local_rel_path': localRelPath,
        'duration_sec': durationSec,
        'verdict': verdict,
        'no_download_set': noDownloadSet ? 1 : 0,
        'tracklist_status': tracklistStatus,
        'tracklist_source_url': tracklistSourceUrl,
        'last_position_sec': lastPositionSec,
        'notes': notes,
        'created_at': createdAt,
        'updated_at': updatedAt,
      };
}

class Candidate {
  final String candidateId;
  final String markId;
  final int rank;
  final double confidence;
  final String stageSource;
  final String rawCredit;
  final String artist;
  final String title;
  final String mixName;
  final String trackKind;
  final List<Map<String, String>> mashupParts;
  final String previewUrl;
  final String previewProvider;
  final String externalUrl;
  final String evidenceText;

  const Candidate({
    required this.candidateId,
    required this.markId,
    this.rank = 1,
    this.confidence = 0.0,
    this.stageSource = 'MANUAL',
    this.rawCredit = '',
    this.artist = '',
    this.title = '',
    this.mixName = '',
    this.trackKind = 'RELEASED',
    this.mashupParts = const [],
    this.previewUrl = '',
    this.previewProvider = 'NONE',
    this.externalUrl = '',
    this.evidenceText = '',
  });

  factory Candidate.fromJson(Map<String, dynamic> j) {
    final rawParts = j['mashup_parts'];
    final parts = <Map<String, String>>[];
    if (rawParts is List) {
      for (final p in rawParts) {
        if (p is Map) {
          parts.add(p.map((k, v) => MapEntry(k.toString(), (v ?? '').toString())));
        }
      }
    }
    return Candidate(
      candidateId: (j['candidate_id'] ?? '') as String,
      markId: (j['mark_id'] ?? '') as String,
      rank: (j['rank'] as num?)?.toInt() ?? 1,
      confidence: (j['confidence'] as num?)?.toDouble() ?? 0.0,
      stageSource: (j['stage_source'] ?? 'MANUAL') as String,
      rawCredit: (j['raw_credit'] ?? '') as String,
      artist: (j['artist'] ?? '') as String,
      title: (j['title'] ?? '') as String,
      mixName: (j['mix_name'] ?? '') as String,
      trackKind: (j['track_kind'] ?? 'RELEASED') as String,
      mashupParts: parts,
      previewUrl: (j['preview_url'] ?? '') as String,
      previewProvider: (j['preview_provider'] ?? 'NONE') as String,
      externalUrl: (j['external_url'] ?? '') as String,
      evidenceText: (j['evidence_text'] ?? '') as String,
    );
  }
}

class Mark {
  final String markId;
  final String setId;
  final int startSec;
  final int? endSec;
  final String rawLabel;
  final int rating;
  final String status;
  final String confirmedTrackId;
  final String snippetDriveId;
  final String userNote;
  final String createdDevice;
  final String createdAt;
  final String updatedAt;
  final String setTitle;
  final List<Candidate> candidates;
  final Track? confirmedTrack;

  const Mark({
    required this.markId,
    required this.setId,
    this.startSec = 0,
    this.endSec,
    this.rawLabel = '',
    this.rating = 0,
    this.status = 'PENDING',
    this.confirmedTrackId = '',
    this.snippetDriveId = '',
    this.userNote = '',
    this.createdDevice = 'flutter',
    required this.createdAt,
    required this.updatedAt,
    this.setTitle = '',
    this.candidates = const [],
    this.confirmedTrack,
  });

  static const headers = [
    'mark_id', 'set_id', 'start_sec', 'end_sec', 'raw_label', 'rating',
    'status', 'confirmed_track_id', 'snippet_drive_id', 'user_note',
    'created_device', 'created_at', 'updated_at',
  ];

  factory Mark.fromJson(
    Map<String, dynamic> j, {
    String setTitle = '',
    List<Candidate> cands = const [],
    Track? confirmedTrack,
  }) =>
      Mark(
        markId: (j['mark_id'] ?? '') as String,
        setId: (j['set_id'] ?? '') as String,
        startSec: (j['start_sec'] as num?)?.toInt() ?? 0,
        endSec: (j['end_sec'] as num?)?.toInt(),
        rawLabel: (j['raw_label'] ?? '') as String,
        rating: (j['rating'] as num?)?.toInt() ?? 0,
        status: (j['status'] ?? 'PENDING') as String,
        confirmedTrackId: (j['confirmed_track_id'] ?? '') as String,
        snippetDriveId: (j['snippet_drive_id'] ?? '') as String,
        userNote: (j['user_note'] ?? '') as String,
        createdDevice: (j['created_device'] ?? 'flutter') as String,
        createdAt: (j['created_at'] ?? utcNowIso()) as String,
        updatedAt: (j['updated_at'] ?? utcNowIso()) as String,
        setTitle: setTitle,
        candidates: cands,
        confirmedTrack: confirmedTrack,
      );

  factory Mark.fromSheetRow(List<Object?> row) {
    String s(int idx) => idx < row.length && row[idx] != null ? row[idx].toString() : '';
    return Mark(
      markId: s(0).isEmpty ? generateUuid7() : s(0),
      setId: s(1),
      startSec: int.tryParse(s(2)) ?? 0,
      endSec: int.tryParse(s(3)),
      rawLabel: s(4),
      rating: int.tryParse(s(5)) ?? 0,
      status: s(6).isEmpty ? 'PENDING' : s(6),
      confirmedTrackId: s(7),
      snippetDriveId: s(8),
      userNote: s(9),
      createdDevice: s(10).isEmpty ? 'sheets' : s(10),
      createdAt: s(11).isEmpty ? utcNowIso() : s(11),
      updatedAt: s(12).isEmpty ? utcNowIso() : s(12),
    );
  }

  List<String> toSheetRow() => [
        markId, setId, startSec.toString(), endSec?.toString() ?? '',
        rawLabel, rating.toString(), status, confirmedTrackId,
        snippetDriveId, userNote, createdDevice, createdAt, updatedAt,
      ];

  Map<String, dynamic> toMap() => {
        'mark_id': markId,
        'set_id': setId,
        'start_sec': startSec,
        'end_sec': endSec,
        'raw_label': rawLabel,
        'rating': rating,
        'status': status,
        'confirmed_track_id': confirmedTrackId,
        'snippet_drive_id': snippetDriveId,
        'user_note': userNote,
        'created_device': createdDevice,
        'created_at': createdAt,
        'updated_at': updatedAt,
      };
}

class Track {
  final String trackId;
  final String canonicalArtist;
  final String canonicalTitle;
  final String mixOrVersion;
  final String trackKind;
  final int maxRating;
  final int? durationSec;
  final String previewUrl;
  final String soulseekQuery;
  final String downloadState;
  final String downloadedRelPath;
  final String updatedAt;

  bool get canQueue =>
      isDownloadableTrackKind(trackKind) &&
      canonicalTitle.trim().isNotEmpty &&
      downloadState != 'QUEUED' &&
      downloadState != 'DOWNLOADING';

  const Track({
    required this.trackId,
    required this.canonicalArtist,
    required this.canonicalTitle,
    this.mixOrVersion = '',
    this.trackKind = 'RELEASED',
    this.maxRating = 0,
    this.durationSec,
    this.previewUrl = '',
    this.soulseekQuery = '',
    this.downloadState = 'NOT_QUEUED',
    this.downloadedRelPath = '',
    required this.updatedAt,
  });

  factory Track.fromJson(Map<String, dynamic> j) => Track(
        trackId: (j['track_id'] ?? '') as String,
        canonicalArtist: (j['canonical_artist'] ?? '') as String,
        canonicalTitle: (j['canonical_title'] ?? '') as String,
        mixOrVersion: (j['mix_or_version'] ?? '') as String,
        trackKind: (j['track_kind'] ?? 'RELEASED') as String,
        maxRating: (j['max_rating'] as num?)?.toInt() ?? 0,
        durationSec: (j['duration_sec'] as num?)?.toInt(),
        previewUrl: (j['preview_url'] ?? '') as String,
        soulseekQuery: (j['soulseek_query'] ?? '') as String,
        downloadState: (j['download_state'] ?? 'NOT_QUEUED') as String,
        downloadedRelPath: (j['downloaded_rel_path'] ?? '') as String,
        updatedAt: (j['updated_at'] ?? utcNowIso()) as String,
      );

  factory Track.fromSheetRow(List<Object?> row) {
    String s(int idx) => idx < row.length && row[idx] != null ? row[idx].toString() : '';
    return Track(
      trackId: s(0).isEmpty ? generateUuid7() : s(0),
      canonicalArtist: s(1),
      canonicalTitle: s(2),
      mixOrVersion: s(3),
      trackKind: s(4).isEmpty ? 'RELEASED' : s(4),
      maxRating: int.tryParse(s(5)) ?? 0,
      durationSec: int.tryParse(s(6)),
      previewUrl: s(8),
      soulseekQuery: s(12),
      downloadState: s(13).isEmpty ? 'NOT_QUEUED' : s(13),
      downloadedRelPath: s(14),
      updatedAt: s(16).isEmpty ? utcNowIso() : s(16),
    );
  }

  Map<String, dynamic> toMap() => {
        'track_id': trackId,
        'canonical_artist': canonicalArtist,
        'canonical_title': canonicalTitle,
        'mix_or_version': mixOrVersion,
        'track_kind': trackKind,
        'max_rating': maxRating,
        'duration_sec': durationSec,
        'preview_url': previewUrl,
        'soulseek_query': soulseekQuery,
        'download_state': downloadState,
        'downloaded_rel_path': downloadedRelPath,
        'updated_at': updatedAt,
      };
}

bool isDownloadableTrackKind(String kind) => kind != 'UNRELEASED_ID';

class AuthStatus {
  final bool signedIn;
  final String flowState;
  final String flowError;
  final bool hasClientSecrets;
  final String email;
  final String spreadsheetId;
  final String spreadsheetUrl;

  const AuthStatus({
    this.signedIn = false,
    this.flowState = 'idle',
    this.flowError = '',
    this.hasClientSecrets = false,
    this.email = '',
    this.spreadsheetId = '',
    this.spreadsheetUrl = '',
  });

  factory AuthStatus.fromJson(Map<String, dynamic> j) => AuthStatus(
        signedIn: j['signed_in'] == true,
        flowState: (j['flow_state'] ?? 'idle') as String,
        flowError: (j['flow_error'] ?? '') as String,
        hasClientSecrets: j['has_client_secrets'] == true,
        email: (j['email'] ?? '') as String,
        spreadsheetId: (j['spreadsheet_id'] ?? '') as String,
        spreadsheetUrl: (j['spreadsheet_url'] ?? '') as String,
      );
}

class EngineSettings {
  final List<String> watchRoots;
  final String downloadDir;
  final String spreadsheetId;
  final bool uploadDriveSnippets;
  final bool hasClientSecrets;
  final String youtubeCookiesFromBrowser;
  final String soulseekQualityProfile;
  final bool transcodeFlacToMp3;
  final String soulseekUsername;
  final bool hasSoulseekPassword;
  final bool aiWorkerEnabled;
  final String ollamaUrl;
  final String ollamaModel;
  final String searxngUrl;

  const EngineSettings({
    this.watchRoots = const [],
    this.downloadDir = '',
    this.spreadsheetId = '',
    this.uploadDriveSnippets = true,
    this.hasClientSecrets = false,
    this.youtubeCookiesFromBrowser = '',
    this.soulseekQualityProfile = '320_256_preferred',
    this.transcodeFlacToMp3 = false,
    this.soulseekUsername = '',
    this.hasSoulseekPassword = false,
    this.aiWorkerEnabled = false,
    this.ollamaUrl = 'http://localhost:11434',
    this.ollamaModel = 'qwen2.5:14b',
    this.searxngUrl = 'http://localhost:8080',
  });

  factory EngineSettings.fromJson(Map<String, dynamic> j) => EngineSettings(
        watchRoots: (j['watch_roots'] as List?)?.map((e) => e.toString()).toList() ?? const [],
        downloadDir: (j['download_dir'] ?? '') as String,
        spreadsheetId: (j['spreadsheet_id'] ?? '') as String,
        uploadDriveSnippets: j['upload_drive_snippets'] != false,
        hasClientSecrets: j['has_client_secrets'] == true,
        youtubeCookiesFromBrowser: (j['youtube_cookies_from_browser'] ?? '') as String,
        soulseekQualityProfile: (j['soulseek_quality_profile'] ?? '320_256_preferred') as String,
        transcodeFlacToMp3: j['soulseek_transcode_flac_to_mp3_320'] == true,
        soulseekUsername: (j['soulseek_username'] ?? '') as String,
        hasSoulseekPassword: j['has_soulseek_password'] == true,
        aiWorkerEnabled: j['ai_worker_enabled'] == true,
        ollamaUrl: (j['ai_worker_ollama_url'] ?? 'http://localhost:11434') as String,
        ollamaModel: (j['ai_worker_ollama_model'] ?? 'qwen2.5:14b') as String,
        searxngUrl: (j['ai_worker_searxng_url'] ?? 'http://localhost:8080') as String,
      );
}

class SetTracklistCue {
  final String setId;
  final int cueIndex;
  final int? cueStartSec;
  final int? cueEndSec;
  final String rawEntry;
  final String parsedArtist;
  final String parsedTitle;
  final String trackKind;
  final bool isOverlayW;
  final String sourceUrl;

  const SetTracklistCue({
    required this.setId,
    required this.cueIndex,
    this.cueStartSec,
    this.cueEndSec,
    required this.rawEntry,
    this.parsedArtist = '',
    this.parsedTitle = '',
    this.trackKind = 'RELEASED',
    this.isOverlayW = false,
    this.sourceUrl = '',
  });

  factory SetTracklistCue.fromJson(Map<String, dynamic> j) => SetTracklistCue(
        setId: (j['set_id'] ?? '') as String,
        cueIndex: (j['cue_index'] as num?)?.toInt() ?? 0,
        cueStartSec: (j['cue_start_sec'] as num?)?.toInt(),
        cueEndSec: (j['cue_end_sec'] as num?)?.toInt(),
        rawEntry: (j['raw_entry'] ?? '') as String,
        parsedArtist: (j['parsed_artist'] ?? '') as String,
        parsedTitle: (j['parsed_title'] ?? '') as String,
        trackKind: (j['track_kind'] ?? 'RELEASED') as String,
        isOverlayW: j['is_overlay_w'] == true || j['is_overlay_w'] == 1,
        sourceUrl: (j['source_url'] ?? '') as String,
      );
}

class EnrichedSetRow {
  final MixSet set;
  final int marksCount;
  final int confirmedCount;
  final int pendingCount;
  final int needsReviewCount;
  final int favsCount;
  final int downloadedFavsCount;
  final int undownloadedCount;
  final int cuesCount;
  final bool readyToArchive;

  const EnrichedSetRow({
    required this.set,
    this.marksCount = 0,
    this.confirmedCount = 0,
    this.pendingCount = 0,
    this.needsReviewCount = 0,
    this.favsCount = 0,
    this.downloadedFavsCount = 0,
    this.undownloadedCount = 0,
    this.cuesCount = 0,
    this.readyToArchive = false,
  });

  factory EnrichedSetRow.fromJson(Map<String, dynamic> j) => EnrichedSetRow(
        set: MixSet.fromJson(j['set'] as Map<String, dynamic>),
        marksCount: (j['marks_count'] as num?)?.toInt() ?? 0,
        confirmedCount: (j['confirmed_count'] as num?)?.toInt() ?? 0,
        pendingCount: (j['pending_count'] as num?)?.toInt() ?? 0,
        needsReviewCount: (j['needs_review_count'] as num?)?.toInt() ?? 0,
        favsCount: (j['favs_count'] as num?)?.toInt() ?? 0,
        downloadedFavsCount: (j['downloaded_favs_count'] as num?)?.toInt() ?? 0,
        undownloadedCount: (j['undownloaded_count'] as num?)?.toInt() ?? 0,
        cuesCount: (j['cues_count'] as num?)?.toInt() ?? 0,
        readyToArchive: j['ready_to_archive'] == true,
      );

  String get subtabCategory {
    final v = set.verdict;
    if (v == 'ARCHIVED' || v == 'DELETED') return 'archive';
    if (v == 'INCOMPLETE' || (v == 'LISTENING' && marksCount > 0)) return 'in_progress';
    if (v == 'LISTENING' && marksCount == 0) return 'unlistened';
    return 'listened';
  }
}

class FolderPreviewItem {
  final String path;
  final String relPath;
  final String filename;
  final double sizeMb;
  final bool inFavs;
  final bool alreadyImported;
  bool selected;

  FolderPreviewItem({
    required this.path,
    required this.relPath,
    required this.filename,
    this.sizeMb = 0.0,
    this.inFavs = false,
    this.alreadyImported = false,
    bool? selected,
  }) : selected = selected ?? !alreadyImported;

  factory FolderPreviewItem.fromJson(Map<String, dynamic> j) => FolderPreviewItem(
        path: (j['path'] ?? '') as String,
        relPath: (j['rel_path'] ?? '') as String,
        filename: (j['filename'] ?? '') as String,
        sizeMb: (j['size_mb'] as num?)?.toDouble() ?? 0.0,
        inFavs: j['in_favs'] == true,
        alreadyImported: j['already_imported'] == true,
      );
}

class SetDetailData {
  final MixSet set;
  final List<Mark> marks;
  final List<SetTracklistCue> tracklist;

  const SetDetailData({
    required this.set,
    required this.marks,
    required this.tracklist,
  });
}

String encodePrettyJson(Object obj) => const JsonEncoder.withIndent('  ').convert(obj);
