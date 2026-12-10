import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:project_de_finale_desktop_app/core/app_state.dart';
import 'package:project_de_finale_desktop_app/core/theme.dart';
import 'package:project_de_finale_desktop_app/main.dart';

/// Smoke tests every route across Tablet (1024px) and Desktop (1280px, 1440px, 1920px).
void main() {
  setUp(() => useGoogleFonts = false);

  Future<AppState> pumpApp(WidgetTester tester, {required Size size, bool signedIn = true}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues(signedIn
        ? {
            'token': 'test-token',
            'tokenExpiresAt': DateTime.now().add(const Duration(hours: 1)).toIso8601String(),
            'user': jsonEncode({'id': '1', 'email': 'tester@example.com', 'displayName': 'Dr. Rivera', 'createdAt': null}),
          }
        : {});
    final prefs = await SharedPreferences.getInstance();
    final state = AppState(prefs);
    await tester.pumpWidget(ChangeNotifierProvider.value(value: state, child: const ZAnalystApp()));
    await tester.pump(const Duration(milliseconds: 300));
    return state;
  }

  testWidgets('sign in screen renders and toggles registration without domain modules', (tester) async {
    await pumpApp(tester, size: const Size(1440, 900), signedIn: false);
    expect(find.text('Sign in'), findsWidgets);
    expect(find.textContaining('Sales'), findsNothing);
    await tester.tap(find.text('Create account'));
    await tester.pump();
    expect(find.text('Create workspace account'), findsOneWidget);
  });

  for (final size in const [Size(768, 1024), Size(1024, 768), Size(1280, 800), Size(1440, 900), Size(1920, 1080)]) {
    testWidgets('all routes render cleanly at ${size.width.toInt()}x${size.height.toInt()}', (tester) async {
      final s = await pumpApp(tester, size: size);
      expect(find.text('Turn Your Data Into Intelligent Models'), findsWidgets);
      expect(find.text('Sales'), findsNothing);
      expect(find.text('HR'), findsNothing);
      expect(find.text('Marketing'), findsNothing);
      for (final route in AppRoute.values) {
        s.go(route);
        await tester.pump(const Duration(milliseconds: 350));
        expect(tester.takeException(), isNull, reason: 'Layout for ${route.name}');
      }
    });
  }
}
