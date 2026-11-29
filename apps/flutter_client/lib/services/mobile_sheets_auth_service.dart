import 'package:extension_google_sign_in_as_googleapis_auth/extension_google_sign_in_as_googleapis_auth.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:googleapis/drive/v3.dart' as drive;
import 'package:googleapis/sheets/v4.dart' as sheets;

import '../models/mix_models.dart';

/// Native Android OAuth + direct Google Sheets v4 / Drive snippet streaming when off home Wi-Fi.
class MobileSheetsAuthService {
  static const scopes = <String>[
    sheets.SheetsApi.spreadsheetsScope,
    drive.DriveApi.driveFileScope,
    'https://www.googleapis.com/auth/youtube.readonly',
  ];

  final GoogleSignIn _googleSignIn = GoogleSignIn(scopes: scopes);
  GoogleSignInAccount? currentAccount;

  Future<GoogleSignInAccount?> trySilentSignIn() async {
    try {
      currentAccount = await _googleSignIn.signInSilently();
      return currentAccount;
    } catch (_) {
      return null;
    }
  }

  Future<GoogleSignInAccount?> signIn() async {
    currentAccount = await _googleSignIn.signIn();
    return currentAccount;
  }

  Future<void> signOut() async {
    await _googleSignIn.signOut();
    currentAccount = null;
  }

  Future<Map<String, String>?> getAuthHeaders() async {
    final acc = currentAccount ?? await trySilentSignIn();
    return acc?.authHeaders;
  }

  String driveSnippetDownloadUrl(String driveFileId) =>
      'https://www.googleapis.com/drive/v3/files/$driveFileId?alt=media';

  Future<String> createMixIdSpreadsheet() async {
    final client = await _googleSignIn.authenticatedClient();
    if (client == null) throw Exception('Not signed in to Google.');
    final api = sheets.SheetsApi(client);
    final created = await api.spreadsheets.create(
      sheets.Spreadsheet(
        properties: sheets.SpreadsheetProperties(title: 'Mix-ID Database'),
        sheets: [
          for (final tab in ['Sets', 'Marks', 'Candidates', 'Tracks', 'SetTracklists'])
            sheets.Sheet(properties: sheets.SheetProperties(title: tab)),
        ],
      ),
    );
    return created.spreadsheetId ?? '';
  }

  Future<(List<MixSet>, List<Mark>, List<Track>)> syncDirectlyWithSheets({
    required String spreadsheetId,
    required List<MixSet> localSets,
    required List<Mark> localMarks,
  }) async {
    final client = await _googleSignIn.authenticatedClient();
    if (client == null) throw Exception('Not signed in to Google.');
    final api = sheets.SheetsApi(client);

    final resp = await api.spreadsheets.values.batchGet(
      spreadsheetId,
      ranges: ['Sets!A2:Z', 'Marks!A2:Z', 'Tracks!A2:Z'],
    );
    final vrs = resp.valueRanges ?? [];
    final remoteSets = vrs.isNotEmpty && vrs[0].values != null
        ? vrs[0].values!.where((r) => r.isNotEmpty).map(MixSet.fromSheetRow).toList()
        : <MixSet>[];
    final remoteMarks = vrs.length > 1 && vrs[1].values != null
        ? vrs[1].values!.where((r) => r.isNotEmpty).map(Mark.fromSheetRow).toList()
        : <Mark>[];
    final remoteTracks = vrs.length > 2 && vrs[2].values != null
        ? vrs[2].values!.where((r) => r.isNotEmpty).map(Track.fromSheetRow).toList()
        : <Track>[];

    // LWW merge Sets and Marks
    final mergedSets = {for (final s in remoteSets) s.setId: s};
    for (final s in localSets) {
      final rem = mergedSets[s.setId];
      if (rem == null || s.updatedAt.compareTo(rem.updatedAt) > 0) {
        mergedSets[s.setId] = s;
      }
    }
    final mergedMarks = {for (final m in remoteMarks) m.markId: m};
    for (final m in localMarks) {
      final rem = mergedMarks[m.markId];
      if (rem == null || m.updatedAt.compareTo(rem.updatedAt) > 0) {
        mergedMarks[m.markId] = m;
      }
    }

    await api.spreadsheets.values.batchUpdate(
      sheets.BatchUpdateValuesRequest(
        valueInputOption: 'RAW',
        data: [
          sheets.ValueRange(
            range: 'Sets!A1',
            values: [
              MixSet.headers,
              ...mergedSets.values.map((s) => s.toSheetRow()),
            ],
          ),
          sheets.ValueRange(
            range: 'Marks!A1',
            values: [
              Mark.headers,
              ...mergedMarks.values.map((m) => m.toSheetRow()),
            ],
          ),
        ],
      ),
      spreadsheetId,
    );

    return (
      mergedSets.values.toList(),
      mergedMarks.values.toList(),
      remoteTracks,
    );
  }
}
