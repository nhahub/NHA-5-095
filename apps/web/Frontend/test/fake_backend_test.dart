import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:project_de_finale_desktop_app/core/app_state.dart';
import 'package:project_de_finale_desktop_app/core/theme.dart';
import 'package:project_de_finale_desktop_app/main.dart';

/// A fake TheAnalyst API returning domain-independent clinical/laboratory telemetry payloads
/// in the exact backend shapes (camelCase DTOs + Python snake_case profile/metrics).
const dsId = _dsId;
const _dsId = '11111111-1111-1111-1111-111111111111';

Map<String, dynamic> _col(String name, String type, int unique, {int missing = 0, double? mean, Map<String, int>? top, String? role}) => {
      'name': name,
      'type': type,
      'semantic_role': role,
      'missing_count': missing,
      'missing_percentage': missing / 12480 * 100,
      'unique_count': unique,
      'mean': mean,
      'min': mean == null ? null : 1.0,
      'max': mean == null ? null : 999.0,
      'top_categories': top,
      'is_constant': false,
      'is_high_cardinality': false,
    };

final _profile = {
  'row_count': 12480,
  'column_count': 6,
  'duplicate_rows': 23,
  'columns': {
    'Patient_ID': _col('Patient_ID', 'categorical', 9812, role: 'identifier'),
    'Visit_Date': _col('Visit_Date', 'datetime', 92, role: 'datetime'),
    'Ward': _col('Ward', 'categorical', 5, missing: 214, top: {'Cardiology': 4600, 'Oncology': 3300, 'Neurology': 2100, 'ICU': 1500, 'General': 766}),
    'Biomarker_Level': _col('Biomarker_Level', 'numeric', 4207, mean: 677.08),
    'Dosage_Mg': _col('Dosage_Mg', 'numeric', 312, mean: 24.9),
    'Readmitted': _col('Readmitted', 'categorical', 2, top: {'No': 9800, 'Yes': 2680}),
  },
};

final _quality = {
  'score': 92,
  'issues': [
    {'severity': 'warning', 'column': null, 'issue': 'Dataset has 23 duplicate rows (0.2%).', 'recommendation': 'Consider removing duplicate rows.'},
    {'severity': 'info', 'column': 'Ward', 'issue': 'Column has 214 missing values (1.7%).', 'recommendation': 'Impute missing values or drop rows.'},
  ],
};

final _dataset = {
  'id': _dsId,
  'name': 'clinical_cohort_study',
  'description': 'Multi-ward clinical observation telemetry',
  'originalFileName': 'clinical_cohort_study.xlsx',
  'fileFormat': 'xlsx',
  'fileSizeBytes': 2400000,
  'status': 'Ready',
  'rowCount': 12480,
  'columnCount': 6,
  'qualityScore': 92,
  'createdAt': '2026-11-20T10:00:00Z',
  'updatedAt': '2026-11-20T12:00:00Z',
};

Map<String, dynamic> _metrics(Map<String, dynamic> req) {
  final types = List<String>.from(req['metricTypes']);
  final values = List<String>.from(req['valueColumns']);
  final by = req['groupBy'] as String?;
  final out = <String, dynamic>{};
  if (types.contains('numeric_summary')) {
    out['numeric_summary'] = {
      for (final v in values)
        v: {'count': 12480, 'sum': v == 'Biomarker_Level' ? 8450000.0 : 38700.0, 'mean': 677.08, 'median': 512.0, 'std': 110.2, 'min': 1.0, 'max': 999.0},
    };
  }
  if (types.contains('correlation') && values.length >= 2) {
    out['correlation'] = {
      values[0]: {values[0]: 1.0, values[1]: 0.42},
      values[1]: {values[0]: 0.42, values[1]: 1.0},
    };
  }
  if ((types.contains('group_aggregation') || types.contains('group_counts')) && by != null) {
    final labels = by == 'Visit_Date'
        ? [for (var m = 0; m < 6; m++) '2025-0${m + 1}-01']
        : ['Cardiology', 'Oncology', 'Neurology', 'ICU', 'General'];
    if (types.contains('group_counts')) {
      out['group_counts'] = {
        'labels': labels,
        'counts': [for (var i = 0; i < labels.length; i++) 630 - i],
      };
    }
    if (types.contains('group_aggregation')) {
      out['group_aggregation'] = {
        for (final v in values)
          v: {
            'labels': labels,
            'sum': [for (var i = 0; i < labels.length; i++) 120000.0 - i * 1000],
            'mean': [for (var i = 0; i < labels.length; i++) 55.0],
          },
      };
    }
  }
  return out;
}

http.Client fakeBackend() => MockClient((req) async {
      final p = req.url.path;
      http.Response json(Object body, [int code = 200]) => http.Response(jsonEncode(body), code, headers: {'content-type': 'application/json'});
      if (p == '/health' || p == '/health/ready') return http.Response('Healthy', 200);
      if (p == '/api/v1/auth/me' || p == '/api/v1/users/me') {
        return json({'id': 'u1', 'email': 'tester@example.com', 'displayName': 'Dr. Rivera', 'createdAt': '2026-01-01T00:00:00Z'});
      }
      if (p == '/api/v1/capabilities') {
        return json({
          'max_upload_bytes': 104857600,
          'ai_service_reachable': true,
          'service': {
            'supported_file_formats': ['.csv', '.xlsx', '.xls'],
            'runtime_availability': {'automl_configured': true, 'e2b_configured': true, 'llm_configured': true, 'streaming_chat': true},
            'automl': {'supported_tasks': ['classification', 'regression'], 'algorithms_by_task': {}},
            'capabilities': [
              {'id': 'dataset_profiling', 'name': 'Dataset Profiling', 'category': 'Data Intelligence', 'available': true, 'execution_mode': 'sync', 'description': 'Schema analysis'}
            ]
          }
        });
      }
      if (p == '/api/v1/datasets' && req.method == 'GET') {
        return json({'items': [_dataset], 'page': 1, 'pageSize': 100, 'totalCount': 1, 'totalPages': 1, 'hasNext': false, 'hasPrevious': false});
      }
      if (p == '/api/v1/datasets/$_dsId') return json({..._dataset, 'schema': null, 'profile': _profile, 'quality': _quality, 'errorMessage': null});
      if (p.endsWith('/profile')) return json(_profile);
      if (p.endsWith('/quality')) return json(_quality);
      if (p.endsWith('/schema')) {
        return json({'columns': ['Patient_ID', 'Visit_Date', 'Ward', 'Biomarker_Level', 'Dosage_Mg', 'Readmitted'], 'dtypes': {'Ward': 'object', 'Biomarker_Level': 'float64'}, 'numericColumns': ['Biomarker_Level', 'Dosage_Mg'], 'categoricalColumns': ['Patient_ID', 'Ward', 'Readmitted'], 'rowCount': 12480, 'columnCount': 6});
      }
      if (p.endsWith('/preview')) {
        return json({
          'rows': 12480,
          'columns': 6,
          'columnNames': ['Patient_ID', 'Visit_Date', 'Ward', 'Biomarker_Level'],
          'dtypes': {'Patient_ID': 'string', 'Visit_Date': 'datetime', 'Ward': 'string', 'Biomarker_Level': 'float64'},
          'sampleRows': [
            {'Patient_ID': 'P-001', 'Visit_Date': '2025-05-01', 'Ward': 'Cardiology', 'Biomarker_Level': 640.5},
          ],
          'page': 1,
          'pageSize': 15,
          'hasNext': true,
        });
      }
      if (p.endsWith('/jobs')) return json([{'id': 'j1', 'jobType': 'InitialProfile', 'status': 'Completed', 'retryCount': 0}]);
      if (p.endsWith('/recommendations')) {
        return json({
          'row_count': 12480,
          'column_count': 6,
          'quality_score': 92,
          'suggested_defaults': {'date_column': 'Visit_Date', 'group_by': 'Ward', 'value_columns': ['Biomarker_Level', 'Dosage_Mg']},
          'candidate_targets': [
            {'column': 'Readmitted', 'task_type': 'classification', 'recommended_metric': 'roc_auc', 'reason': 'Binary outcome with balanced classes'}
          ],
          'recommended_operations': []
        });
      }
      if (p.endsWith('/distributions')) {
        return json({
          'numeric': [
            {
              'column': 'Biomarker_Level',
              'count': 12480,
              'missing_count': 0,
              'min': 1.0,
              'q25': 300.0,
              'median': 512.0,
              'q75': 810.0,
              'max': 999.0,
              'mean': 677.08,
              'std': 110.2,
              'skewness': 0.35,
              'bins': [
                {'start': 0.0, 'end': 500.0, 'count': 6000},
                {'start': 500.0, 'end': 1000.0, 'count': 6480}
              ]
            }
          ],
          'categorical': [
            {
              'column': 'Ward',
              'type': 'categorical',
              'unique_count': 5,
              'missing_count': 214,
              'top_values': [
                {'label': 'Cardiology', 'count': 4600, 'percentage': 36.8}
              ]
            }
          ]
        });
      }
      if (p.endsWith('/cleaning-plans')) return json([]);
      if (p.endsWith('/versions')) {
        return json([
          {'id': 'v1', 'versionNumber': 1, 'changeDescription': 'Original upload', 'fileSizeBytes': 2400000, 'rowCount': 12480, 'columnCount': 6, 'createdAt': '2026-11-20T10:00:00Z'}
        ]);
      }
      if (p.endsWith('/anomalies') && req.method == 'GET') return json({'message': 'No anomaly analysis yet.'}, 404);
      if (p.endsWith('/metrics') && req.method == 'POST') return json(_metrics(jsonDecode(req.body)));
      if (p.endsWith('/metrics') && req.method == 'GET') return json({});
      if (p.endsWith('/insights')) return json({'profile': _profile, 'metrics': null, 'anomalies': null, 'quality': _quality});
      if (p == '/api/v1/conversations') return json({'items': [], 'page': 1, 'pageSize': 100, 'totalCount': 0, 'hasNext': false});
      if (p == '/api/v1/experiments') return json({'items': [], 'page': 1, 'pageSize': 20, 'totalCount': 0, 'hasNext': false});
      if (p == '/api/v1/models') return json({'items': [], 'page': 1, 'pageSize': 20, 'totalCount': 0, 'hasNext': false});
      if (p.endsWith('/reports')) return json([]);
      return json({'detail': 'not faked: ${req.method} $p'}, 404);
    });

void main() {
  setUp(() => useGoogleFonts = false);

  testWidgets('domain-independent screens render real-shaped clinical dataset', (tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({
      'token': 't',
      'tokenExpiresAt': DateTime.now().add(const Duration(hours: 1)).toIso8601String(),
      'user': jsonEncode({'id': 'u1', 'email': 'tester@example.com', 'displayName': 'Dr. Rivera', 'createdAt': null}),
    });
    final prefs = await SharedPreferences.getInstance();
    final s = AppState(prefs, httpClient: fakeBackend());
    await tester.pumpWidget(ChangeNotifierProvider.value(value: s, child: const ZAnalystApp()));

    Future<void> settle() async {
      for (var i = 0; i < 12; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    await settle();
    expect(find.text('Turn Your Data Into Intelligent Models'), findsWidgets);
    final newExperiment = find.text('New Experiment').first;
    await tester.tap(newExperiment);
    await settle();
    expect(s.route, AppRoute.experiments);

    s.go(AppRoute.home);
    await settle();
    final trainedModels = find.text('View Trained Models');
    await tester.ensureVisible(trainedModels);
    await tester.tap(trainedModels);
    await settle();
    expect(s.route, AppRoute.models);

    s.go(AppRoute.home);
    await settle();
    s.setSearch('clinical_cohort');
    await settle();
    final dataset = find.text('clinical_cohort_study');
    await tester.ensureVisible(dataset);
    await tester.tap(dataset);
    await settle();
    expect(s.route, AppRoute.profile);

    await tester.runAsync(() => s.openDataset(_dsId));
    s.go(AppRoute.profile);
    await settle();
    expect(find.text('12,480'), findsOneWidget);
    expect(find.text('Data preview'), findsOneWidget);
    expect(find.textContaining('Duplicate records'), findsOneWidget);

    s.go(AppRoute.dashboard);
    await settle();
    await tester.runAsync(() => Future.delayed(const Duration(milliseconds: 250)));
    await settle();
    expect(find.text('Exploratory Analysis'), findsWidgets);
    expect(find.text('Correlation matrix'), findsOneWidget);
    expect(find.text('Numeric distributions'), findsOneWidget);

    s.go(AppRoute.copilot);
    await settle();
    expect(find.text('AI Copilot'), findsWidgets);

    s.go(AppRoute.reports);
    await settle();
    expect(find.text('No reports yet'), findsOneWidget);
  });
}
