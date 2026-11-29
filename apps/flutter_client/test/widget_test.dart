import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:mix_id_client/data/local_store.dart';
import 'package:mix_id_client/main.dart';
import 'package:mix_id_client/state/app_controller.dart';

void main() {
  testWidgets('MixIdApp renders tabs and logs offline timestamp mark', (WidgetTester tester) async {
    final store = LocalStore(overridePath: ':memory:');
    final ctrl = AppController(store: store);
    await ctrl.addSet('Test Boiler Room Set');

    await tester.pumpWidget(MixIdApp(controller: ctrl));
    await tester.pumpAndSettle();

    expect(find.text('Sets'), findsWidgets);
    expect(find.text('Verify'), findsWidgets);
    expect(find.text('Soulseek'), findsWidgets);
    expect(find.text('Settings'), findsWidgets);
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
