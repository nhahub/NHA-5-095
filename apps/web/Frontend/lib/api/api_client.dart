import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../models/models.dart';

class ApiException implements Exception {
  ApiException(this.statusCode, this.message);
  final int statusCode;
  final String message;

  bool get isUnauthorized => statusCode == 401;
  bool get isNotFound => statusCode == 404;

  @override
  String toString() => message;
}

class CopilotStreamEvent {
  CopilotStreamEvent({this.delta, this.done = false, this.message});
  final String? delta;
  final bool done;
  final ChatMessage? message;
}

/// Binary download from the API.
class DownloadedFile {
  DownloadedFile(this.bytes, this.fileName, this.contentType);
  final Uint8List bytes;
  final String fileName;
  final String contentType;
}

/// Client for every endpoint of TheAnalyst.API (`/api/v1/...`) plus the
/// health checks. One method per endpoint, grouped like the controllers.
class ZAnalystApi {
  ZAnalystApi({required this.baseUrl, this.token, this.refreshToken, this.onUnauthorized, this.onTokenRefreshed, http.Client? client}) : _http = client ?? http.Client();

  String baseUrl;
  String? token;
  String? refreshToken;
  DateTime? tokenExpiresAt;

  /// Called when an authenticated call comes back 401 (expired JWT).
  void Function()? onUnauthorized;
  void Function(AuthResponse res)? onTokenRefreshed;

  Future<bool>? _refreshing;

  final http.Client _http;
  void close() => _http.close();

  static const _timeout = Duration(minutes: 3);

  Uri _uri(String path, [Map<String, dynamic>? query]) {
    var base = baseUrl.endsWith('/') ? baseUrl.substring(0, baseUrl.length - 1) : baseUrl;
    if (base.endsWith('/api') && (path == '/api' || path.startsWith('/api/'))) {
      base = base.substring(0, base.length - 4);
    }
    final q = query?.map((k, v) => MapEntry(k, v.toString()));
    return Uri.parse('$base$path').replace(queryParameters: (q == null || q.isEmpty) ? null : q);
  }

  Map<String, String> _headers({bool json = false}) => {
        'Accept': 'application/json',
        if (json) 'Content-Type': 'application/json',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  Future<dynamic> _send(String method, String path, {Object? body, Map<String, dynamic>? query}) async {
    final req = http.Request(method, _uri(path, query));
    req.headers.addAll(_headers(json: body != null));
    if (path == '/api/v1/auth/login' || path == '/api/v1/auth/register') {
      req.headers.remove('Authorization');
    }
    if (body != null) req.body = jsonEncode(body);
    final res = await _run(req);
    return _decode(res);
  }

  Future<http.Response> _run(http.BaseRequest req) async {
    try {
      final authorization = req.headers['Authorization'];
      if (authorization != null && tokenExpiresAt?.isBefore(DateTime.now()) == true) {
        if (await _tryRefresh() && req is http.Request) {
          req.headers['Authorization'] = 'Bearer $token';
        } else {
          onUnauthorized?.call();
          throw ApiException(401, 'Your session has expired. Please sign in again.');
        }
      }
      var res = await _http.send(req).then(http.Response.fromStream).timeout(_timeout);
      if (res.statusCode == 401 && token != null && authorization == 'Bearer $token') {
        if (req is http.Request && await _tryRefresh()) {
          final retry = http.Request(req.method, req.url)
            ..headers.addAll(req.headers)
            ..bodyBytes = req.bodyBytes;
          retry.headers['Authorization'] = 'Bearer $token';
          res = await _http.send(retry).then(http.Response.fromStream).timeout(_timeout);
        }
        if (res.statusCode == 401) onUnauthorized?.call();
      }
      if (res.statusCode < 200 || res.statusCode >= 300) throw ApiException(res.statusCode, _errorMessage(res));
      return res;
    } on TimeoutException {
      throw ApiException(0, 'The PipeMind server took too long to answer. Try again.');
    } on http.ClientException {
      // Also covers socket errors on Windows and CORS/network errors in the browser.
      throw ApiException(0, 'Can’t reach the PipeMind server at $baseUrl. Check your connection or the server address in Settings.');
    }
  }

  Future<bool> _tryRefresh() async {
    final rt = refreshToken;
    if (rt == null || rt.isEmpty) return false;
    _refreshing ??= () async {
      try {
        final req = http.Request('POST', _uri('/api/v1/auth/refresh'))
          ..headers.addAll({'Accept': 'application/json', 'Content-Type': 'application/json'})
          ..body = jsonEncode({'refreshToken': rt});
        final res = await _http.send(req).then(http.Response.fromStream).timeout(const Duration(seconds: 15));
        if (res.statusCode < 200 || res.statusCode >= 300) return false;
        final auth = AuthResponse.fromJson(_decode(res) as Map<String, dynamic>);
        token = auth.token;
        tokenExpiresAt = auth.expiresAt;
        if (auth.refreshToken != null) refreshToken = auth.refreshToken;
        onTokenRefreshed?.call(auth);
        return true;
      } catch (_) {
        return false;
      } finally {
        _refreshing = null;
      }
    }();
    return _refreshing!;
  }

  dynamic _decode(http.Response res) {
    if (res.body.isEmpty) return null;
    try {
      return jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      throw ApiException(res.statusCode, 'The server returned an invalid JSON response.');
    }
  }

  String _errorMessage(http.Response res) {
    try {
      final j = jsonDecode(utf8.decode(res.bodyBytes));
      if (j is Map) {
        final errors = j['errors'];
        if (errors is List && errors.isNotEmpty) return '${j['message'] ?? 'Request failed.'} ${errors.join(' ')}';
        if (errors is Map && errors.isNotEmpty) {
          return errors.values.expand((v) => v is List ? v : [v]).join(' ');
        }
        for (final k in ['detail', 'message', 'title']) {
          if (j[k] != null && j[k].toString().isNotEmpty) return j[k].toString();
        }
      }
    } catch (_) {}
    return switch (res.statusCode) {
      401 => 'Your session has expired. Please sign in again.',
      403 => 'You don’t have access to this resource.',
      404 => 'Not found.',
      502 => 'An upstream service is unavailable.',
      _ => 'Request failed (${res.statusCode}).',
    };
  }

  Future<DownloadedFile> _download(String path, String fallbackName) async {
    final req = http.Request('GET', _uri(path));
    req.headers.addAll(_headers()..remove('Accept'));
    final res = await _run(req);
    var name = fallbackName;
    final cd = res.headers['content-disposition'];
    if (cd != null) {
      final star = RegExp(r"filename\*=UTF-8''([^;]+)", caseSensitive: false).firstMatch(cd);
      final plain = RegExp(r'filename="?([^";]+)"?', caseSensitive: false).firstMatch(cd);
      if (star != null) {
        name = Uri.decodeComponent(star.group(1)!);
      } else if (plain != null) {
        name = plain.group(1)!;
      }
    }
    return DownloadedFile(res.bodyBytes, name, res.headers['content-type'] ?? 'application/octet-stream');
  }

  // ───────────────────────── Health ─────────────────────────

  /// GET /health — liveness of the API.
  Future<bool> health() async {
    try {
      final res = await _http.get(_uri('/health')).timeout(const Duration(seconds: 10));
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// GET /health/ready — database, storage and AI service readiness.
  Future<bool> healthReady() async {
    try {
      final res = await _http.get(_uri('/health/ready')).timeout(const Duration(seconds: 10));
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// GET /api/v1/capabilities — discover supported analytical & AutoML capabilities.
  Future<CapabilitiesReport> getCapabilities() async =>
      CapabilitiesReport.fromJson(Map<String, dynamic>.from(await _send('GET', '/api/v1/capabilities') as Map));

  // ───────────────────────── Auth ─────────────────────────

  /// POST /api/v1/auth/register
  Future<AuthResponse> register({required String email, required String password, required String displayName}) async =>
      AuthResponse.fromJson(await _send('POST', '/api/v1/auth/register', body: {
        'email': email,
        'password': password,
        'displayName': displayName,
      }));

  /// POST /api/v1/auth/login
  Future<AuthResponse> login({required String email, required String password}) async =>
      AuthResponse.fromJson(await _send('POST', '/api/v1/auth/login', body: {'email': email, 'password': password}));

  /// GET /api/v1/auth/me
  Future<UserDto> me() async => UserDto.fromJson(await _send('GET', '/api/v1/auth/me'));

  /// POST /api/v1/auth/logout
  Future<void> logout() async {
    if (token == null) return;
    await _send('POST', '/api/v1/auth/logout', body: {
      if (refreshToken != null) 'refreshToken': refreshToken,
    });
  }

  // ───────────────────────── Users ─────────────────────────

  /// GET /api/v1/users/me
  Future<UserProfile> getUserProfile() async => UserProfile.fromJson(await _send('GET', '/api/v1/users/me'));

  /// PUT /api/v1/users/me
  Future<UserProfile> updateUserProfile({required String displayName, Map<String, dynamic>? preferences}) async =>
      UserProfile.fromJson(await _send('PUT', '/api/v1/users/me', body: {
        'displayName': displayName,
        if (preferences != null) 'preferences': preferences,
      }));

  /// GET /api/v1/users/me/preferences
  Future<Map<String, dynamic>> getUserPreferences() async => Map<String, dynamic>.from(await _send('GET', '/api/v1/users/me/preferences') as Map);

  /// PUT /api/v1/users/me/preferences
  Future<void> updateUserPreferences(Map<String, dynamic> preferences) => _send('PUT', '/api/v1/users/me/preferences', body: preferences);

  // ───────────────────────── Datasets ─────────────────────────

  /// POST /api/v1/datasets (multipart) — uploads and profiles the file.
  Future<Dataset> uploadDataset({required Uint8List bytes, required String fileName, required String name, String? description}) async {
    final req = http.MultipartRequest('POST', _uri('/api/v1/datasets'));
    req.headers.addAll(_headers());
    req.fields['Name'] = name;
    if (description != null) req.fields['Description'] = description;
    req.files.add(http.MultipartFile.fromBytes('file', bytes, filename: fileName));
    final res = await _run(req);
    return Dataset.fromJson(_decode(res));
  }

  /// GET /api/v1/datasets
  Future<PagedResponse<Dataset>> listDatasets({int page = 1, int pageSize = 50}) async => PagedResponse.fromJson(
      await _send('GET', '/api/v1/datasets', query: {'page': page, 'pageSize': pageSize}), Dataset.fromJson);

  /// GET /api/v1/datasets/{id}
  Future<Dataset> getDataset(String id) async => Dataset.fromJson(await _send('GET', '/api/v1/datasets/$id'));

  /// DELETE /api/v1/datasets/{id} (soft delete)
  Future<void> deleteDataset(String id) => _send('DELETE', '/api/v1/datasets/$id');

  /// GET /api/v1/datasets/{id}/preview
  Future<DatasetPreview> preview(String id, {int page = 1, int pageSize = 20}) async => DatasetPreview.fromJson(
      await _send('GET', '/api/v1/datasets/$id/preview', query: {'page': page, 'pageSize': pageSize}));

  /// GET /api/v1/datasets/{id}/schema
  Future<DatasetSchema> schema(String id) async => DatasetSchema.fromJson(await _send('GET', '/api/v1/datasets/$id/schema'));

  /// GET /api/v1/datasets/{id}/versions
  Future<List<DatasetVersion>> versions(String id) async =>
      ((await _send('GET', '/api/v1/datasets/$id/versions')) as List).map((e) => DatasetVersion.fromJson(Map<String, dynamic>.from(e))).toList();

  /// GET /api/v1/datasets/{id}/versions/{versionId}
  Future<DatasetVersion> version(String id, String versionId) async =>
      DatasetVersion.fromJson(await _send('GET', '/api/v1/datasets/$id/versions/$versionId'));

  /// GET /api/v1/datasets/{id}/jobs
  Future<List<ProcessingJob>> listJobs(String id) async =>
      ((await _send('GET', '/api/v1/datasets/$id/jobs')) as List)
          .map((e) => ProcessingJob.fromJson(Map<String, dynamic>.from(e)))
          .toList();

  /// POST /api/v1/datasets/{id}/distributions
  Future<DistributionsReport> getDistributions(String id, {List<String>? columns, int bins = 10}) async =>
      DistributionsReport.fromJson(Map<String, dynamic>.from(
        await _send('POST', '/api/v1/datasets/$id/distributions', body: {
          if (columns != null) 'columns': columns,
          'bins': bins,
        }) as Map,
      ));

  /// GET /api/v1/datasets/{id}/recommendations
  Future<DatasetRecommendations> getRecommendations(String id) async =>
      DatasetRecommendations.fromJson(Map<String, dynamic>.from(
        await _send('GET', '/api/v1/datasets/$id/recommendations') as Map,
      ));

  /// GET /api/v1/datasets/{id}/download
  Future<DownloadedFile> downloadDataset(String id, String fallbackName) => _download('/api/v1/datasets/$id/download', fallbackName);

  /// POST /api/v1/datasets/{id}/reprocess
  Future<void> reprocess(String id) => _send('POST', '/api/v1/datasets/$id/reprocess');

  /// POST /api/v1/datasets/{id}/profile
  Future<void> runProfile(String id) => _send('POST', '/api/v1/datasets/$id/profile');

  /// GET /api/v1/datasets/{id}/profile
  Future<DatasetProfile> getProfile(String id) async => DatasetProfile.fromJson(await _send('GET', '/api/v1/datasets/$id/profile'));

  /// GET /api/v1/datasets/{id}/quality
  Future<QualityReport> getQuality(String id) async => QualityReport.fromJson(await _send('GET', '/api/v1/datasets/$id/quality'));

  /// POST /api/v1/datasets/{id}/metrics
  ///
  /// Supported metric types: numeric_summary, group_aggregation, group_counts, correlation.
  Future<Map<String, dynamic>> calculateMetrics(
    String id, {
    required List<String> metricTypes,
    String? groupBy,
    String? timeColumn,
    required List<String> valueColumns,
    int topN = 10,
    bool persist = true,
  }) async {
    final r = await _send('POST', '/api/v1/datasets/$id/metrics', body: {
      'metricTypes': metricTypes,
      'groupBy': groupBy,
      'timeColumn': timeColumn,
      'valueColumns': valueColumns,
      'topN': topN,
      if (!persist) 'persist': false,
    });
    return r is Map ? Map<String, dynamic>.from(r) : <String, dynamic>{};
  }

  /// GET /api/v1/datasets/{id}/metrics — last stored metrics result.
  Future<Map<String, dynamic>> getMetrics(String id) async =>
      Map<String, dynamic>.from(await _send('GET', '/api/v1/datasets/$id/metrics'));

  Future<Map<String, dynamic>> forecast(
    String id, {
    required String dateColumn,
    required String targetColumn,
    required int horizonMonths,
    required String aggregation,
  }) async =>
      Map<String, dynamic>.from(await _send('POST', '/api/v1/datasets/$id/forecast', body: {
        'dateColumn': dateColumn,
        'targetColumn': targetColumn,
        'horizonMonths': horizonMonths,
        'aggregation': aggregation,
      }));

  /// POST /api/v1/datasets/{id}/anomalies
  Future<AnomalyReport> detectAnomalies(String id, {List<String>? columns, String method = 'iqr', double threshold = 1.5}) async =>
      AnomalyReport.fromJson(Map<String, dynamic>.from(await _send('POST', '/api/v1/datasets/$id/anomalies', body: {
        'columns': columns,
        'method': method,
        'threshold': threshold,
      })));

  /// GET /api/v1/datasets/{id}/anomalies
  Future<AnomalyReport> getAnomalies(String id) async =>
      AnomalyReport.fromJson(Map<String, dynamic>.from(await _send('GET', '/api/v1/datasets/$id/anomalies')));

  /// POST /api/v1/datasets/{id}/analyze — one-shot AI answer.
  Future<String> analyze(String id, String question) async {
    final r = await _send('POST', '/api/v1/datasets/$id/analyze', body: {'question': question});
    if (r is Map) return (r['response'] ?? r['answer'] ?? jsonEncode(r)).toString();
    return r?.toString() ?? '';
  }

  /// GET /api/v1/datasets/{id}/insights — stored profile/metrics/anomalies/quality.
  Future<DatasetInsights> insights(String id) async =>
      DatasetInsights(Map<String, dynamic>.from(await _send('GET', '/api/v1/datasets/$id/insights')));

  // ───────────────────────── Cleaning plans ─────────────────────────

  /// POST /api/v1/datasets/{id}/cleaning-plans
  Future<CleaningPlan> createCleaningPlan(String datasetId, {required String name, String? description, required List<CleaningOperation> operations}) async =>
      CleaningPlan.fromJson(await _send('POST', '/api/v1/datasets/$datasetId/cleaning-plans', body: {
        'name': name,
        'description': description,
        'operations': operations.map((o) => o.toJson()).toList(),
      }));

  /// GET /api/v1/datasets/{id}/cleaning-plans
  Future<List<CleaningPlan>> listCleaningPlans(String datasetId) async =>
      ((await _send('GET', '/api/v1/datasets/$datasetId/cleaning-plans')) as List)
          .map((e) => CleaningPlan.fromJson(Map<String, dynamic>.from(e)))
          .toList();

  /// GET /api/v1/datasets/{id}/cleaning-plans/{planId}
  Future<CleaningPlan> getCleaningPlan(String datasetId, String planId) async =>
      CleaningPlan.fromJson(await _send('GET', '/api/v1/datasets/$datasetId/cleaning-plans/$planId'));

  /// POST …/cleaning-plans/{planId}/approve
  Future<void> approveCleaningPlan(String datasetId, String planId) =>
      _send('POST', '/api/v1/datasets/$datasetId/cleaning-plans/$planId/approve');

  /// POST …/cleaning-plans/{planId}/reject
  Future<void> rejectCleaningPlan(String datasetId, String planId) =>
      _send('POST', '/api/v1/datasets/$datasetId/cleaning-plans/$planId/reject');

  /// POST …/cleaning-plans/{planId}/execute
  Future<void> executeCleaningPlan(String datasetId, String planId) =>
      _send('POST', '/api/v1/datasets/$datasetId/cleaning-plans/$planId/execute');

  // ───────────────────────── Conversations ─────────────────────────

  /// POST /api/v1/conversations
  Future<Conversation> createConversation({required String title, String? datasetId}) async =>
      Conversation.fromJson(await _send('POST', '/api/v1/conversations', body: {'title': title, 'datasetId': datasetId}));

  /// GET /api/v1/conversations
  Future<PagedResponse<Conversation>> listConversations({int page = 1, int pageSize = 50}) async => PagedResponse.fromJson(
      await _send('GET', '/api/v1/conversations', query: {'page': page, 'pageSize': pageSize}), Conversation.fromJson);

  /// GET /api/v1/conversations/{id}
  Future<Conversation> getConversation(String id) async => Conversation.fromJson(await _send('GET', '/api/v1/conversations/$id'));

  /// PATCH /api/v1/conversations/{id}
  Future<void> renameConversation(String id, String title) => _send('PATCH', '/api/v1/conversations/$id', body: {'title': title});

  /// DELETE /api/v1/conversations/{id}
  Future<void> deleteConversation(String id) => _send('DELETE', '/api/v1/conversations/$id');

  /// GET /api/v1/conversations/{id}/messages
  Future<List<ChatMessage>> messages(String id, {int page = 1, int pageSize = 100}) async =>
      ((await _send('GET', '/api/v1/conversations/$id/messages', query: {'page': page, 'pageSize': pageSize})) as List)
          .map((e) => ChatMessage.fromJson(Map<String, dynamic>.from(e)))
          .toList();

  /// POST /api/v1/conversations/{id}/messages — returns the assistant reply.
  Future<ChatMessage> sendMessage(String id, String content) async =>
      ChatMessage.fromJson(await _send('POST', '/api/v1/conversations/$id/messages', body: {'content': content}));

  /// POST /api/v1/conversations/{id}/messages/stream — streams SSE assistant reply deltas.
  Stream<CopilotStreamEvent> streamMessage(String id, String content) async* {
    if (token != null && tokenExpiresAt?.isBefore(DateTime.now()) == true) {
      if (!await _tryRefresh()) {
        onUnauthorized?.call();
        throw ApiException(401, 'Your session has expired. Please sign in again.');
      }
    }

    Future<http.StreamedResponse> openStream() {
      final req = http.Request('POST', _uri('/api/v1/conversations/$id/messages/stream'))
        ..headers.addAll({
          'Accept': 'text/event-stream',
          'Content-Type': 'application/json',
          if (token != null) 'Authorization': 'Bearer $token',
        })
        ..body = jsonEncode({'content': content});
      return _http.send(req).timeout(_timeout);
    }

    var streamed = await openStream();
    if (streamed.statusCode == 401 && token != null && await _tryRefresh()) {
      await streamed.stream.drain<void>();
      streamed = await openStream();
    }
    if (streamed.statusCode == 401) onUnauthorized?.call();
    if (streamed.statusCode < 200 || streamed.statusCode >= 300) {
      final res = await http.Response.fromStream(streamed);
      throw ApiException(res.statusCode, _errorMessage(res));
    }

    var buffer = '';
    await for (final chunk in streamed.stream.transform(utf8.decoder)) {
      buffer += chunk;
      while (true) {
        final nl = buffer.indexOf('\n');
        if (nl < 0) break;
        final line = buffer.substring(0, nl).trimRight();
        buffer = buffer.substring(nl + 1);
        if (!line.startsWith('data: ')) continue;
        final raw = line.substring(6).trim();
        if (raw.isEmpty) continue;
        try {
          final json = jsonDecode(raw);
          if (json is Map<String, dynamic>) {
            if (json['delta'] != null) {
              yield CopilotStreamEvent(delta: json['delta'].toString());
            } else if (json['done'] == true) {
              final msgMap = json['message'];
              yield CopilotStreamEvent(
                done: true,
                message: msgMap is Map ? ChatMessage.fromJson(Map<String, dynamic>.from(msgMap)) : null,
              );
            }
          }
        } catch (_) {}
      }
    }
  }

  // ───────────────────────── Agent ─────────────────────────

  /// POST /api/v1/agent/runs
  Future<AgentRun> createAgentRun({required String conversationId, required String query, String? datasetId}) async =>
      AgentRun.fromJson(await _send('POST', '/api/v1/agent/runs', body: {
        'conversationId': conversationId,
        'query': query,
        'datasetId': datasetId,
      }));

  /// GET /api/v1/agent/runs/{runId}
  Future<AgentRun> getAgentRun(String runId) async => AgentRun.fromJson(await _send('GET', '/api/v1/agent/runs/$runId'));

  /// GET /api/v1/agent/runs/{runId}/tools
  Future<List<ToolExecution>> agentRunTools(String runId) async =>
      ((await _send('GET', '/api/v1/agent/runs/$runId/tools')) as List)
          .map((e) => ToolExecution.fromJson(Map<String, dynamic>.from(e)))
          .toList();

  // ───────────────────────── Reports ─────────────────────────

  /// POST /api/v1/datasets/{id}/reports
  Future<Report> createReport(
    String datasetId, {
    required String title,
    String? description,
    String format = 'Html',
    List<String>? includeMetrics,
    bool includeAnomalies = true,
    bool includeAiInsights = true,
  }) async =>
      Report.fromJson(await _send('POST', '/api/v1/datasets/$datasetId/reports', body: {
        'title': title,
        'description': description,
        'format': format,
        'includeMetrics': includeMetrics,
        'includeAnomalies': includeAnomalies,
        'includeAiInsights': includeAiInsights,
      }));

  /// GET /api/v1/reports
  Future<List<Report>> listAllReports() async =>
      ((await _send('GET', '/api/v1/reports')) as List).map((e) => Report.fromJson(Map<String, dynamic>.from(e))).toList();

  /// GET /api/v1/datasets/{id}/reports
  Future<List<Report>> listReports(String datasetId) async =>
      ((await _send('GET', '/api/v1/datasets/$datasetId/reports')) as List).map((e) => Report.fromJson(Map<String, dynamic>.from(e))).toList();

  /// GET /api/v1/reports/{id}
  Future<Report> getReport(String id) async => Report.fromJson(await _send('GET', '/api/v1/reports/$id'));

  /// GET /api/v1/reports/{id}/download
  Future<DownloadedFile> downloadReport(String id, String fallbackName) => _download('/api/v1/reports/$id/download', fallbackName);
  Future<DownloadedFile> downloadReportPdf(String id, String fallbackName) =>
      _download('/api/v1/reports/$id/pdf', fallbackName);

  /// DELETE /api/v1/reports/{id}
  Future<void> deleteReport(String id) => _send('DELETE', '/api/v1/reports/$id');

  // ───────────────────────── AutoML Experiments ─────────────────────────

  /// POST /api/v1/experiments
  Future<MlExperiment> createExperiment({required String datasetId, required String name, required String objective}) async =>
      MlExperiment.fromJson(await _send('POST', '/api/v1/experiments', body: {
        'datasetId': datasetId,
        'name': name,
        'objective': objective,
      }));

  /// GET /api/v1/experiments
  Future<PagedResponse<MlExperiment>> listExperiments({int page = 1, int pageSize = 50}) async =>
      PagedResponse.fromJson(await _send('GET', '/api/v1/experiments', query: {'page': page, 'pageSize': pageSize}), MlExperiment.fromJson);

  /// GET /api/v1/experiments/{id}
  Future<MlExperiment> getExperiment(String id) async => MlExperiment.fromJson(await _send('GET', '/api/v1/experiments/$id'));

  /// GET /api/v1/experiments/{id}/status
  Future<MlExperimentStatus> getExperimentStatus(String id) async => MlExperimentStatus.fromJson(await _send('GET', '/api/v1/experiments/$id/status'));

  /// POST /api/v1/experiments/{id}/approve
  Future<MlExperiment> approveExperiment(String id, {required bool approved, String? correction, List<String>? answers}) async =>
      MlExperiment.fromJson(await _send('POST', '/api/v1/experiments/$id/approve', body: {
        'approved': approved,
        if (correction != null) 'correction': correction,
        if (answers != null) 'answers': answers,
      }));

  /// POST /api/v1/experiments/{id}/resume
  Future<MlExperiment> resumeExperiment(String id, {dynamic decision, bool retryFailed = false}) async =>
      MlExperiment.fromJson(await _send('POST', '/api/v1/experiments/$id/resume', body: {
        if (decision != null) 'decision': decision,
        'retryFailed': retryFailed,
      }));

  /// POST /api/v1/experiments/{id}/cancel
  Future<MlExperiment> cancelExperiment(String id) async => MlExperiment.fromJson(await _send('POST', '/api/v1/experiments/$id/cancel'));

  /// GET /api/v1/experiments/{id}/results
  Future<Map<String, dynamic>> getExperimentResults(String id) async => Map<String, dynamic>.from(await _send('GET', '/api/v1/experiments/$id/results') as Map);

  /// GET /api/v1/experiments/{id}/logs
  Future<Map<String, dynamic>> getExperimentLogs(String id) async => Map<String, dynamic>.from(await _send('GET', '/api/v1/experiments/$id/logs') as Map);

  /// GET /api/v1/experiments/{id}/report
  Future<DownloadedFile> downloadExperimentReportMd(String id, String fallbackName) =>
      _download('/api/v1/experiments/$id/report', fallbackName);

  /// GET /api/v1/experiments/{id}/report/pdf
  Future<DownloadedFile> downloadExperimentReportPdf(String id, String fallbackName) =>
      _download('/api/v1/experiments/$id/report/pdf', fallbackName);

  // ───────────────────────── ML Models ─────────────────────────

  /// GET /api/v1/models
  Future<PagedResponse<MlModel>> listModels({int page = 1, int pageSize = 50}) async =>
      PagedResponse.fromJson(await _send('GET', '/api/v1/models', query: {'page': page, 'pageSize': pageSize}), MlModel.fromJson);

  /// GET /api/v1/models/{id}
  Future<MlModel> getModel(String id) async => MlModel.fromJson(await _send('GET', '/api/v1/models/$id'));

  /// GET /api/v1/models/{id}/versions
  Future<Map<String, dynamic>> getModelVersions(String id) async => Map<String, dynamic>.from(await _send('GET', '/api/v1/models/$id/versions') as Map);

  /// GET /api/v1/models/{id}/download
  Future<DownloadedFile> downloadModel(String id, String fallbackName) => _download('/api/v1/models/$id/download', fallbackName);

  /// POST /api/v1/models/{id}/predict
  Future<ModelPredictionResult> predictModel(String id, List<Map<String, dynamic>> records) async =>
      ModelPredictionResult.fromJson(Map<String, dynamic>.from(
        await _send('POST', '/api/v1/models/$id/predict', body: {'records': records}) as Map,
      ));

  /// POST /api/v1/models/{id}/validate
  Future<ArtifactValidationReport> validateModel(String id) async =>
      ArtifactValidationReport.fromJson(Map<String, dynamic>.from(
        await _send('POST', '/api/v1/models/$id/validate') as Map,
      ));

  /// GET /api/v1/models/{id}/report/pdf
  Future<DownloadedFile> downloadModelReportPdf(String id, String fallbackName) =>
      _download('/api/v1/models/$id/report/pdf', fallbackName);
}
