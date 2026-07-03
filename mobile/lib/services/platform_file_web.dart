import 'dart:typed_data';

Future<String> tempPath(String filename) async =>
    throw UnsupportedError('No filesystem on web');

Future<Uint8List> readFile(String path) async =>
    throw UnsupportedError('No filesystem on web');

Future<void> writeFile(String path, Uint8List bytes) async =>
    throw UnsupportedError('No filesystem on web');

Future<void> deleteFile(String path) async {} // no-op
