import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../platform/navigation.dart';
import 'dashboard_engine.dart';
import 'dataset_inspector.dart';

enum AppRoute { home, upload, profile, dashboard, experiments, models, copilot, reports, settings }

/// Base API URL: web builds talk to same-origin `/api` unless overridden at compile time.
String get defaultBaseUrl {
  const configured = String.fromEnvironment('API_BASE_URL');
  if (configured.isNotEmpty) return configured;
  return kIsWeb ? '${Uri.base.origin}/api' : 'https://pipemind.duckdns.org/api';
}

/// Application-wide state: auth session, adaptive navigation, active dataset,
/// live server capabilities, and persisted preferences.
class AppState extends ChangeNotifier {
  AppState(this._prefs, {http.Client? httpClient}) {
    api = ZAnalystApi(
      baseUrl: kIsWeb ? defaultBaseUrl : (_prefs.getString('baseUrl') ?? defaultBaseUrl),
      onUnauthorized: _handleUnauthorized,
      onTokenRefreshed: _handleTokenRefreshed,
      client: httpClient,
    );
    route = _routeFromPath();
    navExpanded = _prefs.getBool('navExpanded') ?? true;
    _stopNavigation = listenForNavigation(() {
      route = _routeFromPath();
      notifyListeners();
    });
    _restore();
  }

  final SharedPreferences _prefs;
  late final ZAnalystApi api;
  late final void Function() _stopNavigation;

  @override
  void dispose() {
    _stopNavigation();
    api.close();
    super.dispose();
  }

  // ───────── Session ─────────
  UserDto? user;
  DateTime? tokenExpiresAt;
  bool get signedIn => api.token != null && user != null;
  bool sessionExpired = false;

  void _restore() {
    final token = _prefs.getString('token');
    final refreshToken = _prefs.getString('refreshToken');
    final exp = DateTime.tryParse(_prefs.getString('tokenExpiresAt') ?? '');
    final userJson = _prefs.getString('user');
    if (token != null && exp != null && (exp.isAfter(DateTime.now()) || (refreshToken != null && refreshToken.isNotEmpty)) && userJson != null) {
      api.token = token;
      api.refreshToken = refreshToken;
      api.tokenExpiresAt = exp;
      tokenExpiresAt = exp;
      user = UserDto.fromJson(jsonDecode(userJson));
      _refreshUser(token);
    } else if (token != null) {
      sessionExpired = true;
      _prefs.remove('token');
      _prefs.remove('refreshToken');
    }
    currentDatasetId = _prefs.getString('currentDatasetId');
  }

  Future<void> signIn(String email, String password, {required bool remember}) async {
    final res = await api.login(email: email, password: password);
    _applyAuth(res, remember);
  }

  Future<void> register(String name, String email, String password) async {
    final res = await api.register(email: email, password: password, displayName: name);
    _applyAuth(res, true);
  }

  void _applyAuth(AuthResponse res, bool remember) {
    api.token = res.token;
    api.refreshToken = res.refreshToken;
    user = res.user;
    api.tokenExpiresAt = res.expiresAt;
    tokenExpiresAt = res.expiresAt;
    sessionExpired = false;
    if (remember) {
      _prefs.setString('token', res.token);
      if (res.refreshToken != null) _prefs.setString('refreshToken', res.refreshToken!);
      _prefs.setString('tokenExpiresAt', res.expiresAt.toIso8601String());
      _prefs.setString('user', jsonEncode(res.user.toJson()));
    } else {
      _prefs.remove('token');
      _prefs.remove('refreshToken');
    }
    notifyListeners();
    refreshWorkspace();
    checkHealth();
  }

  void _handleTokenRefreshed(AuthResponse res) {
    api.token = res.token;
    api.refreshToken = res.refreshToken;
    api.tokenExpiresAt = res.expiresAt;
    tokenExpiresAt = res.expiresAt;
    user = res.user;
    if (_prefs.containsKey('token')) {
      _prefs.setString('token', res.token);
      if (res.refreshToken != null) _prefs.setString('refreshToken', res.refreshToken!);
      _prefs.setString('tokenExpiresAt', res.expiresAt.toIso8601String());
      _prefs.setString('user', jsonEncode(res.user.toJson()));
    }
    notifyListeners();
  }

  void signOut({bool expired = false}) {
    if (!expired && api.token != null) {
      api.logout().catchError((_) {});
    }
    api.token = null;
    api.refreshToken = null;
    api.tokenExpiresAt = null;
    tokenExpiresAt = null;
    user = null;
    sessionExpired = expired;
    datasets = [];
    datasetsLoaded = false;
    experiments = [];
    models = [];
    reports = [];
    overviewLoading = false;
    overviewLoaded = false;
    overviewError = null;
    selectedModelId = null;
    selectedExperimentId = null;
    experimentDatasetId = null;
    capabilities = null;
    currentDataset = null;
    dashboards.clear();
    dashboardInsights.clear();
    currentDatasetId = null;
    _prefs.remove('currentDatasetId');
    _prefs.remove('token');
    _prefs.remove('refreshToken');
    _prefs.remove('tokenExpiresAt');
    _prefs.remove('user');
    notifyListeners();
  }

  String? selectedModelId;

  void openModel(String id) {
    selectedModelId = id;
    go(AppRoute.models);
  }

  String? selectedExperimentId;
  String? experimentDatasetId;
  void openExperiments({String? datasetId, String? experimentId}) {
    experimentDatasetId = datasetId;
    selectedExperimentId = experimentId;
    go(AppRoute.experiments);
  }

  Future<void> _refreshUser(String token) async {
    try {
      final refreshed = await api.me();
      if (api.token != token) return;
      user = refreshed;
      notifyListeners();
    } on ApiException {
      // Keep cached profile when server is temporarily unavailable.
    }
  }

  void _handleUnauthorized() {
    if (signedIn) signOut(expired: true);
  }

  // ───────── Navigation ─────────
  AppRoute route = AppRoute.home;
  bool navExpanded = true;
  String searchQuery = '';

  /// Question handed to the Copilot screen from elsewhere (Overview, Analysis).
  String? copilotDraft;

  void askCopilot(String question) {
    copilotDraft = question;
    go(AppRoute.copilot);
  }

  void setNavExpanded(bool v) {
    navExpanded = v;
    _prefs.setBool('navExpanded', v);
    notifyListeners();
  }

  static AppRoute _routeFromPath() {
    final path = currentPath;
    if (path == '/automl') return AppRoute.experiments;
    if (path == '/datasets') return AppRoute.upload;
    if (path == '/analysis') return AppRoute.dashboard;
    return AppRoute.values.firstWhere((r) => path == '/${r.name}', orElse: () => AppRoute.home);
  }

  void go(AppRoute r) {
    route = r;
    pushPath(r == AppRoute.home ? '/' : '/${r.name}');
    notifyListeners();
  }

  void setSearch(String q) {
    searchQuery = q;
    notifyListeners();
  }

  // ───────── Workspace Overview & Capabilities ─────────
  List<Dataset> datasets = [];
  bool datasetsLoading = false;
  bool datasetsLoaded = false;
  String? datasetsError;

  List<MlExperiment> experiments = [];
  List<MlModel> models = [];
  List<Report> reports = [];
  bool overviewLoading = false;
  bool overviewLoaded = false;
  String? overviewError;
  CapabilitiesReport? capabilities;

  String? currentDatasetId;
  Dataset? currentDataset;

  Future<void> refreshWorkspace() async {
    await Future.wait([
      refreshDatasets(),
      refreshOverviewSummaries(),
      refreshCapabilities(),
    ]);
  }

  Future<void> refreshCapabilities() async {
    if (api.token == null) return;
    try {
      capabilities = await api.getCapabilities();
      notifyListeners();
    } on ApiException {
      // Capabilities fallback remains graceful.
    }
  }

  Future<List<T>> _allPages<T>(Future<PagedResponse<T>> Function(int) load) async {
    final items = <T>[];
    for (var page = 1; ; page++) {
      final result = await load(page);
      items.addAll(result.items);
      if (!result.hasNext) return items;
    }
  }

  Future<void> refreshOverviewSummaries() async {
    final token = api.token;
    if (token == null || overviewLoading) return;
    overviewLoading = true;
    overviewError = null;
    notifyListeners();
    try {
      final (runs, registry, allReports) = await (
        _allPages((page) => api.listExperiments(page: page, pageSize: 100)),
        _allPages((page) => api.listModels(page: page, pageSize: 100)),
        api.listAllReports().then<List<Report>?>((items) => items, onError: (Object _) => null),
      ).wait;
      if (token != api.token) return;
      experiments = runs;
      models = registry;
      if (allReports != null) reports = allReports;
      overviewLoaded = true;
    } catch (_) {
      if (token == api.token) overviewError = 'Could not load experiments and trained models.';
    } finally {
      if (token == api.token) {
        overviewLoading = false;
        notifyListeners();
      }
    }
  }

  Future<void> refreshDatasets() async {
    final token = api.token;
    datasetsLoading = true;
    datasetsError = null;
    notifyListeners();
    try {
      final all = <Dataset>[];
      var page = 1;
      while (true) {
        final r = await api.listDatasets(page: page, pageSize: 100);
        if (token != api.token) return;
        all.addAll(r.items);
        if (!r.hasNext) break;
        page++;
      }
      all.sort((a, b) => (b.lastActivity ?? DateTime(0)).compareTo(a.lastActivity ?? DateTime(0)));
      datasets = all;
      datasetsLoaded = true;
      if (currentDatasetId != null && currentDataset == null) {
        currentDataset = datasets.where((d) => d.id == currentDatasetId).firstOrNull;
      }
    } on ApiException catch (e) {
      if (token == api.token) datasetsError = e.message;
    } finally {
      datasetsLoading = false;
      notifyListeners();
    }
  }

  Future<Dataset> openDataset(String id, {AppRoute? goTo}) async {
    final d = await api.getDataset(id);
    selectDataset(d);
    if (goTo != null) go(goTo);
    return d;
  }

  void selectDataset(Dataset d) {
    currentDataset = d;
    currentDatasetId = d.id;
    _prefs.setString('currentDatasetId', d.id);
    final i = datasets.indexWhere((x) => x.id == d.id);
    if (i >= 0) {
      datasets[i] = d;
    } else {
      datasets.insert(0, d);
    }
    notifyListeners();
  }

  Future<Dataset?> reloadCurrentDataset() async {
    final id = currentDatasetId;
    if (id == null) return null;
    try {
      final d = await api.getDataset(id);
      selectDataset(d);
      return d;
    } on ApiException catch (e) {
      if (e.isNotFound) {
        currentDataset = null;
        currentDatasetId = null;
        _prefs.remove('currentDatasetId');
        notifyListeners();
      }
      rethrow;
    }
  }

  void forgetDataset(String id) {
    datasets.removeWhere((d) => d.id == id);
    dashboards.remove(id);
    dashboardInsights.remove(id);
    _prefs.remove('analysisConfig:$id');
    if (currentDatasetId == id) {
      currentDataset = null;
      currentDatasetId = null;
      _prefs.remove('currentDatasetId');
    }
    notifyListeners();
  }

  // ───────── Per-dataset exploratory role configuration ─────────
  AnalysisConfig? analysisConfigFor(String datasetId) {
    final raw = _prefs.getString('analysisConfig:$datasetId');
    if (raw == null) return null;
    try {
      return AnalysisConfig.fromJson(Map<String, dynamic>.from(jsonDecode(raw) as Map));
    } catch (_) {
      return null;
    }
  }

  void saveAnalysisConfig(String datasetId, AnalysisConfig config) {
    _prefs.setString('analysisConfig:$datasetId', jsonEncode(config.toJson()));
    dashboards.remove(datasetId);
    notifyListeners();
  }

  /// Concise status pill for a dataset.
  ({String label, String tone}) sessionStatus(Dataset d) {
    switch (d.status) {
      case 'Failed':
        return (label: 'Failed', tone: 'error');
      case 'Uploaded':
      case 'Profiling':
        return (label: 'Profiling', tone: 'warn');
      case 'Cleaning':
        return (label: 'Cleaning', tone: 'warn');
      case 'Deleted':
        return (label: 'Deleted', tone: 'error');
      case 'Analyzed':
        return (label: 'Analyzed', tone: 'success');
      default:
        return (label: 'Ready', tone: 'success');
    }
  }

  // ───────── Analysis cache (in-memory) ─────────
  final Map<String, DashboardData> dashboards = {};
  final Map<String, String> dashboardInsights = {};

  // ───────── Health ─────────
  bool? apiHealthy;
  bool? apiReady;

  Future<void> checkHealth() async {
    apiHealthy = await api.health();
    apiReady = await api.healthReady();
    notifyListeners();
  }

  // ───────── Preferences ─────────
  String get baseUrl => api.baseUrl;

  void setBaseUrl(String url) {
    var u = url.trim();
    if (u.endsWith('/')) u = u.substring(0, u.length - 1);
    api.baseUrl = u;
    _prefs.setString('baseUrl', u);
    notifyListeners();
    checkHealth();
  }

  ThemeMode get themeMode => switch (_prefs.getString('theme')) {
        'light' => ThemeMode.light,
        'dark' => ThemeMode.dark,
        _ => ThemeMode.system,
      };

  void setThemeMode(ThemeMode m) {
    _prefs.setString('theme', switch (m) {
      ThemeMode.light => 'light',
      ThemeMode.dark => 'dark',
      ThemeMode.system => 'system',
    });
    notifyListeners();
  }

  bool pref(String key, bool fallback) => _prefs.getBool('pref:$key') ?? fallback;
  void setPref(String key, bool v) {
    _prefs.setBool('pref:$key', v);
    notifyListeners();
  }
}
