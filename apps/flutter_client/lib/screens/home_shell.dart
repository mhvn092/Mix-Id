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
        final reviewCount = widget.ctrl.marks.where((m) => m.status == 'NEEDS_REVIEW').length;
        final queuedCount = widget.ctrl.tracks.where((t) => t.downloadState == 'QUEUED').length;
        final pages = [
          SetsScreen(ctrl: widget.ctrl),
          VerifyScreen(ctrl: widget.ctrl),
          DownloadsScreen(ctrl: widget.ctrl),
          SettingsScreen(ctrl: widget.ctrl),
        ];
        final isWide = MediaQuery.of(context).size.width >= 760;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Mix-ID Studio'),
            actions: [
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 6),
                child: ActionChip(
                  avatar: Icon(
                    widget.ctrl.engineOnline ? Icons.cloud_done : Icons.offline_bolt,
                    size: 16,
                  ),
                  label: Text(
                    widget.ctrl.engineOnline
                        ? (widget.ctrl.engineManaged ? 'Bundled Engine' : 'Engine Online')
                        : 'Offline • Retry',
                  ),
                  onPressed: widget.ctrl.retryEngine,
                ),
              ),
              IconButton(
                tooltip: 'Refresh from Engine',
                onPressed: widget.ctrl.refreshFromEngine,
                icon: const Icon(Icons.refresh),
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
          body: Column(
            children: [
              if (widget.ctrl.errorBanner.isNotEmpty)
                Material(
                  color: Colors.red.shade900.withAlpha(110),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                    child: Row(
                      children: [
                        const Icon(Icons.error_outline, color: Colors.redAccent),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            widget.ctrl.errorBanner,
                            style: const TextStyle(color: Colors.white),
                          ),
                        ),
                        TextButton(
                          onPressed: widget.ctrl.clearError,
                          child: const Text('Dismiss'),
                        ),
                      ],
                    ),
                  ),
                ),
              Expanded(
                child: Row(
                  children: [
                    if (isWide)
                      NavigationRail(
                        selectedIndex: _index,
                        onDestinationSelected: (i) => setState(() => _index = i),
                        labelType: NavigationRailLabelType.all,
                        destinations: [
                          const NavigationRailDestination(
                            icon: Icon(Icons.library_music),
                            label: Text('Sets'),
                          ),
                          NavigationRailDestination(
                            icon: Badge(
                              isLabelVisible: reviewCount > 0,
                              label: Text('$reviewCount'),
                              child: const Icon(Icons.hearing),
                            ),
                            label: const Text('Verify'),
                          ),
                          NavigationRailDestination(
                            icon: Badge(
                              isLabelVisible: queuedCount > 0,
                              label: Text('$queuedCount'),
                              child: const Icon(Icons.download),
                            ),
                            label: const Text('Soulseek'),
                          ),
                          const NavigationRailDestination(
                            icon: Icon(Icons.settings),
                            label: Text('Settings'),
                          ),
                        ],
                      ),
                    Expanded(child: pages[_index]),
                  ],
                ),
              ),
            ],
          ),
          bottomNavigationBar: isWide
              ? null
              : NavigationBar(
                  selectedIndex: _index,
                  onDestinationSelected: (i) => setState(() => _index = i),
                  destinations: [
                    const NavigationDestination(icon: Icon(Icons.library_music), label: 'Sets'),
                    NavigationDestination(
                      icon: Badge(
                        isLabelVisible: reviewCount > 0,
                        label: Text('$reviewCount'),
                        child: const Icon(Icons.hearing),
                      ),
                      label: 'Verify',
                    ),
                    NavigationDestination(
                      icon: Badge(
                        isLabelVisible: queuedCount > 0,
                        label: Text('$queuedCount'),
                        child: const Icon(Icons.download),
                      ),
                      label: 'Soulseek',
                    ),
                    const NavigationDestination(icon: Icon(Icons.settings), label: 'Settings'),
                  ],
                ),
        );
      },
    );
  }
}
