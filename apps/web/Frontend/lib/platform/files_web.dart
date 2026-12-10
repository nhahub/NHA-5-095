import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

String _blobUrl(Uint8List bytes, String type) {
  final blob = web.Blob(<web.BlobPart>[bytes.toJS].toJS, web.BlobPropertyBag(type: type));
  return web.URL.createObjectURL(blob);
}

/// Starts a browser download of [bytes]. Returns the file name.
Future<String?> saveDownload(Uint8List bytes, String fileName, {List<String>? extensions}) async {
  final url = _blobUrl(bytes, 'application/octet-stream');
  final a = web.HTMLAnchorElement()
    ..href = url
    ..download = fileName;
  web.document.body?.appendChild(a);
  a.click();
  a.remove();
  Timer(const Duration(minutes: 1), () => web.URL.revokeObjectURL(url));
  return fileName;
}

/// Opens an HTML document in a new browser tab.
Future<void> openHtmlDocument(Uint8List bytes, String id) async {
  final url = _blobUrl(bytes, 'text/html');
  web.window.open(url, '_blank');
}
