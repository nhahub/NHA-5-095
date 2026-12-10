/// Saving and opening files, with one implementation for Windows (dart:io)
/// and one for the browser.
library;

export 'files_io.dart' if (dart.library.js_interop) 'files_web.dart';
