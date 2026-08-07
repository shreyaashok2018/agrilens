import 'dart:async';
import 'dart:html' as html;
import 'dart:typed_data';

Future<String> tempPath(String filename) async =>
    throw UnsupportedError('No filesystem on web');

Future<Uint8List> readFile(String path) async =>
    throw UnsupportedError('No filesystem on web');

Future<void> writeFile(String path, Uint8List bytes) async =>
    throw UnsupportedError('No filesystem on web');

Future<void> deleteFile(String path) async {} // no-op

// ── Native TTS playback ────────────────────────────────────────────────────
// just_audio's web backend replayed the opening of each clip (its play()
// resolves before the clip ends and its buffering logic restarts short MP3s),
// so on web TTS bypasses it and drives the browser's <audio> element directly.

html.AudioElement? _ttsEl;
Completer<void>? _ttsDone;

/// Play [bytes] once via a native audio element; completes when playback ends
/// (or is stopped / blocked by the browser's autoplay policy).
Future<void> playAudioBytes(Uint8List bytes, String mimeType) async {
  stopAudio();
  final url =
      html.Url.createObjectUrlFromBlob(html.Blob(<Uint8List>[bytes], mimeType));
  final el = html.AudioElement()
    ..src = url
    ..loop = false
    ..preload = 'auto';
  final done = Completer<void>();
  _ttsEl = el;
  _ttsDone = done;

  void finish() {
    if (!done.isCompleted) done.complete();
  }

  el.onEnded.listen((_) => finish());
  el.onError.listen((_) => finish());
  try {
    await el.play();
  } catch (_) {
    finish(); // autoplay blocked before first user gesture — 🔊 still works
  }
  await done.future;
  if (identical(_ttsEl, el)) {
    _ttsEl = null;
    _ttsDone = null;
  }
  try {
    html.Url.revokeObjectUrl(url);
  } catch (_) {}
}

/// Stop the current TTS clip (if any) and release its resources.
void stopAudio() {
  final el = _ttsEl;
  final done = _ttsDone;
  _ttsEl = null;
  _ttsDone = null;
  if (el != null) {
    el.pause();
    el.src = ''; // detach so no further events fire
  }
  if (done != null && !done.isCompleted) done.complete();
}
