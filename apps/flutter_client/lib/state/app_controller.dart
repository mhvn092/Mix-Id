import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../data/local_store.dart';
import '../models/mix_models.dart';
import '../services/engine_client.dart';
import '../services/mobile_sheets_auth_service.dart';

class AppController extends ChangeNotifier {
  final LocalStore store;
  final EngineClient engine;
  final MobileSheetsAuthService mobileAuth;

  bool engineOnline = false;
  bool busy = false;
  String statusMessage = '';

  List<MixSet> sets = [];
  List<Mark> marks = [];
  List<Track> tracks = [];
  AuthStatus authStatus = const AuthStatus();
  EngineSettings settings = const EngineSettings();
  String mobileSpreadsheetId = '';

  AppController({
    LocalStore? store,
    EngineClient? engine,
    MobileSheetsAuthService? mobileAuth,
  })  : store = store ?? LocalStore(),
        engine = engine ?? EngineClient(),
        mobileAuth = mobileAuth ?? MobileSheetsAuthService();

  bool get isAndroid => !kIsWeb && Platform.isAndroid;

  Future<void> initialize() async {
    final prefs = await SharedPreferences.getInstance();
    final savedUrl = prefs.getString('engine_url');
    if (savedUrl != null && savedUrl.isNotEmpty) {
      engine.baseUrl = savedUrl;
    }
    mobileSpreadsheetId = prefs.getString('mobile_spreadsheet_id') ?? '';

    sets = await store.listSets();
    marks = await store.listMarks();
    tracks = await store.listTracks();
    notifyListeners();

    if (isAndroid) {
      await mobileAuth.trySilentSignIn();
    }
    await refreshFromEngine();
  }

  Future<void> setEngineUrl(String url) async {
    engine.baseUrl = url.trim();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('engine_url', engine.baseUrl);
    await refreshFromEngine();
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
      notifyListeners();
      return;
    }
    try {
      final fetchedSets = await engine.listSets();
      final fetchedMarks = await engine.listMarks();
      final fetchedTracks = await engine.listTracks();
      authStatus = await engine.getGoogleAuthStatus();
      settings = await engine.getSettings();
      if (authStatus.spreadsheetId.isNotEmpty) {
        mobileSpreadsheetId = authStatus.spreadsheetId;
      }

      sets = fetchedSets;
      marks = fetchedMarks;
      tracks = fetchedTracks;
      await store.upsertSets(sets);
      await store.upsertMarks(marks);
      await store.upsertTracks(tracks);
    } catch (e) {
      statusMessage = e.toString();
    }
    notifyListeners();
  }

  Future<MixSet> addSet(String title, {String sourceUrl = '', String? localPath}) async {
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
