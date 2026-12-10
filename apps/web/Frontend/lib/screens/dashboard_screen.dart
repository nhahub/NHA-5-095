import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/dashboard_engine.dart';
import '../core/dataset_inspector.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/charts.dart';
import '../widgets/common.dart';
import '../widgets/markdown_renderer.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';
import 'forecast_dialog.dart';

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({super.key});

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  Dataset? _dataset;
  DashboardData? _data;
  bool _loading = true;
  String? _error;
  bool _insightsLoading = false;
  String? _insightsError;
  String? _loadedDatasetId;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final activeId = context.read<AppState>().currentDatasetId;
    if (activeId != null && activeId != _loadedDatasetId && !_loading) {
      _load();
    }
  }

  Future<void> _load({bool force = false}) async {
    final s = context.read<AppState>();
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      if (s.datasets.isEmpty) await s.refreshDatasets();
      var d = s.currentDataset;
      if (d == null) {
        final candidates = s.datasets.where((x) => x.status == 'Ready' || x.status == 'Analyzed').toList();
        if (candidates.isNotEmpty) d = await s.openDataset(candidates.first.id);
      } else if (d.profile == null) {
        d = await s.openDataset(d.id);
      }
      _dataset = d;
      _loadedDatasetId = d?.id;
      if (d == null) return;

      final cached = s.dashboards[d.id];
      final customCfg = s.analysisConfigFor(d.id);
      if (!force && cached != null) {
        _data = cached;
      } else {
        _data = await DashboardEngine(s.api, d, config: customCfg).build();
        s.dashboards[d.id] = _data!;
      }
    } on ApiException catch (e) {
      if (mounted) _error = e.message;
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _generateInsights() async {
    final s = context.read<AppState>();
    final d = _dataset;
    final data = _data;
    if (d == null || data == null) return;
    setState(() {
      _insightsLoading = true;
      _insightsError = null;
    });
    try {
      final answer = await s.api.analyze(
        d.id,
        'Summarize key statistical patterns, notable correlations or category concentration, and any data quality caveats in concise Markdown.',
      );
      s.dashboardInsights[d.id] = answer;
    } on ApiException catch (e) {
      if (mounted) _insightsError = e.message;
    } finally {
      if (mounted) setState(() => _insightsLoading = false);
    }
  }

  Future<void> _configureColumns() async {
    final s = context.read<AppState>();
    final d = _dataset;
    final data = _data;
    if (d == null || d.profile == null || data == null) return;
    final inspector = DatasetInspector(d.profile!, recommendations: data.recommendations);
    final z = context.z;

    var dateCol = data.config.dateColumn;
    var groupCol = data.config.groupByColumn;
    final selectedMeasures = Set<String>.from(data.config.measureColumns);

    final dateChoices = <String?>[null, ...inspector.dateColumns.map((c) => c.name)];
    final groupChoices = <String?>[null, ...inspector.categoricalDimensions.map((c) => c.name)];
    final numericChoices = inspector.allNumericColumns.map((c) => c.name).toList();

    final saved = await showDialog<AnalysisConfig>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Configure analytical dimensions', style: heading(20, color: z.text)),
          content: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 480),
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
                Text(
                  'Override inferred column roles for trends, breakdowns, and numeric summaries.',
                  style: TextStyle(color: z.textMuted, fontSize: 13),
                ),
                const SizedBox(height: 16),
                if (dateChoices.length > 1) ...[
                  ZSelect<String?>(
                    label: 'Time / Date column (for trend & forecasting)',
                    width: 440,
                    value: dateChoices.contains(dateCol) ? dateCol : null,
                    items: dateChoices,
                    itemLabel: (v) => v ?? 'None (disable time trend)',
                    onChanged: (v) => setLocal(() => dateCol = v),
                  ),
                  const SizedBox(height: 12),
                ],
                if (groupChoices.length > 1) ...[
                  ZSelect<String?>(
                    label: 'Grouping dimension (for category breakdown)',
                    width: 440,
                    value: groupChoices.contains(groupCol) ? groupCol : null,
                    items: groupChoices,
                    itemLabel: (v) => v ?? 'None',
                    onChanged: (v) => setLocal(() => groupCol = v),
                  ),
                  const SizedBox(height: 12),
                ],
                Text('Numeric measures (up to 5)', style: TextStyle(color: z.textMuted, fontSize: 12, fontWeight: FontWeight.w600)),
                const SizedBox(height: 8),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final col in numericChoices)
                    FilterChip(
                      label: Text(col),
                      selected: selectedMeasures.contains(col),
                      onSelected: (on) {
                        setLocal(() {
                          if (on && selectedMeasures.length < 5) {
                            selectedMeasures.add(col);
                          } else if (!on) {
                            selectedMeasures.remove(col);
                          }
                        });
                      },
                    ),
                ]),
              ]),
            ),
          ),
          actions: [
            ZButton(
              label: 'Reset defaults',
              style: ZButtonStyle.ghost,
              onPressed: () {
                Navigator.pop(ctx, inspector.suggestDefaultConfig());
              },
            ),
            ZButton(label: 'Cancel', style: ZButtonStyle.secondary, onPressed: () => Navigator.pop(ctx)),
            ZButton(
              label: 'Apply configuration',
              onPressed: () => Navigator.pop(
                ctx,
                AnalysisConfig(
                  dateColumn: dateCol,
                  groupByColumn: groupCol,
                  measureColumns: selectedMeasures.toList(),
                  targetColumn: data.config.targetColumn,
                ),
              ),
            ),
          ],
        ),
      ),
    );
    if (saved != null && mounted) {
      s.saveAnalysisConfig(d.id, saved);
      await _load(force: true);
    }
  }

  Future<void> _exportReport({bool downloadPdf = false}) async {
    final s = context.read<AppState>();
    final d = _dataset;
    final data = _data;
    if (d == null || data == null) return;
    final z = context.z;
    final ctrl = TextEditingController(text: '${d.name} — Exploratory Report');
    final format = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Export analytical report', style: heading(20, color: z.text)),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            ZTextField(label: 'Report title', controller: ctrl),
            const SizedBox(height: 12),
            Text(
              'Generates a persisted HTML report backed by your dataset profile, KPIs, and AI summary.',
              style: TextStyle(color: z.textMuted, fontSize: 12.5),
            ),
          ]),
        ),
        actions: [
          ZButton(label: 'Cancel', style: ZButtonStyle.secondary, onPressed: () => Navigator.pop(ctx)),
          ZButton(label: 'Generate & export', onPressed: () => Navigator.pop(ctx, 'Html')),
        ],
      ),
    );
    final title = ctrl.text.trim();
    ctrl.dispose();
    if (format == null) return;
    try {
      final r = await s.api.createReport(
        d.id,
        title: title.isEmpty ? d.name : title,
        description: data.sharedResults.join(' · '),
        format: format,
      );
      if (!mounted) return;
      final dl = downloadPdf ? await s.api.downloadReportPdf(r.id, '$title.pdf') : await s.api.downloadReport(r.id, '$title.html');
      if (!mounted) return;
      await saveBytes(context, Uint8List.fromList(dl.bytes), dl.fileName);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final d = _dataset;
    return AppShell(
      breadcrumb: 'Analysis',
      title: 'Exploratory Analysis',
      actions: [
        const DatasetPicker(),
        ZButton(
          label: 'Configure columns',
          icon: Icons.tune_rounded,
          style: ZButtonStyle.outline,
          onPressed: d?.profile == null ? null : _configureColumns,
        ),
        ZButton(
          label: 'Forecast',
          icon: Icons.trending_up_rounded,
          style: ZButtonStyle.secondary,
          onPressed: d == null ? null : () => showDialog<void>(context: context, builder: (_) => ForecastDialog(api: s.api, datasetId: d.id)),
        ),
        ZButton(
          label: 'Export report',
          icon: Icons.download_rounded,
          onPressed: _data == null ? null : _exportReport,
        ),
      ],
      mobile: MobileChrome(
        title: 'Exploratory Analysis',
        subtitle: d?.name,
        tabBar: true,
        actions: [
          IconButton(
            tooltip: 'Configure columns',
            icon: Icon(Icons.tune_rounded, color: context.z.text),
            onPressed: d?.profile == null ? null : _configureColumns,
          ),
        ],
        body: _body(context, s),
      ),
      child: PageBody(children: [_body(context, s)]),
    );
  }

  Widget _body(BuildContext context, AppState s) {
    if (_loading) return const LoadingBox(label: 'Computing metrics, distributions, and correlations...');
    if (_error != null && _data == null) return ErrorBanner(_error!, onRetry: () => _load(force: true));
    final d = _dataset;
    final data = _data;
    if (d == null || data == null) return const NoDatasetState();

    final z = context.z;
    final insightText = s.dashboardInsights[d.id];
    final numericDists = data.distributions?.numeric ?? const <NumericDistribution>[];
    final catDists = data.distributions?.categorical ?? const <CategoricalDistribution>[];

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(spacing: 10, runSpacing: 8, children: [
        ZButton(label: 'Dataset chat', style: ZButtonStyle.outline, onPressed: () => s.go(AppRoute.copilot)),
        ZButton(label: 'Dataset reports', style: ZButtonStyle.outline, onPressed: () => s.go(AppRoute.reports)),
      ]),
      const SizedBox(height: 16),
      if (data.metricsError != null) ...[
        ErrorBanner('Some metrics could not be computed: ${data.metricsError}', tone: Tone.warn, onRetry: () => _load(force: true)),
        const SizedBox(height: 16),
      ],

      // Dynamic dataset header bar
      ZCard(
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
        child: Wrap(spacing: 12, runSpacing: 10, alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(d.name, style: heading(17, color: z.text)),
            Text(
              'Active roles · Date: ${data.config.dateColumn ?? 'None'} · Group: ${data.config.groupByColumn ?? 'None'} · Measures: ${data.config.measureColumns.isEmpty ? 'Auto' : data.config.measureColumns.join(', ')}',
              style: TextStyle(color: z.textMuted, fontSize: 12.5),
            ),
          ]),
          Wrap(spacing: 8, children: [
            ZButton(label: 'Refresh', icon: Icons.refresh_rounded, height: 34, style: ZButtonStyle.secondary, onPressed: () => _load(force: true)),
            ZButton(label: 'Train AutoML', icon: Icons.science_outlined, height: 34, style: ZButtonStyle.outline, onPressed: () => s.go(AppRoute.experiments)),
          ]),
        ]),
      ),
      const SizedBox(height: 18),

      // KPI Strip
      KpiGrid(children: [
        for (final k in data.kpis)
          KpiTile(label: k.label.toUpperCase(), value: k.value, caption: k.caption),
      ]),
      const SizedBox(height: 18),

      // Trend Panel
      _panelCard(context, data.trend, s, d),
      const SizedBox(height: 18),

      // Breakdown & Summary Panels
      if (data.panels.isNotEmpty) ...[
        LayoutBuilder(builder: (context, c) {
          if (c.maxWidth < 900 || data.panels.length == 1) {
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (var i = 0; i < data.panels.length; i++) ...[
                if (i > 0) const SizedBox(height: 16),
                _panelCard(context, data.panels[i], s, d),
              ],
            ]);
          }
          final rows = <Widget>[];
          for (var i = 0; i < data.panels.length; i += 2) {
            rows.add(Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: _panelCard(context, data.panels[i], s, d)),
              const SizedBox(width: 16),
              Expanded(child: i + 1 < data.panels.length ? _panelCard(context, data.panels[i + 1], s, d) : const SizedBox.shrink()),
            ]));
            if (i + 2 < data.panels.length) rows.add(const SizedBox(height: 16));
          }
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: rows);
        }),
        const SizedBox(height: 18),
      ],

      // Numeric Distributions (Histograms)
      if (numericDists.isNotEmpty) ...[
        ZCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SectionHeader(
              'Numeric distributions',
              subtitle: 'Quantiles, skewness, and frequency histograms across numeric features',
              size: 16,
            ),
            const SizedBox(height: 14),
            LayoutBuilder(builder: (context, c) {
              final cols = c.maxWidth >= 960 ? 3 : (c.maxWidth >= 600 ? 2 : 1);
              return GridView.builder(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                  crossAxisCount: cols,
                  crossAxisSpacing: 14,
                  mainAxisSpacing: 14,
                  mainAxisExtent: 215,
                ),
                itemCount: numericDists.length,
                itemBuilder: (context, i) {
                  final dist = numericDists[i];
                  return Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      Row(children: [
                        Expanded(child: Text(dist.column, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w700))),
                        if (dist.skewness != null) Text('skew ${dist.skewness!.toStringAsFixed(2)}', style: TextStyle(color: z.textMuted, fontSize: 11.5)),
                      ]),
                      const SizedBox(height: 4),
                      Text(
                        'Median ${fmtNum(dist.median, decimals: 1)} · IQR [${fmtNum(dist.q25, decimals: 1)}, ${fmtNum(dist.q75, decimals: 1)}]',
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(color: z.textMuted, fontSize: 11.5),
                      ),
                      const SizedBox(height: 8),
                      Expanded(
                        child: dist.bins.isEmpty
                            ? Center(child: Text('Constant or empty values', style: TextStyle(color: z.textFaint, fontSize: 12)))
                            : HistogramChart(bins: dist.bins, color: z.chartPalette[i % z.chartPalette.length]),
                      ),
                    ]),
                  );
                },
              );
            }),
          ]),
        ),
        const SizedBox(height: 18),
      ],

      // Categorical Frequencies
      if (catDists.isNotEmpty) ...[
        ZCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SectionHeader('Categorical value frequencies', subtitle: 'Dominant categories per discrete column', size: 16),
            const SizedBox(height: 14),
            Wrap(spacing: 14, runSpacing: 14, children: [
              for (final cat in catDists.take(4))
                ConstrainedBox(
                  constraints: const BoxConstraints(minWidth: 260, maxWidth: 420),
                  child: Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      Row(children: [
                        Expanded(child: Text(cat.column, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w700))),
                        Tag('${cat.uniqueCount} unique'),
                      ]),
                      const SizedBox(height: 10),
                      HBarList(
                        items: [
                          for (final tv in cat.topValues.take(5))
                            BarItem(tv.label, tv.count.toDouble(), '${fmtInt(tv.count)} (${tv.percentage.toStringAsFixed(0)}%)'),
                        ],
                      ),
                    ]),
                  ),
                ),
            ]),
          ]),
        ),
        const SizedBox(height: 18),
      ],

      // Correlation Heatmap
      if (!data.correlation.isEmpty) ...[
        ZCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SectionHeader(
              'Correlation matrix',
              subtitle: 'Pearson linear relationships across numeric variables (-1.0 to +1.0)',
              size: 16,
            ),
            const SizedBox(height: 14),
            CorrelationHeatmap(matrix: data.correlation),
          ]),
        ),
        const SizedBox(height: 18),
      ],

      // Recommended Targets & AutoML Next Steps
      if (data.recommendations != null && data.recommendations!.candidateTargets.isNotEmpty) ...[
        ZCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SectionHeader('Candidate prediction targets', subtitle: 'Detected from schema structure and cardinality', size: 16),
            const SizedBox(height: 12),
            Wrap(spacing: 10, runSpacing: 10, children: [
              for (final t in data.recommendations!.candidateTargets)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                      Text(t.column, style: TextStyle(color: z.text, fontWeight: FontWeight.w700, fontSize: 13.5)),
                      Pill(t.taskType, tone: Tone.info),
                    ]),
                    const SizedBox(height: 4),
                    Text('Metric: ${t.recommendedMetric} · ${t.reason}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                  ]),
                ),
            ]),
          ]),
        ),
        const SizedBox(height: 18),
      ],

      // Grounded AI Summary rendered via MarkdownRenderer
      ZCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SectionHeader(
            'AI grounded summary',
            subtitle: 'Generated from persisted profile, quality, and computed metrics',
            size: 16,
            trailing: Wrap(spacing: 8, children: [
              ZButton(
                label: insightText == null ? 'Generate insights' : 'Regenerate',
                icon: Icons.auto_awesome_outlined,
                height: 34,
                style: ZButtonStyle.outline,
                loading: _insightsLoading,
                onPressed: _insightsLoading ? null : _generateInsights,
              ),
              ZButton(
                label: 'Open Copilot',
                height: 34,
                style: ZButtonStyle.secondary,
                onPressed: () => s.askCopilot('Using "${d.name}", analyze the primary drivers, outliers, and next modeling steps.'),
              ),
            ]),
          ),
          if (_insightsError != null) ...[
            const SizedBox(height: 12),
            ErrorBanner(_insightsError!, onRetry: _generateInsights),
          ],
          if (insightText != null && insightText.isNotEmpty) ...[
            const SizedBox(height: 14),
            MarkdownRenderer(insightText),
          ] else if (!_insightsLoading && _insightsError == null) ...[
            const SizedBox(height: 10),
            Text('Click "Generate insights" to synthesize an analytical brief for ${d.name}.', style: TextStyle(color: z.textMuted, fontSize: 13)),
          ],
        ]),
      ),
    ]);
  }

  Widget _panelCard(BuildContext context, Panel p, AppState s, Dataset d) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SectionHeader(p.title, subtitle: p.subtitle.isEmpty ? null : p.subtitle, size: 16),
        const SizedBox(height: 14),
        if (p.unavailable != null)
          Text(p.unavailable!, style: TextStyle(color: z.textMuted, fontSize: 13.5))
        else
          switch (p.kind) {
            PanelKind.series => SeriesChart(items: p.items, height: 220),
            PanelKind.hbars => HBarList(items: p.items),
            PanelKind.vbars => VBarChart(items: p.items),
            PanelKind.donut => DonutChart(
                items: p.items,
                centerTop: fmtInt(p.items.fold<double>(0, (a, b) => a + b.value).round()),
                centerBottom: 'total',
              ),
            PanelKind.table => ZTable(
                minWidth: 500,
                columns: p.columns,
                numericColumns: {for (var i = 1; i < p.columns.length; i++) i},
                rows: [
                  for (final row in p.rows)
                    [
                      for (var c = 0; c < row.length; c++)
                        Text(row[c], style: cellText(context, strong: c == 0)),
                    ],
                ],
              ),
          },
        if (p.note != null) ...[
          const SizedBox(height: 10),
          Text(p.note!, style: TextStyle(color: z.textMuted, fontSize: 12)),
        ],
      ]),
    );
  }
}
