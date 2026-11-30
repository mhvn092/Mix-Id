import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../data/local_store.dart';
import '../models/mix_models.dart';
import '../services/engine_client.dart';
import '../services/engine_sidecar.dart';
import '../services/mobile_sheets_auth_service.dart';
import '../services/platform_services.dart';

class AppController extends ChangeNotifier {
  final LocalStore store;
  final EngineClient engine;
  final MobileSheetsAuthService mobileAuth;
  final EngineSidecar sidecar;
  final ShareService share;
  final EngineDiscoveryService discovery;
  final AndroidMediaService androidMedia;

  bool engineOnline = false;
  bool engineManaged = false;
  bool busy = false;
  String statusMessage = '';
  String errorBanner = '';
  String engineRoot = '';

  List<MixSet> sets = [];
  List<EnrichedSetRow> enrichedSets = [];
  List<Mark> marks = [];
  List<Track> tracks = [];
  AuthStatus authStatus = const AuthStatus();
  EngineSettings settings = const EngineSettings();
  String mobileSpreadsheetId = '';

  AppController({
    LocalStore? store,
    EngineClient? engine,
    MobileSheetsAuthService? mobileAuth,
    EngineSidecar? sidecar,
    ShareService? share,
    EngineDiscoveryService? discovery,
    AndroidMediaService? androidMedia,
  })  : store = store ?? LocalStore(),
        engine = engine ?? EngineClient(),
        mobileAuth = mobileAuth ?? MobileSheetsAuthService(),
        sidecar = sidecar ?? EngineSidecar(),
        share = share ?? ShareService(),
        discovery = discovery ?? EngineDiscoveryService(),
        androidMedia = androidMedia ?? AndroidMediaService();

  bool get isAndroid => !kIsWeb && Platform.isAndroid;

  Future<void> initialize() async {
    final prefs = await SharedPreferences.getInstance();
    final savedUrl = prefs.getString('engine_url');
    if (savedUrl != null && savedUrl.isNotEmpty) {
      engine.baseUrl = savedUrl;
    }
    engineRoot = prefs.getString('engine_root') ?? '';
    mobileSpreadsheetId = prefs.getString('mobile_spreadsheet_id') ?? '';

    sets = await store.listSets();
    marks = await store.listMarks();
    tracks = await store.listTracks();
    _rebuildOfflineEnriched();
    notifyListeners();

    if (isAndroid) {
      await mobileAuth.trySilentSignIn();
    } else {
      await _startBundledEngine();
    }
    await refreshFromEngine();
  }

  Future<void> _startBundledEngine() async {
    final result = await sidecar.ensureRunning(
      baseUrl: engine.baseUrl,
      preferredRoot: engineRoot.isEmpty ? null : engineRoot,
    );
    engineManaged = result.started;
    engineRoot = result.root ?? engineRoot;
    if (result.error != null && result.error!.isNotEmpty) {
      errorBanner = result.error!;
      statusMessage = result.error!;
    }
  }

  Future<void> retryEngine() async {
    if (!isAndroid && !engineOnline) {
      await _startBundledEngine();
    }
    await refreshFromEngine();
  }

  Future<void> shutdown() async {
    await sidecar.stop();
  }

  void clearError() {
    errorBanner = '';
    notifyListeners();
  }

  void reportError(String msg) {
    errorBanner = msg;
    statusMessage = msg;
    notifyListeners();
  }

  void _rebuildOfflineEnriched() {
    enrichedSets = sets.map((s) {
      final mList = marks.where((m) => m.setId == s.setId).toList();
      final done = mList.where((m) => ['CONFIRMED', 'MASHUP_CONFIRMED', 'UNRELEASED_ID'].contains(m.status)).length;
      final pend = mList.where((m) => ['PENDING', 'AI_QUEUED', 'UNIDENTIFIED'].contains(m.status)).length;
      final rev = mList.where((m) => m.status == 'NEEDS_REVIEW').length;
      return EnrichedSetRow(
        set: s,
        marksCount: mList.length,
        confirmedCount: done,
        pendingCount: pend,
        needsReviewCount: rev,
      );
    }).toList();
  }

  Future<void> setEngineUrl(String url) async {
    engine.baseUrl = url.trim();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('engine_url', engine.baseUrl);
    if (!isAndroid && sidecar.spawned) {
      await sidecar.stop();
      await _startBundledEngine();
    }
    await refreshFromEngine();
  }

  Future<void> setEngineRoot(String path) async {
    final trimmed = path.trim();
    final prefs = await SharedPreferences.getInstance();
    if (trimmed.isEmpty) {
      await prefs.remove('engine_root');
    } else {
      await prefs.setString('engine_root', trimmed);
    }
    engineRoot = trimmed;
    if (!isAndroid && sidecar.spawned) {
      await sidecar.stop();
      await _startBundledEngine();
    }
    notifyListeners();
  }

  Future<void> setMobileSpreadsheetId(String id) async {
    mobileSpreadsheetId = id.trim();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('mobile_spreadsheet_id', mobileSpreadsheetId);
    notifyListeners();
  }

  Future<void> refreshFromEngine() async {
    engineOnline = await engine.ping();
    if (!engineOnline) {
      _rebuildOfflineEnriched();
      notifyListeners();
      return;
    }
    try {
      final fetchedEnriched = await engine.listSetsEnriched();
      final fetchedSets = fetchedEnriched.map((e) => e.set).toList();
      final fetchedMarks = await engine.listMarks();
      final fetchedTracks = await engine.listTracks();
      authStatus = await engine.getGoogleAuthStatus();
      settings = await engine.getSettings();
      if (authStatus.spreadsheetId.isNotEmpty) {
        mobileSpreadsheetId = authStatus.spreadsheetId;
      }

      enrichedSets = fetchedEnriched;
      sets = fetchedSets;
      marks = fetchedMarks;
      tracks = fetchedTracks;
      errorBanner = '';
      await store.upsertSets(sets);
      await store.upsertMarks(marks);
      await store.upsertTracks(tracks);
    } catch (e) {
      errorBanner = 'Engine sync error: $e';
      statusMessage = errorBanner;
    }
    notifyListeners();
  }

  Future<MixSet> addSet(String title, {String sourceUrl = '', String? localPath}) async {
    if (engineOnline && localPath != null && localPath.isNotEmpty) {
      final f = File(localPath);
      await engine.importSelectedFiles(f.parent.path, [localPath]);
      await refreshFromEngine();
      final match = sets.firstWhere(
        (s) => localPath.endsWith(s.localRelPath) || s.title == title,
        orElse: () => sets.first,
      );
      return match;
    }
    if (engineOnline && sourceUrl.isNotEmpty) {
      final res = await engine.createSetFromUrl(sourceUrl, title: title);
      await refreshFromEngine();
      return MixSet.fromJson(res['set'] as Map<String, dynamic>);
    }

    MixSet created;
    if (engineOnline) {
      created = await engine.createSet(title: title, sourceUrl: sourceUrl);
    } else {
      final now = utcNowIso();
      created = MixSet(
        setId: generateUuid7(),
        title: title,
        sourceUrl: sourceUrl,
        localRelPath: localPath ?? '',
        createdAt: now,
        updatedAt: now,
      );
    }
    if (localPath != null && localPath.isNotEmpty) {
      await store.saveLocalDeviceFile(created.setId, localPath);
    }
    await store.upsertSets([created], dirty: !engineOnline);
    sets = [created, ...sets];
    _rebuildOfflineEnriched();
    notifyListeners();
    return created;
  }

  Future<Mark> addTimestampMark({
    required String setId,
    required int startSec,
    required String rawLabel,
    required int rating,
    String note = '',
  }) async {
    final deviceTag = isAndroid ? 'android' : Platform.operatingSystem;
    Mark m;
    if (engineOnline) {
      m = await engine.addMark(
        setId,
        startSec: startSec,
        rawLabel: rawLabel,
        rating: rating,
        userNote: note,
        device: deviceTag,
      );
    } else {
      final now = utcNowIso();
      m = Mark(
        markId: generateUuid7(),
        setId: setId,
        startSec: startSec,
        rawLabel: rawLabel,
        rating: rating,
        userNote: note,
        createdDevice: deviceTag,
        createdAt: now,
        updatedAt: now,
      );
    }
    await store.upsertMarks([m], dirty: !engineOnline);
    marks = [m, ...marks];
    notifyListeners();
    return m;
  }

  Future<Mark> changeMarkRating(Mark mark, int rating) async {
    if (engineOnline) {
      final updated = await engine.updateMarkRating(mark.markId, rating);
      await refreshFromEngine();
      return updated;
    }
    final updated = Mark.fromJson(
      {...mark.toMap(), 'rating': rating, 'updated_at': utcNowIso()},
      setTitle: mark.setTitle,
      cands: mark.candidates,
      confirmedTrack: mark.confirmedTrack,
    );
    await store.upsertMarks([updated], dirty: true);
    marks = [for (final m in marks) m.markId == updated.markId ? updated : m];
    notifyListeners();
    return updated;
  }

  Future<void> syncAll() async {
    busy = true;
    notifyListeners();
    try {
      if (engineOnline) {
        final res = await engine.syncWithEngine();
        statusMessage = 'Synced (${res['pushed_sets']} sets, ${res['pushed_marks']} marks)';
        await refreshFromEngine();
      } else if (isAndroid && mobileSpreadsheetId.isNotEmpty) {
        final (mSets, mMarks, mTracks) = await mobileAuth.syncDirectlyWithSheets(
          spreadsheetId: mobileSpreadsheetId,
          localSets: sets,
          localMarks: marks,
        );
        sets = mSets;
        marks = mMarks;
        tracks = mTracks;
        await store.upsertSets(sets);
        await store.upsertMarks(marks);
        await store.upsertTracks(tracks);
        await store.clearDirtyFlags();
        statusMessage = 'Synced directly with Google Sheets';
      } else {
        statusMessage = 'Offline: saved locally in SQLite.';
      }
    } catch (e) {
      statusMessage = 'Sync error: $e';
    } finally {
      busy = false;
      notifyListeners();
    }
  }
}
