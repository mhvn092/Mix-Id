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
        useMaterial3: true,
        brightness: Brightness.dark,
        scaffoldBackgroundColor: const Color(0xFF10131D),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFFA0C9FF),
          onPrimary: Color(0xFF00325A),
          primaryContainer: Color(0xFF6194CF),
          secondary: Color(0xFF91D0E0),
          onSecondary: Color(0xFF003640),
          secondaryContainer: Color(0xFF005361),
          tertiary: Color(0xFFF4BE5C),
          onTertiary: Color(0xFF422C00),
          surface: Color(0xFF10131D),
          onSurface: Color(0xFFE0E2F0),
          surfaceContainerLowest: Color(0xFF0B0E17),
          surfaceContainerLow: Color(0xFF181B25),
          surfaceContainer: Color(0xFF1C1F2A),
          surfaceContainerHigh: Color(0xFF272A34),
          surfaceContainerHighest: Color(0xFF32343F),
          outline: Color(0xFF8C919B),
          outlineVariant: Color(0xFF424750),
          error: Color(0xFFFFB4AB),
          onError: Color(0xFF690005),
          errorContainer: Color(0xFF4C1D24),
        ),
        appBarTheme: const AppBarTheme(
          backgroundColor: Color(0xFF0B0E17),
          foregroundColor: Color(0xFFE0E2F0),
          elevation: 0,
        ),
        cardTheme: CardThemeData(
          color: const Color(0xFF181B25),
          elevation: 0,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
            side: const BorderSide(color: Color(0xFF424750), width: 1),
          ),
        ),
        navigationRailTheme: const NavigationRailThemeData(
          backgroundColor: Color(0xFF0B0E17),
          indicatorColor: Color(0xFF272A34),
        ),
        navigationBarTheme: const NavigationBarThemeData(
          backgroundColor: Color(0xFF0B0E17),
          indicatorColor: Color(0xFF272A34),
        ),
        chipTheme: ChipThemeData(
          backgroundColor: const Color(0xFF1C1F2A),
          selectedColor: const Color(0xFF255E96),
          side: const BorderSide(color: Color(0xFF424750)),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(999)),
        ),
      ),
      home: HomeShell(ctrl: widget.controller),
    );
  }
}
