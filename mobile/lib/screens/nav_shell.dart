import 'package:flutter/material.dart';
import '../models/farmer_profile.dart';
import '../services/profile_service.dart';
import '../services/api_service.dart';
import '../services/app_events.dart';
import 'home_screen.dart';
import 'advisories_screen.dart';
import 'profile_screen.dart';

/// Main navigation shell — owns the AppBar and bottom nav.
/// Three tabs: Voicebot · Advisories · Profile.
/// Language toggle in AppBar flips all screen language instantly.
class NavShell extends StatefulWidget {
  final FarmerProfile profile;
  final bool firstRun;

  const NavShell({super.key, required this.profile, this.firstRun = false});

  @override
  State<NavShell> createState() => _NavShellState();
}

class _NavShellState extends State<NavShell> {
  int _tab = 0;
  late FarmerProfile _profile;

  static const _green = Color(0xFF2D6A4F);

  @override
  void initState() {
    super.initState();
    _profile = widget.profile;
    // Heal the voicebot's profile copy: syncs made offline reach Firestore
    // automatically, but the voicebot's GCS copy is plain HTTP — re-push it
    // on every launch so it can't stay stale for long.
    ApiService().syncProfile(_profile).ignore();
    AppEvents.setUser(_profile.uid, _profile.language);
    AppEvents.log('app_open', tag: _profile.language);
    AppEvents.screen('vaani');
  }

  /// Flip language and persist to Firestore + voicebot.
  void _toggleLanguage() {
    setState(() {
      _profile.language = _profile.language == 'ta' ? 'en' : 'ta';
    });
    AppEvents.log('lang_toggle', tag: _profile.language);
    ProfileService.save(_profile).ignore();
    ApiService().syncProfile(_profile).ignore();
  }

  /// Called by ProfileScreen when the user saves other profile fields.
  void _onProfileUpdated(FarmerProfile updated) {
    setState(() => _profile = updated);
  }

  bool get _isTamil => _profile.language == 'ta';

  String get _tabTitle {
    switch (_tab) {
      case 0: return _isTamil ? 'வாணி' : 'Vaani';
      case 1: return _isTamil ? 'அறிவுரைகள்' : 'Advisories';
      case 2: return _isTamil ? 'சுயவிவரம்' : 'Profile';
      default: return 'AgriLens';
    }
  }

  @override
  Widget build(BuildContext context) {
    final name = _profile.name;

    return Scaffold(
      // ── Shared AppBar ──────────────────────────────────────────────────────
      appBar: AppBar(
        backgroundColor: _green,
        foregroundColor: Colors.white,
        elevation: 0,
        title: Row(children: [
          const Icon(Icons.eco_rounded, size: 20),
          const SizedBox(width: 8),
          Text(_tabTitle,
              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
          if (name != null && name.isNotEmpty) ...[
            const SizedBox(width: 6),
            Text('· $name',
                style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.normal,
                    color: Colors.white70)),
          ],
        ]),
        actions: [
          // Language toggle pill — always visible
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: GestureDetector(
              onTap: _toggleLanguage,
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 200),
                padding:
                    const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
                decoration: BoxDecoration(
                  border: Border.all(color: Colors.white60),
                  borderRadius: BorderRadius.circular(20),
                  color: Colors.white12,
                ),
                child: Text(
                  _isTamil ? 'தமிழ் | EN' : 'TA | Eng',
                  style: const TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 0.5),
                ),
              ),
            ),
          ),
        ],
      ),

      // ── Tab body — IndexedStack keeps chat history alive ───────────────────
      body: IndexedStack(
        index: _tab,
        children: [
          HomeScreen(
            profile: _profile,
            firstRun: widget.firstRun,
            onGoToProfile: () => setState(() => _tab = 2),
          ),
          // Key on the crop list so editing crops rebuilds this tab and
          // refetches market prices. The profile is mutated in place, so a
          // value-derived key is the reliable change signal (didUpdateWidget
          // would compare the list to itself).
          AdvisoriesScreen(
            key: ValueKey('adv:${_profile.primaryCrops.join(",")}'),
            profile: _profile,
          ),
          ProfileScreen(
            profile: _profile,
            onProfileUpdated: _onProfileUpdated,
            onLanguageChanged: _toggleLanguage,
          ),
        ],
      ),

      // ── Bottom navigation ─────────────────────────────────────────────────
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) {
          setState(() => _tab = i);
          final screen = const ['vaani', 'advisories', 'profile'][i];
          AppEvents.log('tab_view', tag: screen);
          AppEvents.screen(screen);
        },
        backgroundColor: Colors.white,
        indicatorColor: const Color(0xFFD1F0D9),
        labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        destinations: [
          NavigationDestination(
            icon:         const Icon(Icons.mic_none_rounded),
            selectedIcon: const Icon(Icons.mic_rounded),
            label:        _isTamil ? 'வாணி' : 'Vaani',
          ),
          NavigationDestination(
            icon:         const Icon(Icons.cloud_outlined),
            selectedIcon: const Icon(Icons.cloud_rounded),
            label:        _isTamil ? 'அறிவுரைகள்' : 'Advisories',
          ),
          NavigationDestination(
            icon:         const Icon(Icons.person_outline_rounded),
            selectedIcon: const Icon(Icons.person_rounded),
            label:        _isTamil ? 'சுயவிவரம்' : 'Profile',
          ),
        ],
      ),
    );
  }
}
