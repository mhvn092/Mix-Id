import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:mix_id_client/data/local_store.dart';
import 'package:mix_id_client/main.dart';
import 'package:mix_id_client/models/mix_models.dart';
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

void main() {
  testWidgets('MixIdApp renders tabs and logs offline timestamp mark', (WidgetTester tester) async {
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
    await store.close();
  });
}
