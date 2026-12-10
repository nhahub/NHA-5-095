import 'dart:js_interop';

import 'package:web/web.dart' as web;

String get currentPath => web.window.location.pathname;

void pushPath(String path) {
  if (currentPath != path) web.window.history.pushState(null, '', path);
}

void Function() listenForNavigation(void Function() onChanged) {
  final listener = ((web.Event event) => onChanged()).toJS;
  web.window.addEventListener('popstate', listener);
  return () => web.window.removeEventListener('popstate', listener);
}
