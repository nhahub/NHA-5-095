import 'package:flutter_test/flutter_test.dart';
import 'package:project_de_finale_desktop_app/core/dashboard_engine.dart';
import 'package:project_de_finale_desktop_app/core/dataset_inspector.dart';
import 'package:project_de_finale_desktop_app/core/format.dart';
import 'package:project_de_finale_desktop_app/models/models.dart';

void main() {
  test('number formatting', () {
    expect(fmtInt(12480), '12,480');
    expect(fmtCompact(8450000), '8.45M');
    expect(fmtCompact(742000), '742K');
  });

  test('stripModuleTag removes legacy module tags cleanly', () {
    expect(stripModuleTag('[module:sales] Q3 export'), 'Q3 export');
    expect(stripModuleTag('[module:hr] Staff directory'), 'Staff directory');
    expect(stripModuleTag('Clinical study cohort'), 'Clinical study cohort');
    expect(stripModuleTag(null), '');
  });

  test('DatasetInspector discovers arbitrary domain column roles', () {
    final profile = DatasetProfile(
      rowCount: 1500,
      columnCount: 5,
      duplicateRows: 0,
      columns: [
        ColumnProfile(
          name: 'patient_id',
          type: 'categorical',
          semanticRole: 'identifier',
          missingCount: 0,
          missingPercentage: 0,
          uniqueCount: 1500,
          isConstant: false,
          isHighCardinality: true,
        ),
        ColumnProfile(
          name: 'admission_date',
          type: 'datetime',
          semanticRole: 'datetime',
          missingCount: 0,
          missingPercentage: 0,
          uniqueCount: 180,
          isConstant: false,
          isHighCardinality: false,
        ),
        ColumnProfile(
          name: 'department',
          type: 'categorical',
          semanticRole: 'categorical',
          missingCount: 0,
          missingPercentage: 0,
          uniqueCount: 4,
          topCategories: const {'Cardiology': 400, 'Neurology': 300},
          isConstant: false,
          isHighCardinality: false,
        ),
        ColumnProfile(
          name: 'systolic_bp',
          type: 'numeric',
          semanticRole: 'numeric',
          missingCount: 5,
          missingPercentage: 0.3,
          uniqueCount: 80,
          mean: 124.5,
          min: 90,
          max: 190,
          isConstant: false,
          isHighCardinality: false,
        ),
        ColumnProfile(
          name: 'constant_flag',
          type: 'numeric',
          semanticRole: 'numeric',
          missingCount: 0,
          missingPercentage: 0,
          uniqueCount: 1,
          mean: 1,
          min: 1,
          max: 1,
          isConstant: true,
          isHighCardinality: false,
        ),
      ],
    );

    final inspector = DatasetInspector(profile);
    final cfg = inspector.suggestDefaultConfig();
    expect(cfg.dateColumn, 'admission_date');
    expect(cfg.groupByColumn, 'department');
    expect(cfg.measureColumns, ['systolic_bp']);
    expect(cfg.measureColumns, isNot(contains('constant_flag')));
  });

  test('monthly bucketing and period change', () {
    final s = DashboardEngine.byMonth({'2025-07-03': 10, '2025-07-20 00:00:00': 5, '2025-08-01': 30})!;
    expect(s.length, 2);
    expect(s.first.value, 15);
    expect(DashboardEngine.periodChange(s)!.pct, 100);
  });
}
