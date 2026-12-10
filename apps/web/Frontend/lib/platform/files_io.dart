import 'dart:io';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:url_launcher/url_launcher.dart';

/// Asks where to save and writes [bytes] there. Returns the saved path, or null if cancelled.
Future<String?> saveDownload(Uint8List bytes, String fileName, {List<String>? extensions}) async {
  final path = await FilePicker.saveFile(
    dialogTitle: 'Save file',
    fileName: fileName,
    type: extensions == null ? FileType.any : FileType.custom,
    allowedExtensions: extensions,
    lockParentWindow: true,
  );
  if (path == null) return null;
  await File(path).writeAsBytes(bytes);
  return path;
}

/// Opens an HTML document in the default browser.
Future<void> openHtmlDocument(Uint8List bytes, String id) async {
  final dir = await getTemporaryDirectory();
  final file = File('${dir.path}${Platform.pathSeparator}zanalyst_report_$id.html');
  await file.writeAsBytes(bytes);
  await launchUrl(Uri.file(file.path));
}
