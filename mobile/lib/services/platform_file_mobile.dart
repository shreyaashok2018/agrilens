import 'dart:io';
import 'dart:typed_data';
import 'package:path_provider/path_provider.dart';

Future<String> tempPath(String filename) async {
  final dir = await getTemporaryDirectory();
  return '${dir.path}/$filename';
}

Future<Uint8List> readFile(String path) => File(path).readAsBytes();

Future<void> writeFile(String path, Uint8List bytes) => File(path).writeAsBytes(bytes);

Future<void> deleteFile(String path) => File(path).delete();

// Web-only (see platform_file_web.dart); never called on mobile, which plays
// TTS from a temp file via just_audio instead.
Future<void> playAudioBytes(Uint8List bytes, String mimeType) =>
    throw UnsupportedError('playAudioBytes is web-only');

void stopAudio() {}
