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
