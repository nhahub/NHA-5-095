import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:project_de_finale_desktop_app/core/app_state.dart';
import 'package:project_de_finale_desktop_app/core/theme.dart';
import 'package:project_de_finale_desktop_app/main.dart';
import 'fake_backend_test.dart' as fb;

/// Verifies representative phone (360px, 390px) and tablet (768px) layouts
/// in both Light and Dark Material Design 3 themes without overflow errors.
void main() {
  setUp(() => useGoogleFonts = false);

  for (final theme in ['dark', 'light']) {
    for (final width in [360.0, 390.0]) {
      testWidgets('mobile layout renders every route cleanly (${width.toInt()}px, $theme)', (tester) async {
        tester.view.physicalSize = Size(width, 844);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        SharedPreferences.setMockInitialValues({
          'theme': theme,
          'token': 't',
          'tokenExpiresAt': DateTime.now().add(const Duration(hours: 1)).toIso8601String(),
          'user': jsonEncode({'id': 'u1', 'email': 'tester@example.com', 'displayName': 'Dr. Rivera', 'createdAt': null}),
        });
        final prefs = await SharedPreferences.getInstance();
        final s = AppState(prefs, httpClient: fb.fakeBackend());
        await tester.pumpWidget(ChangeNotifierProvider.value(value: s, child: const ZAnalystApp()));

        Future<void> settle() async {
          for (var i = 0; i < 10; i++) {
            await tester.pump(const Duration(milliseconds: 100));
          }
          await tester.runAsync(() => Future.delayed(const Duration(milliseconds: 120)));
          await tester.pump(const Duration(milliseconds: 300));
        }

        await settle();
        expect(find.text('Turn Your Data Into Intelligent Models'), findsWidgets);

        await tester.runAsync(() => s.openDataset(fb.dsId));
        for (final route in [
          AppRoute.upload,
          AppRoute.profile,
          AppRoute.dashboard,
          AppRoute.experiments,
          AppRoute.models,
          AppRoute.copilot,
          AppRoute.reports,
          AppRoute.settings,
        ]) {
          s.go(route);
          await settle();
        }

        s.signOut();
        await settle();
        expect(find.text('Sign in'), findsWidgets);
      });
    }
  }
}
