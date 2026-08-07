import 'dart:async';

import 'package:firebase_analytics/firebase_analytics.dart';

import 'api_service.dart';

/// UI telemetry, sent to TWO sinks from one call site:
///
///  1. Our research pipeline (/app_events → metrics/{env}/ JSONL) — the
///     source of truth for the paper: joinable with server latencies/tokens,
///     demo/prod separated, raw and exportable.
///  2. Firebase Analytics — visual dashboards (DAU, retention, funnels) in
///     the Firebase console. Covered by consent form v3 (Google processes a
///     device identifier and usage events, possibly outside India).
///
/// Event shape is name + numbers only — no free text, so nothing personally
/// identifying can be logged to either sink. GA event names get an "al_"
/// prefix because Firebase reserves names like app_open for its own
/// auto-collected events.
///
/// Known limitation (documented): events buffered for our pipeline while
/// fully offline are lost if the app is killed before signal returns —
/// acceptable for UI metrics; the critical voice metrics are server-side.
/// (Firebase Analytics has its own on-device queue and is unaffected.)
class AppEvents {
  static final List<Map<String, dynamic>> _buffer = [];
  static Timer? _timer;
  static bool _flushing = false;

  /// Call once after login — ties GA sessions to the pseudonymous Firebase
  /// uid (Google's own identifier, per consent) and records the UI language.
  static void setUser(String uid, String language) {
    try {
      final ga = FirebaseAnalytics.instance;
      if (uid.isNotEmpty) ga.setUserId(id: uid);
      ga.setUserProperty(name: 'app_language', value: language);
    } catch (_) {
      // Analytics unavailable (e.g. tests) — never break the app for telemetry.
    }
  }

  /// Log a screen for GA's built-in screen reports (Vaani/Advisories/Profile).
  static void screen(String name) {
    try {
      FirebaseAnalytics.instance.logScreenView(screenName: name);
    } catch (_) {}
  }

  static void log(String name, {int? ms, int? n, String? tag}) {
    // Sink 1: research pipeline (batched)
    _buffer.add({
      'name': name,
      if (ms != null) 'ms': ms,
      if (n != null) 'n': n,
      if (tag != null) 'tag': tag,
    });
    _timer ??= Timer.periodic(const Duration(seconds: 30), (_) => flush());
    if (_buffer.length >= 20) flush();

    // Sink 2: Firebase Analytics (fire-and-forget, its own offline queue)
    try {
      FirebaseAnalytics.instance.logEvent(name: 'al_$name', parameters: {
        if (ms != null) 'ms': ms,
        if (n != null) 'n': n,
        if (tag != null) 'tag': tag,
      });
    } catch (_) {}
  }

  static Future<void> flush() async {
    if (_flushing || _buffer.isEmpty) return;
    _flushing = true;
    final batch = List<Map<String, dynamic>>.from(_buffer);
    _buffer.clear();
    try {
      await ApiService().sendAppEvents(batch);
    } catch (_) {
      // Network unavailable — put them back (capped) and retry next flush.
      _buffer.insertAll(0, batch);
      if (_buffer.length > 200) _buffer.removeRange(200, _buffer.length);
    } finally {
      _flushing = false;
    }
  }
}
