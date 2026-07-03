/// Conditional export — mobile uses dart:io, web uses stubs.
export 'platform_file_mobile.dart' if (dart.library.html) 'platform_file_web.dart';
