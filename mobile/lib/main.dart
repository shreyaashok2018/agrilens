import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'dart:ui' as ui;

import 'firebase_options.dart';
import 'models/farmer_profile.dart';
import 'services/profile_service.dart';
import 'screens/auth_screen.dart';
import 'screens/nav_shell.dart';
import 'screens/onboarding_screen.dart';

// Global: show error on screen instead of blank white page.
void _showError(String message) {
  runApp(MaterialApp(
    home: Scaffold(
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: SelectableText(
          message,
          style: const TextStyle(
              fontSize: 11, fontFamily: 'monospace', color: Colors.red),
        ),
      ),
    ),
  ));
}

void main() async {
  WidgetsFlutterBinding.ensureInitialized();

  // On web: catch ALL uncaught errors and show them on screen.
  // This converts the silent blank white page into readable error text.
  if (kIsWeb) {
    FlutterError.onError = (details) {
      _showError('FlutterError:\n${details.exception}\n\n${details.stack}');
    };
    ui.PlatformDispatcher.instance.onError = (error, stack) {
      _showError('Uncaught error:\n$error\n\n$stack');
      return true;
    };
  }

  try {
    await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);
  } catch (e, st) {
    _showError('Firebase init failed:\n$e\n\n$st');
    return;
  }

  // Offline robustness: keep Firestore data on-device. Reads work from the
  // local cache without network, and writes made offline are queued and
  // synced automatically when connectivity returns — critical on rural
  // farms with patchy signal. (Default on Android/iOS; must be explicitly
  // enabled for web.)
  try {
    FirebaseFirestore.instance.settings = const Settings(
      persistenceEnabled: true,
      cacheSizeBytes: Settings.CACHE_SIZE_UNLIMITED,
    );
  } catch (_) {
    // Persistence unavailable (e.g. unsupported browser) — app still works online.
  }

  runApp(const AgriLensApp());
}

class AgriLensApp extends StatelessWidget {
  const AgriLensApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AgriLens',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF2D6A4F),
          brightness: Brightness.light,
        ),
        // GoogleFonts removed — caused potential web init crash; use system fonts.
        // textTheme: GoogleFonts.notoSansTamilTextTheme(),
        useMaterial3: true,
        navigationBarTheme: const NavigationBarThemeData(
          indicatorColor: Color(0xFFD1F0D9),
        ),
      ),
      home: const AuthGate(),
      // Named route used by OnboardingScreen on completion
      routes: {
        '/home': (ctx) {
          final args = ModalRoute.of(ctx)?.settings.arguments as Map<String, dynamic>? ?? {};
          return NavShell(
            profile:  args['profile']  as FarmerProfile? ?? FarmerProfile.empty(''),
            firstRun: args['firstRun'] as bool? ?? false,
          );
        },
      },
    );
  }
}

// ── Auth + profile gate ───────────────────────────────────────────────────────

/// Routing logic:
///   not logged in        → AuthScreen (username/password)
///   logged in, loading   → splash spinner
///   profile incomplete   → OnboardingScreen
///   profile complete     → NavShell (chat + profile tabs)
class AuthGate extends StatelessWidget {
  const AuthGate({super.key});

  @override
  Widget build(BuildContext context) {
    return StreamBuilder<User?>(
      stream: FirebaseAuth.instance.authStateChanges(),
      builder: (ctx, authSnap) {
        if (authSnap.connectionState == ConnectionState.waiting) {
          return const _Splash();
        }
        if (!authSnap.hasData || authSnap.data == null) {
          return const AuthScreen();
        }
        // Use a StatefulWidget keyed by uid so the Future is created ONCE
        // in initState and never re-created on subsequent builds.
        // Without this, every rebuild of AuthGate (triggered by MediaQuery
        // changes, keyboard appearing on web, etc.) would create a new Future,
        // causing FutureBuilder to reset → _Splash → NavShell unmounts → all
        // State disposed → farmer loses unsaved chip selections.
        return _ProfileLoader(key: ValueKey(authSnap.data!.uid), uid: authSnap.data!.uid);
      },
    );
  }
}

/// Loads the farmer's profile once and renders NavShell or OnboardingScreen.
/// Keeping the Future in [State] ensures FutureBuilder never resets due to
/// parent rebuilds — the cached [FarmerProfile] stays alive the whole session.
class _ProfileLoader extends StatefulWidget {
  final String uid;
  const _ProfileLoader({required super.key, required this.uid});

  @override
  State<_ProfileLoader> createState() => _ProfileLoaderState();
}

class _ProfileLoaderState extends State<_ProfileLoader> {
  late Future<FarmerProfile?> _future;

  @override
  void initState() {
    super.initState();
    _future = ProfileService.load(widget.uid);
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<FarmerProfile?>(
      future: _future,
      builder: (ctx, profSnap) {
        if (profSnap.connectionState == ConnectionState.waiting) {
          return const _Splash();
        }
        // A FAILED load must not be treated as "new farmer" — that would
        // send an existing farmer back through onboarding (and their next
        // save would overwrite the real profile). Offer a retry instead.
        if (profSnap.hasError) {
          return _LoadError(
            onRetry: () => setState(() {
              _future = ProfileService.load(widget.uid);
            }),
          );
        }
        final profile = profSnap.data;
        // Only a confirmed "no document / not completed" goes to onboarding.
        if (profile == null || !profile.profileComplete) {
          return OnboardingScreen(uid: widget.uid);
        }
        return NavShell(profile: profile);
      },
    );
  }
}

class _LoadError extends StatelessWidget {
  final VoidCallback onRetry;
  const _LoadError({required this.onRetry});

  @override
  Widget build(BuildContext context) {
    const green = Color(0xFF2D6A4F);
    return Scaffold(
      backgroundColor: const Color(0xFFF5F5F0),
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.wifi_off_rounded, color: Colors.black38, size: 48),
            const SizedBox(height: 16),
            const Text(
              'உங்கள் கணக்கை ஏற்ற முடியவில்லை.\nCould not load your account.',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 15, color: Colors.black54, height: 1.5),
            ),
            const SizedBox(height: 20),
            ElevatedButton.icon(
              onPressed: onRetry,
              style: ElevatedButton.styleFrom(
                backgroundColor: green, foregroundColor: Colors.white),
              icon: const Icon(Icons.refresh_rounded, size: 18),
              label: const Text('மீண்டும் முயற்சி / Retry'),
            ),
          ],
        ),
      ),
    );
  }
}

class _Splash extends StatelessWidget {
  const _Splash();

  @override
  Widget build(BuildContext context) {
    const green = Color(0xFF2D6A4F);
    return const Scaffold(
      backgroundColor: Color(0xFFF5F5F0),
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.eco_rounded, color: green, size: 56),
            SizedBox(height: 16),
            Text('AgriLens',
              style: TextStyle(fontSize: 28, fontWeight: FontWeight.bold, color: green)),
            SizedBox(height: 28),
            CircularProgressIndicator(color: green, strokeWidth: 2),
          ],
        ),
      ),
    );
  }
}
