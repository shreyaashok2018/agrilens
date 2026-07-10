import 'dart:async';

import 'api_service.dart';

/// Lightweight UI telemetry for the research paper — our own consented,
/// anonymized pipeline instead of Google Analytics (which collects device
/// identifiers our DPDPA consent doesn't cover).
///
/// Events buffer in memory and flush as one batch every 30s (or at 20
/// events). Shape is name + numbers only — no free text, so nothing
/// personally identifying can be logged. The backend routes them into the
/// same metrics/{env}/ log as server metrics, demo/prod separation included.
///
/// Known limitation (documented): events buffered while fully offline are
/// lost if the app is killed before signal returns — acceptable for UI
/// metrics; the critical voice metrics are recorded server-side.
class AppEvents {
  static final List<Map<String, dynamic>> _buffer = [];
  static Timer? _timer;
  static bool _flushing = false;

  static void log(String name, {int? ms, int? n, String? tag}) {
    _buffer.add({
      'name': name,
      if (ms != null) 'ms': ms,
      if (n != null) 'n': n,
      if (tag != null) 'tag': tag,
    });
    _timer ??= Timer.periodic(const Duration(seconds: 30), (_) => flush());
    if (_buffer.length >= 20) flush();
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
