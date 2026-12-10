import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:project_de_finale_desktop_app/api/api_client.dart';
import 'package:project_de_finale_desktop_app/models/models.dart';

void main() {
  test('browser client sends public API contracts and parses real response shapes', () async {
    const root = '/api/v1';
    const datasets = '$root/datasets';
    const dataset = '$datasets/d1';
    const plans = '$dataset/cleaning-plans';
    const conversations = '$root/conversations';
    const runs = '$root/agent/runs';
    const reports = '$dataset/reports';
    const user = {'id': 'u1', 'email': 'user@example.com', 'displayName': 'Test User'};
    const data = {'id': 'd1', 'name': 'LabCohort', 'status': 'Ready', 'rowCount': 5};
    var unauthorized = 0;
    final api = ZAnalystApi(
      baseUrl: 'https://example.com/',
      token: 'jwt',
      onUnauthorized: () => unauthorized++,
      client: MockClient((request) async {
        final path = request.url.path;
        final method = request.method;
        final body = request.body;
        expect(request.url.host, 'example.com');
        final auth = request.headers['authorization'];
        if (path == '$root/auth/login' || path == '$root/auth/register') {
          expect(auth, isNull);
          final credentials = jsonDecode(body) as Map;
          expect(credentials['email'], user['email']);
          expect(credentials['password'], 'test-password');
          if (path.endsWith('register')) expect(credentials['displayName'], user['displayName']);
          return http.Response(jsonEncode({
            'token': 'jwt',
            'expiresAt': '2030-01-01T00:00:00Z',
            'user': user,
          }), path.endsWith('register') ? 201 : 200);
        }
        expect(auth, 'Bearer jwt');
        final (Object? response, int status) = switch ((method, path)) {
          ('GET', '$root/auth/me') => (user, 200),
          ('GET', '$root/capabilities') => ({
              'max_upload_bytes': 104857600,
              'ai_service_reachable': true,
              'service': {
                'supported_file_formats': ['.csv', '.xlsx', '.xls'],
                'runtime_availability': {'automl_configured': true, 'e2b_configured': true, 'llm_configured': true, 'streaming_chat': true},
                'automl': {'supported_tasks': ['classification', 'regression'], 'algorithms_by_task': {}},
                'capabilities': [
                  {'id': 'dataset_profiling', 'name': 'Dataset Profiling', 'category': 'Data Intelligence', 'available': true, 'execution_mode': 'sync', 'description': 'Schema & stats'}
                ]
              }
            }, 200),
          ('GET', datasets) => ({'items': [data], 'page': 2, 'pageSize': 5, 'totalCount': 6}, 200),
          ('POST', datasets) => (data, 201),
          ('GET', dataset) => (data, 200),
          ('GET', '$dataset/jobs') => ([{'id': 'j1', 'jobType': 'InitialProfile', 'status': 'Completed', 'retryCount': 0}], 200),
          ('POST', '$dataset/distributions') => ({'numeric': [], 'categorical': []}, 200),
          ('GET', '$dataset/recommendations') => ({'row_count': 5, 'column_count': 2, 'suggested_defaults': {}, 'candidate_targets': [], 'recommended_operations': []}, 200),
          ('GET', '$dataset/profile') => ({'row_count': 5}, 200),
          ('GET', '$dataset/quality') => ({'score': 90, 'issues': []}, 200),
          ('POST', '$dataset/anomalies') => ({'total_anomalies': 0, 'anomalies': []}, 200),
          ('POST', plans) => ({'id': 'p1', 'operations': [], 'previewResult': {'rows_removed': 1}}, 201),
          ('POST', '$plans/p1/approve') => (null, 204),
          ('POST', '$plans/p1/execute') => (null, 202),
          ('POST', reports) => ({'id': 'r1', 'datasetId': 'd1', 'format': 'Html'}, 201),
          ('POST', conversations) => ({'id': 'c1', 'title': 'Cohort analysis'}, 201),
          ('POST', '$conversations/c1/messages') => ({'id': 'm1', 'role': 'Assistant', 'content': '# Answer'}, 201),
          ('POST', runs) => ({'id': 'a1', 'status': 'Completed', 'finalResponse': 'Done'}, 201),
          ('GET', '$runs/a1/tools') => ([], 200),
          ('POST', '$root/models/m1/predict') => ({
              'experiment_id': 'e1',
              'thread_id': 't1',
              'feature_columns': ['age'],
              'count': 1,
              'predictions': [1],
            }, 200),
          ('POST', '$root/models/m1/validate') => ({
              'valid': true,
              'experiment_id': 'e1',
              'expected_features': ['age'],
              'sample_predictions': [1],
              'version_warnings': [],
              'version_errors': [],
              'errors': []
            }, 200),
          _ => (null, 401),
        };
        if (path == datasets && method == 'GET') {
          expect(request.url.queryParameters, {'page': '2', 'pageSize': '5'});
        }
        if (path == datasets && method == 'POST') {
          expect(request.headers['content-type'], startsWith('multipart/form-data; boundary='));
          expect(body, contains('name="Name"'));
          expect(body, contains('name="file"; filename="cohort.csv"'));
        }
        if (path == '$dataset/anomalies') {
          expect(jsonDecode(body), {'columns': ['amount'], 'method': 'zscore', 'threshold': 2.0});
        }
        if (path == plans) {
          expect(jsonDecode(body)['operations'], [{'type': 'remove_duplicates'}]);
        }
        if (path == runs) {
          expect(jsonDecode(body), {'conversationId': 'c1', 'datasetId': 'd1', 'query': 'Summarize'});
        }
        return http.Response(response == null ? '' : jsonEncode(response), status);
      }),
    );
    addTearDown(api.close);

    final session = await api.login(email: 'user@example.com', password: 'test-password');
    expect(session.expiresAt.toUtc(), DateTime.utc(2030));
    expect((await api.register(email: 'user@example.com', password: 'test-password', displayName: 'Test User')).token, 'jwt');
    expect((await api.me()).id, 'u1');
    final caps = await api.getCapabilities();
    expect(caps.maxUploadBytes, 104857600);
    expect(caps.supports('dataset_profiling'), isTrue);
    expect((await api.listDatasets(page: 2, pageSize: 5)).items.single.id, 'd1');
    expect((await api.uploadDataset(bytes: Uint8List.fromList(utf8.encode('amount\n1')), fileName: 'cohort.csv', name: 'LabCohort')).id, 'd1');
    expect((await api.getDataset('d1')).id, 'd1');
    expect((await api.listJobs('d1')).single.jobType, 'InitialProfile');
    expect((await api.getDistributions('d1')).numeric, isEmpty);
    expect((await api.getRecommendations('d1')).rowCount, 5);
    await api.getProfile('d1');
    await api.getQuality('d1');
    await api.detectAnomalies('d1', columns: ['amount'], method: 'zscore', threshold: 2);
    expect((await api.createCleaningPlan('d1', name: 'Deduplicate', operations: [CleaningOperation(type: 'remove_duplicates')])).rowsRemoved, 1);
    await api.approveCleaningPlan('d1', 'p1');
    await api.executeCleaningPlan('d1', 'p1');
    expect((await api.createReport('d1', title: 'Lab Summary')).format, 'Html');
    expect((await api.createConversation(title: 'Cohort analysis')).id, 'c1');
    expect((await api.sendMessage('c1', 'Summarize')).content, '# Answer');
    expect((await api.createAgentRun(conversationId: 'c1', datasetId: 'd1', query: 'Summarize')).finalResponse, 'Done');
    expect(await api.agentRunTools('a1'), isEmpty);
    expect((await api.predictModel('m1', [{'age': 42}])).predictions.single, 1);
    expect((await api.validateModel('m1')).valid, isTrue);
    await expectLater(api.getDataset('expired'), throwsA(isA<ApiException>()));
    expect(unauthorized, 1);
  });

  test('AutoML experiments, models, user profile and refresh contracts work', () async {
    const root = '/api/v1';
    final api = ZAnalystApi(
      baseUrl: 'https://example.com',
      token: 'old-jwt',
      refreshToken: 'rt-1',
      client: MockClient((request) async {
        final p = request.url.path;
        final m = request.method;
        if (m == 'POST' && p == '$root/auth/refresh') {
          return http.Response(jsonEncode({
            'token': 'new-jwt',
            'refreshToken': 'rt-2',
            'expiresAt': '2030-01-01T00:00:00Z',
            'user': {'id': 'u1', 'email': 'u@example.com', 'displayName': 'Alice'},
          }), 200);
        }
        if (m == 'GET' && p == '$root/users/me') {
          if (request.headers['authorization'] == 'Bearer old-jwt') {
            return http.Response('', 401);
          }
          expect(request.headers['authorization'], 'Bearer new-jwt');
          return http.Response(jsonEncode({'id': 'u1', 'email': 'u@example.com', 'displayName': 'Alice'}), 200);
        }
        if (m == 'POST' && p == '$root/experiments') {
          return http.Response(jsonEncode({
            'id': 'e1',
            'datasetId': 'd1',
            'name': 'Outcome Model',
            'objective': 'Predict outcome',
            'status': 'AwaitingApproval',
            'threadId': 'thr-1',
            'pendingInterrupt': {'kind': 'assessment_approval', 'target_column': 'outcome'},
          }), 202);
        }
        if (m == 'GET' && p == '$root/models') {
          return http.Response(jsonEncode({
            'items': [
              {
                'id': 'm1',
                'experimentId': 'e1',
                'modelId': 'rf_1',
                'modelName': 'Random Forest',
                'algorithm': 'RandomForestClassifier',
                'isSelected': true,
                'validationScore': 0.91,
              }
            ],
            'page': 1,
            'pageSize': 50,
            'totalCount': 1,
            'hasNext': false,
          }), 200);
        }
        return http.Response('', 404);
      }),
    );
    addTearDown(api.close);

    final profile = await api.getUserProfile();
    expect(profile.displayName, 'Alice');
    expect(api.token, 'new-jwt');
    expect(api.refreshToken, 'rt-2');

    final exp = await api.createExperiment(datasetId: 'd1', name: 'Outcome Model', objective: 'Predict outcome');
    expect(exp.isWaitingApproval, isTrue);

    final models = await api.listModels();
    expect(models.items.single.isSelected, isTrue);
  });

  test('production /api baseUrl avoids double /api/api prefix', () async {
    Uri? seenUri;
    final api = ZAnalystApi(
      baseUrl: 'https://pipemind.duckdns.org/api',
      client: MockClient((request) async {
        seenUri = request.url;
        return http.Response(jsonEncode({
          'token': 'jwt',
          'expiresAt': '2030-01-01T00:00:00Z',
          'user': {'id': 'u1', 'email': 'u@example.com', 'displayName': 'Alice'},
        }), 200);
      }),
    );
    addTearDown(api.close);
    await api.login(email: 'u@example.com', password: 'pw');
    expect(seenUri.toString(), 'https://pipemind.duckdns.org/api/v1/auth/login');
  });
}
