import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:mix_id_client/data/local_store.dart';
import 'package:mix_id_client/main.dart';
import 'package:mix_id_client/models/mix_models.dart';
import 'package:mix_id_client/screens/set_detail_screen.dart';
import 'package:mix_id_client/services/engine_client.dart';
import 'package:mix_id_client/state/app_controller.dart';

class _InMemoryTestStore extends LocalStore {
  final List<MixSet> _sets = [];
  final List<Mark> _marks = [];
  final List<Track> _tracks = [];

  @override
  Future<void> upsertSets(List<MixSet> items, {bool dirty = false}) async {
    _sets.addAll(items);
  }

  @override
  Future<List<MixSet>> listSets() async => List.of(_sets);

  @override
  Future<void> upsertMarks(List<Mark> items, {bool dirty = false}) async {
    _marks.addAll(items);
  }

  @override
  Future<List<Mark>> listMarks({String? setId}) async => List.of(_marks);

  @override
  Future<void> upsertTracks(List<Track> items) async {
    _tracks.addAll(items);
  }

  @override
  Future<List<Track>> listTracks() async => List.of(_tracks);

  @override
  Future<void> close() async {}
}

class _OnlineTestController extends AppController {
  _OnlineTestController(EngineClient engine) : super(engine: engine) {
    engineOnline = true;
  }

  @override
  Future<void> refreshFromEngine() async {}
}

void main() {
  testWidgets('MixIdApp renders tabs and logs offline timestamp mark',
      (WidgetTester tester) async {
    final store = _InMemoryTestStore();
    final ctrl = AppController(store: store);
    await ctrl.addSet('Test Boiler Room Set');

    await tester.pumpWidget(MixIdApp(controller: ctrl));
    await tester.pumpAndSettle();

    expect(find.text('Sets'), findsWidgets);
    expect(find.text('Verify'), findsWidgets);
    expect(find.text('Soulseek'), findsWidgets);
    expect(find.text('Settings'), findsWidgets);
    expect(find.text('Import Folder'), findsOneWidget);
    expect(find.text('Add File / URL'), findsOneWidget);
    expect(find.text('Test Boiler Room Set'), findsOneWidget);

    await tester.tap(find.text('Test Boiler Room Set'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).first, '12:34');
    await tester.tap(find.text('★★★'));
    await tester.pumpAndSettle();

    expect(ctrl.marks.length, 1);
    expect(ctrl.marks.first.rating, 3);
    expect(ctrl.marks.first.startSec, 12 * 60 + 34);
    final ratingControl = find.byTooltip('Change rating');
    await tester.ensureVisible(ratingControl);
    await tester.tap(ratingControl);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(PopupMenuItem<int>, '★'));
    await tester.pumpAndSettle();
    expect(ctrl.marks.single.rating, 1);
    await store.close();
  });

  testWidgets('Set marks expose preview sources and queue a confirmed OK track',
      (tester) async {
    var state = 'NOT_QUEUED';
    final track = {
      'track_id': 'track',
      'canonical_artist': 'Artist',
      'canonical_title': 'Title',
      'soulseek_query': 'Artist - Title',
    };
    final payload = {
      'set': {'set_id': 'set', 'title': 'Test Set'},
      'marks_with_candidates': [
        {
          'mark': {
            'mark_id': 'confirmed',
            'set_id': 'set',
            'status': 'CONFIRMED',
            'rating': 0,
            'confirmed_track_id': 'track',
          },
          'confirmed_track': track,
        },
        {
          'mark': {
            'mark_id': 'unknown',
            'set_id': 'set',
            'status': 'PENDING',
            'start_sec': 60
          },
        },
      ],
    };
    final engine = EngineClient(client: MockClient((request) async {
      if (request.method == 'PATCH') {
        expect(request.url.path, '/tracks/track');
        state = (jsonDecode(request.body) as Map)['download_state'] as String;
        return http.Response('{}', 200);
      }
      expect(request.url.path, '/sets/set');
      track['download_state'] = state;
      return http.Response(jsonEncode(payload), 200);
    }));
    final controller = _OnlineTestController(engine);
    final set = MixSet.fromJson({'set_id': 'set', 'title': 'Test Set'});
    await tester.pumpWidget(
        MaterialApp(home: SetDetailScreen(ctrl: controller, setItem: set)));
    await tester.pumpAndSettle();

    expect(find.byTooltip('Play track preview'), findsOneWidget);
    expect(find.byTooltip('Play mix clip'), findsOneWidget);
    final queue = find.widgetWithText(OutlinedButton, 'Queue');
    await tester.ensureVisible(queue);
    await tester.tap(queue);
    await tester.pumpAndSettle();
    expect(state, 'QUEUED');
    expect(find.text('CONFIRMED • QUEUED'), findsOneWidget);
  });
}
