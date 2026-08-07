import 'dart:typed_data';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:just_audio/just_audio.dart';
import 'package:record/record.dart';

import 'platform_file.dart' as pf;

/// Handles microphone recording and TTS audio playback.
///
/// Recording on **web**: the record package's web implementation does NOT
/// support [AudioRecorder.startStream] (it throws "Stream not supported"),
/// so we use the normal [AudioRecorder.start]/[stop] API. On web that drives
/// the browser's MediaRecorder; stop() returns a `blob:` URL whose bytes we
/// fetch. Chrome/Firefox produce WEBM_OPUS, which the voicebot's stt.py
/// auto-detects via magic bytes.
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

  /// MIME type of the recorded audio, varies by platform.
  /// The voicebot's stt.py detects format from magic bytes so either value works.
  String get mimeType => kIsWeb ? 'audio/webm' : 'audio/wav';

  Future<void> startRecording() async {
    if (!await _recorder.hasPermission()) {
      throw Exception('Microphone permission denied');
    }

    if (kIsWeb) {
      // Web: MediaRecorder via start(). The path argument is ignored on web —
      // the recording is buffered by the browser and exposed as a blob URL
      // from stop().
      await _recorder.start(
        const RecordConfig(
          encoder:     AudioEncoder.opus, // → WEBM_OPUS in Chrome/Firefox
          numChannels: 1,
        ),
        path: '',
      );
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
      // stop() returns a blob: URL on web; fetch it to get the audio bytes.
      final blobUrl = await _recorder.stop();
      if (blobUrl == null || blobUrl.isEmpty) {
        throw Exception('Recording failed — no audio captured');
      }
      final response = await http.get(Uri.parse(blobUrl));
      if (response.bodyBytes.isEmpty) {
        throw Exception('Recording failed — empty audio');
      }
      return response.bodyBytes;
    }

    // Mobile: read from temp file
    final path = await _recorder.stop();
    if (path == null) throw Exception('Recording failed — no output file');
    final bytes = await pf.readFile(path);
    await pf.deleteFile(path);
    return bytes;
  }

  Future<void> playTtsAudio(Uint8List audioBytes,
      {String mimeType = 'audio/mpeg'}) async {
    if (kIsWeb) {
      // Web: play via a native <audio> element (platform_file_web) —
      // just_audio's web backend replayed the opening of each clip.
      await pf.playAudioBytes(audioBytes, mimeType);
      return;
    }

    // just_audio infers the decoder from the file extension.
    final ext = mimeType.contains('wav') ? 'wav' : 'mp3';
    final path = await pf.tempPath(
      'tts_${DateTime.now().millisecondsSinceEpoch}.$ext',
    );
    await pf.writeFile(path, audioBytes);
    await _player.setAudioSource(AudioSource.file(path));
    await _player.play();
    _player.playerStateStream.listen((state) {
      if (state.processingState == ProcessingState.completed) {
        pf.deleteFile(path).ignore();
      }
    });
  }

  Future<void> stopPlayback() async {
    if (kIsWeb) pf.stopAudio();
    await _playerInstance?.stop();
  }

  Future<void> dispose() async {
    if (kIsWeb) pf.stopAudio();
    await _recorderInstance?.dispose();
    await _playerInstance?.dispose();
  }
}
