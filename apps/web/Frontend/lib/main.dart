import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'core/app_state.dart';
import 'core/theme.dart';
import 'screens/copilot_screen.dart';
import 'screens/dashboard_screen.dart';
import 'screens/experiments_screen.dart';
import 'screens/home_screen.dart';
import 'screens/models_screen.dart';
import 'screens/profile_screen.dart';
import 'screens/reports_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/sign_in_screen.dart';
import 'screens/upload_screen.dart';
import 'widgets/ui_scale.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final prefs = await SharedPreferences.getInstance();
  runApp(ChangeNotifierProvider(create: (_) => AppState(prefs), child: const ZAnalystApp()));
}

class ZAnalystApp extends StatelessWidget {
  const ZAnalystApp({super.key});

  @override
  Widget build(BuildContext context) {
    final themeMode = context.select<AppState, ThemeMode>((s) => s.themeMode);
    return MaterialApp(
      title: 'PipeMind',
      debugShowCheckedModeBanner: false,
      themeMode: themeMode,
      theme: buildTheme(ZColors.light, Brightness.light),
      darkTheme: buildTheme(ZColors.dark, Brightness.dark),
      builder: (context, child) => UiScale(child: child ?? const SizedBox()),
      initialRoute: '/',
      home: const _Root(),
    );
  }
}

class _Root extends StatefulWidget {
  const _Root();

  @override
  State<_Root> createState() => _RootState();
}

class _RootState extends State<_Root> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final s = context.read<AppState>();
      s.checkHealth();
      if (s.signedIn) s.refreshWorkspace();
    });
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    if (!s.signedIn) return const SignInScreen();
    final page = switch (s.route) {
      AppRoute.home => const HomeScreen(),
      AppRoute.upload => const UploadScreen(),
      AppRoute.profile => const ProfileScreen(),
      AppRoute.dashboard => const DashboardScreen(),
      AppRoute.experiments => const ExperimentsScreen(),
      AppRoute.models => const ModelsScreen(),
      AppRoute.copilot => const CopilotScreen(),
      AppRoute.reports => const ReportsScreen(),
      AppRoute.settings => const SettingsScreen(),
    };
    return AnimatedSwitcher(duration: const Duration(milliseconds: 150), child: KeyedSubtree(key: ValueKey(s.route), child: page));
  }
}
