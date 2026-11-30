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
          primary: Color(0xFF3B82F6),
          onPrimary: Colors.white,
          primaryContainer: Color(0xFF1D4ED8),
          onPrimaryContainer: Colors.white,
          secondary: Color(0xFF38BDF8),
          onSecondary: Color(0xFF081418),
          secondaryContainer: Color(0xFF0E7490),
          onSecondaryContainer: Colors.white,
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
          selectedColor: const Color(0xFF2563EB),
          labelStyle: const TextStyle(color: Color(0xFFE0E2F0)),
          secondaryLabelStyle: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600),
          side: const BorderSide(color: Color(0xFF424750)),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(999)),
        ),
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
            backgroundColor: const Color(0xFF2563EB),
            foregroundColor: Colors.white,
          ),
        ),
      ),
      home: HomeShell(ctrl: widget.controller),
    );
  }
}
