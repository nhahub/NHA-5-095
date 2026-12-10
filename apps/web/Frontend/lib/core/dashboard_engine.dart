import 'dart:math' as math;

import '../api/api_client.dart';
import '../models/models.dart';
import 'dataset_inspector.dart';
import 'format.dart';

class Kpi {
  Kpi(this.label, this.value, {this.suffix = '', this.delta, this.deltaUp, this.caption = '', this.available = true});
  final String label;
  final String value;
  final String suffix;
  final String? delta;
  final bool? deltaUp;
  final String caption;
  final bool available;

  factory Kpi.unavailable(String label, String reason) => Kpi(label, 'Unavailable', caption: reason, available: false);
}

class BarItem {
  BarItem(this.label, this.value, this.display);
  final String label;
  final double value;
  final String display;
}

enum PanelKind { hbars, vbars, donut, table, series }

class Panel {
  Panel({
    required this.title,
    this.subtitle = '',
    required this.kind,
    this.items = const [],
    this.columns = const [],
    this.rows = const [],
    this.note,
    this.unavailable,
  });
  final String title;
  final String subtitle;
  final PanelKind kind;
  final List<BarItem> items;
  final List<String> columns;
  final List<List<String>> rows;
  final String? note;

  /// When set, the panel can't be drawn and shows this reason instead.
  final String? unavailable;
}

class CorrelationMatrixData {
  CorrelationMatrixData({required this.columns, required this.values});
  final List<String> columns;
  final Map<String, Map<String, double?>> values;

  bool get isEmpty => columns.length < 2 || values.isEmpty;
}

class DashboardData {
  DashboardData({
    required this.datasetId,
    required this.config,
    required this.kpis,
    required this.trend,
    required this.panels,
    required this.correlation,
    this.distributions,
    this.recommendations,
    this.metricsError,
    required this.context,
    required this.computedAt,
  });

  final String datasetId;
  final AnalysisConfig config;
  final List<Kpi> kpis;
  final Panel trend;
  final List<Panel> panels;
  final CorrelationMatrixData correlation;
  final DistributionsReport? distributions;
  final DatasetRecommendations? recommendations;
  final String? metricsError;

  /// Plain-text summary of the calculated results, used to ground Copilot prompts.
  final String context;
  final DateTime computedAt;

  List<String> get sharedResults => [
        ...kpis.where((k) => k.available).map((k) => k.label),
        if (trend.unavailable == null) trend.title,
        ...panels.where((p) => p.unavailable == null).map((p) => p.title),
        if (!correlation.isEmpty) 'Correlation matrix',
        if (distributions != null && (distributions!.numeric.isNotEmpty || distributions!.categorical.isNotEmpty))
          'Column distributions',
      ];
}

/// Domain-independent exploratory analytics engine powered by PipeMind's
/// `/profile`, `/metrics`, `/distributions`, and `/recommendations` endpoints.
class DashboardEngine {
  DashboardEngine(this.api, this.dataset, {AnalysisConfig? config}) : _overrideConfig = config;

  final ZAnalystApi api;
  final Dataset dataset;
  final AnalysisConfig? _overrideConfig;

  String? metricsError;
  late DatasetProfile profile;

  Future<DashboardData> build() async {
    profile = dataset.profile ?? await api.getProfile(dataset.id);

    DatasetRecommendations? recs;
    try {
      recs = await api.getRecommendations(dataset.id);
    } on ApiException {
      recs = null;
    }

    final inspector = DatasetInspector(profile, recommendations: recs);
    final suggested = inspector.suggestDefaultConfig();
    final cfg = _overrideConfig ?? suggested;

    final measures = cfg.measureColumns
        .where((c) => profile.column(c)?.isNumeric ?? false)
        .toList();
    final primaryMeasure = measures.isNotEmpty ? measures.first : null;
    final dateCol = (cfg.dateColumn != null && profile.column(cfg.dateColumn) != null)
        ? cfg.dateColumn
        : null;
    final groupCol = (cfg.groupByColumn != null && profile.column(cfg.groupByColumn) != null)
        ? cfg.groupByColumn
        : null;

    // 1. Numeric summaries + correlation matrix in one backend call when numeric columns exist.
    final numericSummary = <String, Map<String, double?>>{};
    var correlation = CorrelationMatrixData(columns: const [], values: const {});
    final metricCols = (measures.isNotEmpty ? measures : inspector.allNumericColumns.take(8).map((c) => c.name).toList());
    if (metricCols.isNotEmpty) {
      final types = <String>['numeric_summary', if (metricCols.length >= 2) 'correlation'];
      try {
        final r = await api.calculateMetrics(
          dataset.id,
          metricTypes: types,
          valueColumns: metricCols,
          persist: true,
        );
        final ns = (r['numeric_summary'] as Map?) ?? {};
        for (final c in metricCols) {
          final m = ns[c];
          if (m is Map) {
            numericSummary[c] = {
              'count': (m['count'] as num?)?.toDouble(),
              'sum': (m['sum'] as num?)?.toDouble(),
              'mean': (m['mean'] as num?)?.toDouble(),
              'median': (m['median'] as num?)?.toDouble(),
              'std': (m['std'] as num?)?.toDouble(),
              'min': (m['min'] as num?)?.toDouble(),
              'max': (m['max'] as num?)?.toDouble(),
            };
          }
        }
        final rawCorr = r['correlation'];
        if (rawCorr is Map && rawCorr.isNotEmpty) {
          final cols = rawCorr.keys.map((e) => e.toString()).toList();
          final matrix = <String, Map<String, double?>>{};
          for (final rowKey in cols) {
            final rowMap = rawCorr[rowKey];
            if (rowMap is Map) {
              matrix[rowKey] = {
                for (final colKey in cols) colKey: (rowMap[colKey] as num?)?.toDouble(),
              };
            }
          }
          correlation = CorrelationMatrixData(columns: cols, values: matrix);
        }
      } on ApiException catch (e) {
        metricsError ??= e.message;
        for (final c in metricCols) {
          final p = profile.column(c);
          if (p != null) {
            numericSummary[c] = {
              'mean': p.mean,
              'median': p.median,
              'std': p.std,
              'min': p.min,
              'max': p.max,
              'sum': p.mean == null ? null : p.mean! * (profile.rowCount - p.missingCount),
            };
          }
        }
      }
    }

    // 2. Time series trend (when a date column and numeric measure are available).
    List<({DateTime month, double value})>? monthly;
    if (dateCol != null && primaryMeasure != null) {
      final g = await _group(dateCol, [primaryMeasure], topN: 100000);
      final m = g?[primaryMeasure];
      if (m != null) {
        monthly = byMonth(m.map((k, v) => MapEntry(k, v.sum)));
      }
    } else if (dateCol != null) {
      final counts = await _counts(dateCol, topN: 100000);
      if (counts != null) monthly = byMonth(counts);
    }
    final change = monthly == null ? null : periodChange(monthly);

    // 3. Distributions (histograms & categorical counts).
    DistributionsReport? distributions;
    try {
      distributions = await api.getDistributions(dataset.id, bins: 8);
    } on ApiException {
      distributions = null;
    }

    // 4. Build dynamic KPIs reflecting the actual dataset.
    final completeness = (100.0 - profile.missingCellPct).clamp(0.0, 100.0);
    final kpis = <Kpi>[
      Kpi('Rows', fmtInt(profile.rowCount), caption: '${fmtInt(profile.columnCount)} columns'),
      Kpi(
        'Completeness',
        completeness.toStringAsFixed(1),
        suffix: '%',
        caption: '${fmtInt(profile.totalMissing)} missing cells · ${fmtInt(profile.duplicateRows)} duplicates',
      ),
    ];

    if (primaryMeasure != null && numericSummary[primaryMeasure] != null) {
      final s = numericSummary[primaryMeasure]!;
      if (s['sum'] != null) {
        kpis.add(Kpi(
          'Sum ($primaryMeasure)',
          fmtCompact(s['sum']),
          delta: change == null ? null : '${change.pct >= 0 ? '▲' : '▼'} ${fmtSigned(change.pct)}',
          deltaUp: change == null ? null : change.pct >= 0,
          caption: change?.label ?? 'Total across non-null rows',
        ));
      }
      if (s['mean'] != null) {
        kpis.add(Kpi(
          'Mean ($primaryMeasure)',
          fmtNum(s['mean'], decimals: 2),
          caption: 'Median ${fmtNum(s['median'], decimals: 2)} · σ ${fmtNum(s['std'], decimals: 2)}',
        ));
      }
    }
    if (groupCol != null) {
      final gp = profile.column(groupCol);
      kpis.add(Kpi(
        'Distinct ($groupCol)',
        fmtInt(gp?.uniqueCount ?? 0),
        caption: gp?.topCategories.isNotEmpty == true ? 'Top: ${gp!.topCategories.keys.first}' : 'Grouping dimension',
      ));
    }
    if (change != null) {
      kpis.add(Kpi(
        'Period Change',
        change.pct.toStringAsFixed(1),
        suffix: '%',
        deltaUp: change.pct >= 0,
        caption: change.label,
      ));
    }

    // 5. Trend panel.
    final trend = monthly == null
        ? Panel(
            title: primaryMeasure != null ? 'Time trend · $primaryMeasure' : 'Record volume over time',
            kind: PanelKind.series,
            unavailable: dateCol == null
                ? 'Select a date/time column to view monthly trends.'
                : 'Values in "$dateCol" could not be bucketed into calendar months.',
          )
        : Panel(
            title: primaryMeasure != null ? '$primaryMeasure over time' : 'Records over time',
            subtitle: '$dateCol · ${monthShort(monthly.first.month.month)} ${monthly.first.month.year} – ${monthShort(monthly.last.month.month)} ${monthly.last.month.year}',
            kind: PanelKind.series,
            items: [
              for (final p in monthly.length > 12 ? monthly.sublist(monthly.length - 12) : monthly)
                BarItem(monthShort(p.month.month), p.value, fmtCompact(p.value)),
            ],
          );

    // 6. Group breakdown panels (horizontal bar + donut share) and numeric summary table.
    Panel groupBarPanel;
    Panel groupSharePanel;
    if (groupCol == null) {
      groupBarPanel = Panel(
        title: 'Dimension breakdown',
        kind: PanelKind.hbars,
        unavailable: 'Select a categorical or boolean column to group records.',
      );
      groupSharePanel = Panel(
        title: 'Category distribution',
        kind: PanelKind.donut,
        unavailable: 'Select a categorical or boolean column to inspect share.',
      );
    } else if (primaryMeasure != null) {
      final g = (await _group(groupCol, [primaryMeasure], topN: 10))?[primaryMeasure];
      if (g != null && g.isNotEmpty) {
        groupBarPanel = Panel(
          title: '$primaryMeasure by $groupCol',
          subtitle: 'Sum · top ${g.length.clamp(1, 8)}',
          kind: PanelKind.hbars,
          items: [for (final e in g.entries.take(8)) BarItem(e.key, e.value.sum, fmtCompact(e.value.sum))],
        );
        final shareValues = g.map((k, v) => MapEntry(k, math.max(0.0, v.sum)));
        groupSharePanel = Panel(
          title: 'Share by $groupCol',
          subtitle: 'Proportion of $primaryMeasure',
          kind: PanelKind.donut,
          items: _shares(shareValues, profile.column(groupCol)?.uniqueCount),
        );
      } else {
        final counts = await _counts(groupCol, topN: 12) ?? {};
        groupBarPanel = Panel(
          title: 'Records by $groupCol',
          subtitle: 'Row count',
          kind: PanelKind.hbars,
          items: [for (final e in counts.entries.take(8)) BarItem(e.key, e.value, fmtInt(e.value))],
        );
        groupSharePanel = Panel(
          title: 'Share by $groupCol',
          subtitle: 'Proportion of rows',
          kind: PanelKind.donut,
          items: _shares(counts, profile.column(groupCol)?.uniqueCount),
        );
      }
    } else {
      final counts = await _counts(groupCol, topN: 12) ?? {};
      groupBarPanel = Panel(
        title: 'Records by $groupCol',
        subtitle: 'Row count',
        kind: PanelKind.hbars,
        items: [for (final e in counts.entries.take(8)) BarItem(e.key, e.value, fmtInt(e.value))],
      );
      groupSharePanel = Panel(
        title: 'Share by $groupCol',
        subtitle: 'Proportion of rows',
        kind: PanelKind.donut,
        items: _shares(counts, profile.column(groupCol)?.uniqueCount),
      );
    }

    // 7. Numeric summary statistics table across active numeric measures.
    final summaryTable = numericSummary.isEmpty
        ? Panel(
            title: 'Numeric summary statistics',
            kind: PanelKind.table,
            unavailable: 'No numeric columns detected in this dataset.',
          )
        : Panel(
            title: 'Numeric summary statistics',
            subtitle: '${numericSummary.length} numeric column(s)',
            kind: PanelKind.table,
            columns: const ['Column', 'Min', 'Mean', 'Median', 'Std Dev', 'Max'],
            rows: [
              for (final e in numericSummary.entries.take(8))
                [
                  e.key,
                  fmtNum(e.value['min'], decimals: 2),
                  fmtNum(e.value['mean'], decimals: 2),
                  fmtNum(e.value['median'], decimals: 2),
                  fmtNum(e.value['std'], decimals: 2),
                  fmtNum(e.value['max'], decimals: 2),
                ],
            ],
          );

    final panels = [groupBarPanel, groupSharePanel, summaryTable];
    final effectiveConfig = cfg.copyWith(
      dateColumn: () => dateCol,
      groupByColumn: () => groupCol,
      measureColumns: metricCols,
    );

    return DashboardData(
      datasetId: dataset.id,
      config: effectiveConfig,
      kpis: kpis,
      trend: trend,
      panels: panels,
      correlation: correlation,
      distributions: distributions,
      recommendations: recs,
      metricsError: metricsError,
      context: _contextFrom(kpis, panels, trend, correlation),
      computedAt: DateTime.now(),
    );
  }

  // ───────── Backend metric calls ─────────

  bool _isNumeric(String? c) => c != null && (profile.column(c)?.isNumeric ?? false);

  Future<Map<String, Map<String, ({double sum, double mean})>>?> _group(String? by, List<String?> values, {int topN = 10}) async {
    final numeric = values.whereType<String>().where(_isNumeric).toSet().toList();
    if (by == null || numeric.isEmpty) return null;
    try {
      final r = await api.calculateMetrics(
        dataset.id,
        metricTypes: ['group_aggregation'],
        groupBy: by,
        valueColumns: numeric,
        topN: topN,
        persist: false,
      );
      final g = (r['group_aggregation'] as Map?) ?? {};
      final out = <String, Map<String, ({double sum, double mean})>>{};
      for (final c in numeric) {
        final m = g[c];
        if (m is! Map) continue;
        final labels = (m['labels'] as List? ?? []).map((e) => e.toString()).toList();
        final sums = (m['sum'] as List? ?? []);
        final means = (m['mean'] as List? ?? []);
        out[c] = {
          for (var i = 0; i < labels.length; i++)
            if (i < sums.length && i < means.length && sums[i] is num && means[i] is num)
              labels[i]: (
                sum: (sums[i] as num).toDouble(),
                mean: (means[i] as num).toDouble(),
              ),
        };
      }
      return out;
    } on ApiException catch (e) {
      metricsError ??= e.message;
      return null;
    }
  }

  Future<Map<String, double>?> _counts(String? by, {int topN = 5000}) async {
    if (by == null) return null;
    final p = profile.column(by);
    if (p != null && p.topCategories.isNotEmpty && p.uniqueCount <= p.topCategories.length) {
      return p.topCategories.map((k, v) => MapEntry(k, v.toDouble()));
    }
    try {
      final result = await api.calculateMetrics(
        dataset.id,
        metricTypes: ['group_counts'],
        groupBy: by,
        valueColumns: const [],
        topN: topN,
        persist: false,
      );
      final group = result['group_counts'];
      if (group is! Map) return null;
      final labels = group['labels'] as List;
      final counts = group['counts'] as List;
      return {
        for (var i = 0; i < labels.length; i++) labels[i].toString(): (counts[i] as num).toDouble(),
      };
    } on ApiException catch (e) {
      metricsError ??= e.message;
      return null;
    }
  }

  List<BarItem> _shares(Map<String, double> values, int? uniqueCount) {
    final total = values.values.fold<double>(0, (a, b) => a + b);
    if (total <= 0) return [];
    final sorted = values.entries.toList()..sort((a, b) => b.value.compareTo(a.value));
    final head = sorted.take(4).toList();
    final rest = sorted.skip(4).fold<double>(0, (a, e) => a + e.value);
    final restCount = math.max(sorted.length - 4, (uniqueCount ?? sorted.length) - 4);
    return [
      for (final e in head) BarItem(e.key, e.value / total * 100, fmtPct(e.value / total * 100, decimals: 0)),
      if (rest > 0) BarItem('Other ($restCount)', rest / total * 100, fmtPct(rest / total * 100, decimals: 0)),
    ];
  }

  // ───────── Time buckets ─────────

  static DateTime? parseDate(String s) {
    final t = s.trim();
    final d = DateTime.tryParse(t);
    if (d != null) return d;
    final ym = RegExp(r'^(\d{4})[-/](\d{1,2})$').firstMatch(t);
    if (ym != null) return DateTime(int.parse(ym.group(1)!), int.parse(ym.group(2)!));
    final dmy = RegExp(r'^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})').firstMatch(t);
    if (dmy != null) {
      final a = int.parse(dmy.group(1)!), b = int.parse(dmy.group(2)!), y = int.parse(dmy.group(3)!);
      final (day, month) = b > 12 ? (b, a) : (a, b);
      if (month >= 1 && month <= 12) return DateTime(y, month, day.clamp(1, 31));
    }
    return null;
  }

  /// Buckets label->value pairs by calendar month. Returns null if most labels aren't dates.
  static List<({DateTime month, double value})>? byMonth(Map<String, double> values) {
    final buckets = <DateTime, double>{};
    var parsed = 0;
    values.forEach((label, v) {
      final d = parseDate(label);
      if (d == null) return;
      parsed++;
      final k = DateTime(d.year, d.month);
      buckets[k] = (buckets[k] ?? 0) + v;
    });
    if (values.isEmpty || parsed < values.length * 0.8) return null;
    final keys = buckets.keys.toList()..sort();
    return [for (final k in keys) (month: k, value: buckets[k]!)];
  }

  static ({double pct, String label})? periodChange(List<({DateTime month, double value})> s) {
    if (s.length >= 6) {
      final last = s.sublist(s.length - 3).fold<double>(0, (a, e) => a + e.value);
      final prev = s.sublist(s.length - 6, s.length - 3).fold<double>(0, (a, e) => a + e.value);
      if (prev == 0) return null;
      return (pct: (last - prev) / prev * 100, label: 'last 3 months vs previous 3');
    }
    if (s.length >= 2) {
      final last = s.last.value, prev = s[s.length - 2].value;
      if (prev == 0) return null;
      return (pct: (last - prev) / prev * 100, label: '${monthShort(s.last.month.month)} vs ${monthShort(s[s.length - 2].month.month)}');
    }
    return null;
  }

  String _contextFrom(List<Kpi> kpis, List<Panel> panels, Panel trend, CorrelationMatrixData corr) {
    final b = StringBuffer('Exploratory analytics for dataset "${dataset.name}" (${dataset.originalFileName}, ${fmtInt(profile.rowCount)} rows, ${fmtInt(profile.columnCount)} columns).\n');
    for (final k in kpis) {
      b.writeln('- ${k.label}: ${k.available ? '${k.value}${k.suffix}' : 'unavailable'}${k.delta != null ? ' (${k.delta} ${k.caption})' : ''}');
    }
    for (final p in [trend, ...panels]) {
      if (p.unavailable != null) continue;
      if (p.kind == PanelKind.table) {
        b.writeln('${p.title}: ${p.rows.map((r) => r.join(' | ')).join('; ')} (columns: ${p.columns.join(', ')})');
      } else {
        b.writeln('${p.title} (${p.subtitle}): ${p.items.map((i) => '${i.label}=${i.display}').join(', ')}');
      }
    }
    if (!corr.isEmpty) {
      final pairs = <String>[];
      for (var i = 0; i < corr.columns.length; i++) {
        for (var j = i + 1; j < corr.columns.length; j++) {
          final a = corr.columns[i], c = corr.columns[j];
          final v = corr.values[a]?[c];
          if (v != null) pairs.add('$a vs $c = ${v.toStringAsFixed(3)}');
        }
      }
      if (pairs.isNotEmpty) b.writeln('Correlations: ${pairs.take(8).join(', ')}');
    }
    return b.toString();
  }
}
