import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

import '../models/mix_models.dart';

class LocalStore {
  Database? _db;
  final String? overridePath;

  LocalStore({this.overridePath});

  Future<Database> get db async {
    if (_db != null) return _db!;
    if (Platform.isLinux || Platform.isWindows || Platform.isMacOS) {
      sqfliteFfiInit();
      databaseFactory = databaseFactoryFfi;
    }
    final dbPath = overridePath ??
        p.join((await getApplicationSupportDirectory()).path, 'mix_id_client.db');
    _db = await openDatabase(
      dbPath,
      version: 1,
      onCreate: (database, _) async {
        await database.execute('''
          CREATE TABLE sets (
            set_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT '',
            event_or_series TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            youtube_id TEXT NOT NULL DEFAULT '',
            fast_hash TEXT NOT NULL DEFAULT '',
            local_rel_path TEXT NOT NULL DEFAULT '',
            duration_sec INTEGER NOT NULL DEFAULT 0,
            verdict TEXT NOT NULL DEFAULT 'LISTENING',
            no_download_set INTEGER NOT NULL DEFAULT 0,
            tracklist_status TEXT NOT NULL DEFAULT 'NONE',
            tracklist_source_url TEXT NOT NULL DEFAULT '',
            last_position_sec INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            dirty INTEGER NOT NULL DEFAULT 0
          );
        ''');
        await database.execute('''
          CREATE TABLE marks (
            mark_id TEXT PRIMARY KEY,
            set_id TEXT NOT NULL,
            start_sec INTEGER NOT NULL DEFAULT 0,
            end_sec INTEGER,
            raw_label TEXT NOT NULL DEFAULT '',
            rating INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'PENDING',
            confirmed_track_id TEXT NOT NULL DEFAULT '',
            snippet_drive_id TEXT NOT NULL DEFAULT '',
            user_note TEXT NOT NULL DEFAULT '',
            created_device TEXT NOT NULL DEFAULT 'flutter',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            dirty INTEGER NOT NULL DEFAULT 0
          );
        ''');
        await database.execute('''
          CREATE TABLE tracks (
            track_id TEXT PRIMARY KEY,
            canonical_artist TEXT NOT NULL,
            canonical_title TEXT NOT NULL,
            mix_or_version TEXT NOT NULL DEFAULT '',
            track_kind TEXT NOT NULL DEFAULT 'RELEASED',
            max_rating INTEGER NOT NULL DEFAULT 0,
            duration_sec INTEGER,
            preview_url TEXT NOT NULL DEFAULT '',
            soulseek_query TEXT NOT NULL DEFAULT '',
            download_state TEXT NOT NULL DEFAULT 'NOT_QUEUED',
            downloaded_rel_path TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
          );
        ''');
        await database.execute('''
          CREATE TABLE device_files (
            set_id TEXT PRIMARY KEY,
            local_uri TEXT NOT NULL,
            file_size INTEGER NOT NULL DEFAULT 0,
            mtime_ns INTEGER NOT NULL DEFAULT 0,
            fast_hash TEXT NOT NULL DEFAULT ''
          );
        ''');
      },
    );
    return _db!;
  }

  Future<void> upsertSets(List<MixSet> items, {bool dirty = false}) async {
    final d = await db;
    final batch = d.batch();
    for (final s in items) {
      final m = s.toMap();
      m['dirty'] = dirty ? 1 : 0;
      batch.insert('sets', m, conflictAlgorithm: ConflictAlgorithm.replace);
    }
    await batch.commit(noResult: true);
  }

  Future<List<MixSet>> listSets() async {
    final d = await db;
    final rows = await d.query('sets', orderBy: 'updated_at DESC');
    return rows.map(MixSet.fromJson).toList();
  }

  Future<void> upsertMarks(List<Mark> items, {bool dirty = false}) async {
    final d = await db;
    final batch = d.batch();
    for (final m in items) {
      final row = m.toMap();
      row['dirty'] = dirty ? 1 : 0;
      batch.insert('marks', row, conflictAlgorithm: ConflictAlgorithm.replace);
    }
    await batch.commit(noResult: true);
  }

  Future<List<Mark>> listMarks({String? setId}) async {
    final d = await db;
    final rows = await d.query(
      'marks',
      where: setId != null ? 'set_id = ?' : null,
      whereArgs: setId != null ? [setId] : null,
      orderBy: 'rating DESC, start_sec ASC',
    );
    return rows.map(Mark.fromJson).toList();
  }

  Future<void> upsertTracks(List<Track> items) async {
    final d = await db;
    final batch = d.batch();
    for (final t in items) {
      batch.insert('tracks', t.toMap(), conflictAlgorithm: ConflictAlgorithm.replace);
    }
    await batch.commit(noResult: true);
  }

  Future<List<Track>> listTracks() async {
    final d = await db;
    final rows = await d.query('tracks', orderBy: 'max_rating DESC, canonical_artist ASC');
    return rows.map(Track.fromJson).toList();
  }

  Future<void> saveLocalDeviceFile(String setId, String localUri, {int size = 0}) async {
    final d = await db;
    await d.insert(
      'device_files',
      {'set_id': setId, 'local_uri': localUri, 'file_size': size, 'mtime_ns': 0, 'fast_hash': ''},
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  Future<String?> getLocalDeviceFile(String setId) async {
    final d = await db;
    final rows = await d.query('device_files', where: 'set_id = ?', whereArgs: [setId]);
    if (rows.isEmpty) return null;
    return rows.first['local_uri'] as String?;
  }

  Future<void> clearDirtyFlags() async {
    final d = await db;
    await d.update('sets', {'dirty': 0});
    await d.update('marks', {'dirty': 0});
  }

  Future<void> close() async {
    await _db?.close();
    _db = null;
  }
}
