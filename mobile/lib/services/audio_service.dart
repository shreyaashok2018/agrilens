import 'dart:async';
import 'dart:typed_data';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:record/record.dart';
import 'package:just_audio/just_audio.dart';

import 'platform_file.dart' as pf;

/// Handles microphone recording and TTS audio playback.
///
/// Recording on **web**: uses [AudioRecorder.startStream] → browser MediaRecorder
/// outputs WEBM_OPUS, which the voicebot's stt.py auto-detects via magic bytes.
/// No filesystem access required.
///
/// Recording on **mobile** (Android/iOS): file-based WAV (LINEAR16 @ 16 kHz).
///
/// TTS playback works on both platforms.
class AudioService {
  // Lazy init — don't create native objects until first use.
  // Eager creation crashed web during plugin registration on some Flutter versions.
  AudioRecorder? _recorderInstance;
  AudioPlayer?   _playerInstance;

  AudioRecorder get _recorder => _recorderInstance ??= AudioRecorder();
  AudioPlayer   get _player   => _playerInstance   ??= AudioPlayer();

  // Web-only: collect streamed WEBM chunks
  StreamSubscription<Uint8List>? _webSub;
  final List<Uint8List> _webChunks = [];

  /// MIME type of the recorded audio, varies by platform.
  /// The voicebot's stt.py detects format from magic bytes so either value works.
  String get mimeType => kIsWeb ? 'audio/webm' : 'audio/wav';

  Future<void> startRecording() async {
    if (!await _recorder.hasPermission()) {
      throw Exception('Microphone permission denied');
    }

    if (kIsWeb) {
      // Web: stream bytes from MediaRecorder (WEBM_OPUS output).
      // No filesystem access needed — chunks are buffered in memory.
      _webChunks.clear();
      final stream = await _recorder.startStream(
        const RecordConfig(
          encoder:     AudioEncoder.opus, // → WEBM_OPUS in Chrome/Firefox
          numChannels: 1,
        ),
      );
      _webSub = stream.listen((chunk) => _webChunks.add(chunk));
      return;
    }

    // Mobile: record to WAV file
    final path = await pf.tempPath(
      'recording_${DateTime.now().millisecondsSinceEpoch}.wav',
    );
    await _recorder.start(
      const RecordConfig(
        encoder:     AudioEncoder.wav,
        sampleRate:  16000,
        numChannels: 1,
      ),
      path: path,
    );
  }

  Future<Uint8List> stopRecording() async {
    if (kIsWeb) {
      await _webSub?.cancel();
      _webSub = null;
      await _recorder.stop();

      // Concatenate streamed chunks into one Uint8List
      final total = _webChunks.fold<int>(0, (s, c) => s + c.length);
      final out   = Uint8List(total);
      int   off   = 0;
      for (final c in _webChunks) {
        out.setRange(off, off + c.length, c);
        off += c.length;
      }
      _webChunks.clear();
      return out;
    }

    // Mobile: read from temp file
    final path = await _recorder.stop();
    if (path == null) throw Exception('Recording failed — no output file');
    final bytes = await pf.readFile(path);
    await pf.deleteFile(path);
    return bytes;
  }

  Future<void> playTtsAudio(Uint8List mp3Bytes) async {
    if (kIsWeb) {
      // Web: data URI — no filesystem needed
      final uri = Uri.dataFromBytes(mp3Bytes, mimeType: 'audio/mpeg');
      await _player.setAudioSource(AudioSource.uri(uri));
      await _player.play();
      return;
    }

    final path = await pf.tempPath(
      'tts_${DateTime.now().millisecondsSinceEpoch}.mp3',
    );
    await pf.writeFile(path, mp3Bytes);
    await _player.setAudioSource(AudioSource.file(path));
    await _player.play();
    _player.playerStateStream.listen((state) {
      if (state.processingState == ProcessingState.completed) {
        pf.deleteFile(path).ignore();
      }
    });
  }

  Future<void> stopPlayback() => _player.stop();

  Future<void> dispose() async {
    await _webSub?.cancel();
    await _recorderInstance?.dispose();
    await _playerInstance?.dispose();
  }
}
