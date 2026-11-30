import 'dart:ui' show AppExitResponse;

import 'package:flutter/material.dart';

import 'screens/home_shell.dart';
import 'state/app_controller.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final ctrl = AppController();
  await ctrl.initialize();
  runApp(MixIdApp(controller: ctrl));
}

class MixIdApp extends StatefulWidget {
  final AppController controller;
  const MixIdApp({super.key, required this.controller});

  @override
  State<MixIdApp> createState() => _MixIdAppState();
}

class _MixIdAppState extends State<MixIdApp> {
  AppLifecycleListener? _lifecycle;

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(
      onExitRequested: () async {
        await widget.controller.shutdown();
        return AppExitResponse.exit;
      },
    );
  }

  @override
  void dispose() {
    _lifecycle?.dispose();
    super.dispose();
  }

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
      home: HomeShell(ctrl: widget.controller),
    );
  }
}
