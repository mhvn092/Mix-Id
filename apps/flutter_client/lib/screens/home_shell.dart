import 'package:flutter/material.dart';

import '../state/app_controller.dart';
import 'downloads_screen.dart';
import 'sets_screen.dart';
import 'settings_screen.dart';
import 'verify_screen.dart';

class HomeShell extends StatefulWidget {
  final AppController ctrl;
  const HomeShell({super.key, required this.ctrl});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.ctrl,
      builder: (context, _) {
        final pages = [
          SetsScreen(ctrl: widget.ctrl),
          VerifyScreen(ctrl: widget.ctrl),
          DownloadsScreen(ctrl: widget.ctrl),
          SettingsScreen(ctrl: widget.ctrl),
        ];
        final isWide = MediaQuery.of(context).size.width >= 760;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Mix-ID'),
            actions: [
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8),
                child: Chip(
                  avatar: Icon(
                    widget.ctrl.engineOnline ? Icons.cloud_done : Icons.offline_bolt,
                    size: 16,
                  ),
                  label: Text(widget.ctrl.engineOnline ? 'Engine Online' : 'Offline / Direct'),
                ),
              ),
              IconButton(
                tooltip: 'Sync with Google Sheets',
                onPressed: widget.ctrl.busy ? null : widget.ctrl.syncAll,
                icon: widget.ctrl.busy
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.sync),
              ),
            ],
          ),
          body: Row(
            children: [
              if (isWide)
                NavigationRail(
                  selectedIndex: _index,
                  onDestinationSelected: (i) => setState(() => _index = i),
                  labelType: NavigationRailLabelType.all,
                  destinations: const [
                    NavigationRailDestination(icon: Icon(Icons.library_music), label: Text('Sets')),
                    NavigationRailDestination(icon: Icon(Icons.hearing), label: Text('Verify')),
                    NavigationRailDestination(icon: Icon(Icons.download), label: Text('Soulseek')),
                    NavigationRailDestination(icon: Icon(Icons.settings), label: Text('Settings')),
                  ],
                ),
              Expanded(child: pages[_index]),
            ],
          ),
          bottomNavigationBar: isWide
              ? null
              : NavigationBar(
                  selectedIndex: _index,
                  onDestinationSelected: (i) => setState(() => _index = i),
                  destinations: const [
                    NavigationDestination(icon: Icon(Icons.library_music), label: Text('Sets')),
                    NavigationDestination(icon: Icon(Icons.hearing), label: Text('Verify')),
                    NavigationDestination(icon: Icon(Icons.download), label: Text('Soulseek')),
                    NavigationDestination(icon: Icon(Icons.settings), label: Text('Settings')),
                  ],
                ),
        );
      },
    );
  }
}
