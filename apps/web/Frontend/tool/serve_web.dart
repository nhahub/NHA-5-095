// Local server for the web build of ZAnalyst.
//
// The API only accepts browser requests from its own domain (CORS), so the
// web app calls the address it was loaded from. This server serves
// build/web and forwards /api/* and /health* to the real API.
//
//   flutter build web
//   dart run tool/serve_web.dart                      # http://localhost:8080
//   dart run tool/serve_web.dart --port 9000 --api https://theanalyst.duckdns.org

import 'dart:io';

Future<void> main(List<String> args) async {
  var port = 8080;
  var api = 'https://theanalyst.duckdns.org';
  var root = 'build/web';
  for (var i = 0; i < args.length - 1; i++) {
    if (args[i] == '--port') port = int.parse(args[i + 1]);
    if (args[i] == '--api') api = args[i + 1];
    if (args[i] == '--root') root = args[i + 1];
  }
  final target = Uri.parse(api);
  final webRoot = Directory(root);
  if (!webRoot.existsSync()) {
    stderr.writeln('No $root folder. Run `flutter build web` first.');
    exit(1);
  }
  final client = HttpClient()..autoUncompress = false;
  final server = await HttpServer.bind(InternetAddress.loopbackIPv4, port);
  stdout.writeln('ZAnalyst web: http://localhost:$port  (API → $api)');

  await for (final req in server) {
    final path = req.uri.path;
    try {
      if (path.startsWith('/api/') || path == '/health' || path.startsWith('/health/')) {
        await _proxy(client, target, req);
      } else {
        await _serveFile(webRoot, req);
      }
    } catch (e) {
      try {
        req.response
          ..statusCode = HttpStatus.badGateway
          ..write('Proxy error: $e');
        await req.response.close();
      } catch (_) {}
    }
  }
}

const _skipHeaders = {'host', 'origin', 'referer', 'connection', 'content-length', 'transfer-encoding'};

Future<void> _proxy(HttpClient client, Uri target, HttpRequest req) async {
  final uri = target.replace(path: req.uri.path, query: req.uri.hasQuery ? req.uri.query : null);
  final out = await client.openUrl(req.method, uri);
  req.headers.forEach((name, values) {
    if (_skipHeaders.contains(name.toLowerCase())) return;
    for (final v in values) {
      out.headers.add(name, v);
    }
  });
  await out.addStream(req);
  final res = await out.close();
  req.response.statusCode = res.statusCode;
  res.headers.forEach((name, values) {
    final n = name.toLowerCase();
    if (n == 'transfer-encoding' || n == 'connection' || n.startsWith('access-control-')) return;
    for (final v in values) {
      req.response.headers.add(name, v);
    }
  });
  await req.response.addStream(res);
  await req.response.close();
}

const _types = {
  'html': 'text/html; charset=utf-8',
  'js': 'application/javascript',
  'mjs': 'application/javascript',
  'json': 'application/json',
  'css': 'text/css',
  'png': 'image/png',
  'ico': 'image/x-icon',
  'svg': 'image/svg+xml',
  'wasm': 'application/wasm',
  'otf': 'font/otf',
  'ttf': 'font/ttf',
  'woff2': 'font/woff2',
  'bin': 'application/octet-stream',
  'frag': 'text/plain',
};

// Replaces Flutter's offline cache with a worker that removes itself, so a
// browser that cached an older build always loads the current one.
const _killWorker = '''
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  const stale = await caches.keys();
  for (const k of stale) await caches.delete(k);
  await self.registration.unregister();
  if (stale.length) for (const c of await self.clients.matchAll({type: 'window'})) c.navigate(c.url);
})()));
''';

Future<void> _serveFile(Directory root, HttpRequest req) async {
  req.response.headers.set('cache-control', 'no-cache');
  if (req.uri.path == '/flutter_service_worker.js') {
    req.response.headers.contentType = ContentType.parse('application/javascript');
    req.response.write(_killWorker);
    await req.response.close();
    return;
  }
  var rel = Uri.decodeComponent(req.uri.path);
  if (rel.endsWith('/')) rel += 'index.html';
  final segments = rel.split('/').where((s) => s.isNotEmpty && s != '.' && s != '..').toList();
  var file = File([root.path, ...segments].join(Platform.pathSeparator));
  if (!file.existsSync()) file = File('${root.path}${Platform.pathSeparator}index.html'); // single-page app
  final ext = file.path.split('.').last.toLowerCase();
  req.response.headers.contentType = ContentType.parse(_types[ext] ?? 'application/octet-stream');
  await req.response.addStream(file.openRead());
  await req.response.close();
}
