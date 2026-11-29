import 'package:flutter/material.dart';

import 'screens/home_shell.dart';
import 'state/app_controller.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final ctrl = AppController();
  await ctrl.initialize();
  runApp(MixIdApp(controller: ctrl));
}

class MixIdApp extends StatelessWidget {
  final AppController controller;
  const MixIdApp({super.key, required this.controller});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Mix-ID',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF7C5CFF),
          brightness: Brightness.dark,
        ),
        useMaterial3: true,
      ),
      home: HomeShell(ctrl: controller),
    );
  }
}
