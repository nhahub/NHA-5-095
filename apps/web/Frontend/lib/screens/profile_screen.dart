import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/charts.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key});

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  bool _loading = true;
  String? _error;
  DatasetProfile? _profile;
  QualityReport? _quality;
  DatasetSchema? _schema;
  DatasetPreview? _preview;
  int _previewPage = 1;
  bool _previewBusy = false;
  List<CleaningPlan> _plans = [];
  List<DatasetVersion> _versions = [];
  List<ProcessingJob> _jobs = [];
  AnomalyReport? _anomalies;
  Map<String, dynamic>? _metrics;
  String? _busy;
  bool _showAllColumns = false;
  String? _loadedDatasetId;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final activeId = context.read<AppState>().currentDatasetId;
    if (activeId != _loadedDatasetId && !_loading) {
      _previewPage = 1;
      _load();
    }
  }

  Future<void> _load() async {
    final s = context.read<AppState>();
    _loadedDatasetId = s.currentDatasetId;
    if (s.currentDatasetId == null) {
      setState(() => _loading = false);
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final d = await s.reloadCurrentDataset();
      if (d == null) return;
      final api = s.api;
      final id = d.id;
      final results = await Future.wait<Object?>([
        _try(() => api.getProfile(id)),
        _try(() => api.getQuality(id)),
        _try(() => api.schema(id)),
        _try(() => api.preview(id, page: _previewPage, pageSize: 15)),
        _try(() => api.listCleaningPlans(id)),
        _try(() => api.versions(id)),
        _try(() => api.listJobs(id)),
        _try(() => api.getAnomalies(id)),
        _try(() => api.getMetrics(id)),
      ]);
      if (!mounted) return;
      setState(() {
        _profile = (results[0] as DatasetProfile?) ?? d.profile;
        _quality = (results[1] as QualityReport?) ?? d.quality;
        _schema = results[2] as DatasetSchema?;
        _preview = results[3] as DatasetPreview?;
        _plans = (results[4] as List<CleaningPlan>?) ?? [];
        _versions = (results[5] as List<DatasetVersion>?) ?? [];
        _jobs = (results[6] as List<ProcessingJob>?) ?? [];
        _anomalies = results[7] as AnomalyReport?;
        _metrics = results[8] as Map<String, dynamic>?;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<T?> _try<T>(Future<T> Function() f) async {
    try {
      return await f();
    } on ApiException catch (e) {
      if (!e.isNotFound) rethrow;
      return null;
    }
  }

  Future<void> _loadPreviewPage(int page) async {
    final s = context.read<AppState>();
    final id = s.currentDatasetId;
    if (id == null || page < 1) return;
    setState(() => _previewBusy = true);
    try {
      final p = await s.api.preview(id, page: page, pageSize: 15);
      if (mounted) {
        setState(() {
          _preview = p;
          _previewPage = page;
        });
      }
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _previewBusy = false);
    }
  }

  Future<void> _run(String key, Future<void> Function() action, {String? success, bool reload = true}) async {
    setState(() => _busy = key);
    try {
      await action();
      if (success != null && mounted) toast(context, success);
      if (reload) await _load();
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  List<CleaningOperation> _opsFor(QualityIssue i, {String strategy = 'drop'}) {
    if (i.isDuplicates) return [CleaningOperation(type: 'remove_duplicates')];
    if (i.isMissing) return [CleaningOperation(type: 'handle_missing_values', column: i.column, strategy: strategy)];
    return [];
  }

  Future<void> _propose(String name, List<CleaningOperation> ops) async {
    final s = context.read<AppState>();
    final id = s.currentDatasetId!;
    CleaningPlan? plan;
    await _run('plan:$name', () async {
      plan = await s.api.createCleaningPlan(
        id,
        name: name,
        description: 'Created from data quality & profiling workspace',
        operations: ops,
      );
    }, reload: false);
    if (plan == null || !mounted) return;
    final p = await s.api.getCleaningPlan(id, plan!.id).catchError((_) => plan!);
    if (!mounted) return;
    setState(() => _plans = [p, ..._plans.where((x) => x.id != p.id)]);
    await _reviewPlan(p);
  }

  Future<void> _openCustomCleaningDialog() async {
    final z = context.z;
    final p = _profile;
    if (p == null) return;
    final colNames = p.columns.map((c) => c.name).toList();
    var opType = 'handle_missing_values';
    var selectedCol = colNames.isNotEmpty ? colNames.first : '';
    var strategy = 'fill_median';
    var targetType = 'numeric';
    final fillValCtrl = TextEditingController();
    final nameCtrl = TextEditingController(text: 'Custom transformation');

    final ops = await showDialog<({String name, List<CleaningOperation> operations})>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Build cleaning transformation', style: heading(20, color: z.text)),
          content: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
                ZTextField(label: 'Plan name', controller: nameCtrl),
                const SizedBox(height: 12),
                ZSelect<String>(
                  label: 'Operation',
                  width: 420,
                  value: opType,
                  items: const ['handle_missing_values', 'remove_duplicates', 'normalize_whitespace', 'convert_types'],
                  itemLabel: (v) => switch (v) {
                    'handle_missing_values' => 'Handle missing values',
                    'remove_duplicates' => 'Remove duplicate rows',
                    'normalize_whitespace' => 'Normalize whitespace',
                    'convert_types' => 'Convert column data type',
                    _ => v,
                  },
                  onChanged: (v) => setLocal(() => opType = v),
                ),
                if (opType != 'remove_duplicates' && colNames.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  ZSelect<String>(
                    label: 'Column',
                    width: 420,
                    value: selectedCol,
                    items: colNames,
                    onChanged: (v) => setLocal(() => selectedCol = v),
                  ),
                ],
                if (opType == 'handle_missing_values') ...[
                  const SizedBox(height: 12),
                  ZSelect<String>(
                    label: 'Strategy',
                    width: 420,
                    value: strategy,
                    items: const ['drop', 'fill_median', 'fill_mean', 'fill_mode', 'fill_value'],
                    itemLabel: (v) => switch (v) {
                      'drop' => 'Drop rows with missing values',
                      'fill_median' => 'Impute with median',
                      'fill_mean' => 'Impute with mean',
                      'fill_mode' => 'Impute with most frequent value (mode)',
                      'fill_value' => 'Impute with custom constant value',
                      _ => v,
                    },
                    onChanged: (v) => setLocal(() => strategy = v),
                  ),
                  if (strategy == 'fill_value') ...[
                    const SizedBox(height: 12),
                    ZTextField(label: 'Replacement value', hint: 'e.g. 0 or Unknown', controller: fillValCtrl),
                  ],
                ],
                if (opType == 'convert_types') ...[
                  const SizedBox(height: 12),
                  ZSelect<String>(
                    label: 'Target type',
                    width: 420,
                    value: targetType,
                    items: const ['numeric', 'string', 'datetime', 'boolean'],
                    onChanged: (v) => setLocal(() => targetType = v),
                  ),
                ],
              ]),
            ),
          ),
          actions: [
            ZButton(label: 'Cancel', style: ZButtonStyle.secondary, onPressed: () => Navigator.pop(ctx)),
            ZButton(
              label: 'Preview impact',
              onPressed: () {
                final op = CleaningOperation(
                  type: opType,
                  column: opType == 'remove_duplicates' ? null : selectedCol,
                  strategy: opType == 'handle_missing_values' ? strategy : null,
                  value: opType == 'handle_missing_values' && strategy == 'fill_value' ? fillValCtrl.text : null,
                  targetType: opType == 'convert_types' ? targetType : null,
                );
                Navigator.pop(ctx, (name: nameCtrl.text.trim().isEmpty ? op.describe() : nameCtrl.text.trim(), operations: [op]));
              },
            ),
          ],
        ),
      ),
    );
    fillValCtrl.dispose();
    nameCtrl.dispose();
    if (ops != null && mounted) {
      await _propose(ops.name, ops.operations);
    }
  }

  Future<void> _reviewPlan(CleaningPlan p) async {
    final z = context.z;
    final s = context.read<AppState>();
    final id = s.currentDatasetId!;
    final preview = p.preview;
    final beforeRows = preview?['rows_before'] ?? preview?['initial_rows'];
    final afterRows = preview?['rows_after'] ?? preview?['final_rows'];
    final removedRows = preview?['rows_removed'];

    final action = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(p.name, style: heading(20, color: z.text)),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 480),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Pill(p.status, tone: _planTone(p.status)),
            const SizedBox(height: 14),
            for (final o in p.operations)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text('• ${o.describe()}', style: TextStyle(color: z.textSecondary, fontSize: 13.5)),
              ),
            const SizedBox(height: 10),
            if (preview != null)
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md)),
                child: Text(
                  'Impact preview: ${fmtInt(beforeRows as num?)} rows → ${fmtInt(afterRows as num?)} rows (${fmtInt(removedRows as num?)} removed).',
                  style: TextStyle(color: z.text, fontWeight: FontWeight.w600, fontSize: 13),
                ),
              ),
          ]),
        ),
        actions: [
          ZButton(label: 'Close', style: ZButtonStyle.secondary, height: 40, onPressed: () => Navigator.pop(ctx)),
          if (p.status == 'Proposed') ...[
            ZButton(label: 'Reject', style: ZButtonStyle.danger, height: 40, onPressed: () => Navigator.pop(ctx, 'reject')),
            ZButton(label: 'Approve & Apply', height: 40, onPressed: () => Navigator.pop(ctx, 'apply')),
          ] else if (p.status == 'Approved')
            ZButton(label: 'Apply now', height: 40, onPressed: () => Navigator.pop(ctx, 'execute')),
        ],
      ),
    );
    if (action == null) return;
    if (action == 'reject') {
      await _run('plan:${p.id}', () => s.api.rejectCleaningPlan(id, p.id), success: 'Plan rejected.');
    } else if (action == 'apply') {
      await _run('plan:${p.id}', () async {
        await s.api.approveCleaningPlan(id, p.id);
        await s.api.executeCleaningPlan(id, p.id);
      }, success: 'Cleaning applied and new dataset version saved.');
    } else if (action == 'execute') {
      await _run('plan:${p.id}', () => s.api.executeCleaningPlan(id, p.id), success: 'Cleaning applied.');
    }
  }

  static Tone _planTone(String s) => switch (s) {
        'Completed' => Tone.success,
        'Failed' || 'Rejected' => Tone.error,
        'Approved' || 'Executing' => Tone.info,
        _ => Tone.warn,
      };

  static Tone _jobTone(String s) => switch (s) {
        'Completed' => Tone.success,
        'Failed' || 'Cancelled' => Tone.error,
        'Processing' => Tone.info,
        _ => Tone.warn,
      };

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final d = s.currentDataset;
    return AppShell(
      breadcrumb: 'Analysis',
      title: 'Profiling & Cleaning',
      actions: [
        const DatasetPicker(),
        ZButton(
          label: 'Refresh',
          icon: Icons.refresh_rounded,
          style: ZButtonStyle.secondary,
          onPressed: s.currentDatasetId == null ? null : _load,
        ),
        ZButton(
          label: 'Explore & visualize',
          icon: Icons.analytics_outlined,
          onPressed: _profile == null ? null : () => s.go(AppRoute.dashboard),
        ),
      ],
      mobile: MobileChrome(
        title: 'Profiling & Cleaning',
        subtitle: d?.originalFileName,
        leading: MobileLeading.back,
        onLeading: () => s.go(AppRoute.upload),
        body: _mobileBody(context, s, d),
        bottomBar: MobileButton(
          label: 'Explore & visualize',
          onPressed: _profile == null ? null : () => s.go(AppRoute.dashboard),
        ),
      ),
      child: _content(context, s, d),
    );
  }

  Widget _mobileBody(BuildContext context, AppState s, Dataset? d) {
    if (s.currentDatasetId == null) return const NoDatasetState();
    if (_loading && _profile == null) return const LoadingBox(label: 'Loading dataset profile...', height: 280);
    if (_error != null && d == null) return ErrorBanner(_error!, onRetry: _load);
    final p = _profile;
    final q = _quality;

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (_loading) const LinearProgressIndicator(minHeight: 2),
      if (d != null && (d.status == 'Failed' || p == null))
        ErrorBanner(
          d.status == 'Failed'
              ? 'Profiling failed: ${d.errorMessage ?? 'unable to parse file.'}'
              : 'Dataset profile is not available yet.',
          tone: d.status == 'Failed' ? Tone.error : Tone.warn,
          onRetry: _load,
        ),
      if (p != null) ...[
        _qualityRingCard(context, p, q),
        const SizedBox(height: 12),
        _issuesCard(context, q),
        const SizedBox(height: 12),
        _columnsCard(context, p, limitForMobile: !_showAllColumns),
      ],
      const SizedBox(height: 12),
      _plansCard(context),
      const SizedBox(height: 12),
      _versionsCard(context),
      const SizedBox(height: 12),
      _jobsCard(context),
      if (_error != null) ...[
        const SizedBox(height: 12),
        ErrorBanner(_error!, onRetry: _load),
      ],
    ]);
  }

  Widget _qualityRingCard(BuildContext context, DatasetProfile p, QualityReport? q) {
    final z = context.z;
    final score = q?.score;
    final scoreColor = score == null ? z.textMuted : (score >= 80 ? z.successFg : (score >= 60 ? z.warnFg : z.errorFg));
    return ZCard(
      child: Row(children: [
        SizedBox(
          width: 78,
          height: 78,
          child: Stack(fit: StackFit.expand, children: [
            CircularProgressIndicator(value: (score ?? 0) / 100, strokeWidth: 8, color: scoreColor, backgroundColor: z.surface2),
            Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text(score?.toString() ?? '—', style: heading(22, color: z.text)),
                Text('/ 100', style: TextStyle(color: z.textMuted, fontSize: 10)),
              ]),
            ),
          ]),
        ),
        const SizedBox(width: 16),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Data quality score', style: TextStyle(color: z.text, fontSize: 15, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(
              '${fmtInt(p.rowCount)} rows · ${fmtInt(p.columnCount)} columns\n${fmtPct(p.missingCellPct)} missing · ${fmtInt(p.duplicateRows)} duplicates',
              style: TextStyle(color: z.textMuted, fontSize: 12.5, height: 1.4),
            ),
          ]),
        ),
      ]),
    );
  }

  Widget _content(BuildContext context, AppState s, Dataset? d) {
    if (s.currentDatasetId == null) return const PageBody(children: [NoDatasetState()]);
    if (_loading && _profile == null) return const PageBody(children: [LoadingBox(label: 'Inspecting dataset schema, quality, and samples...')]);
    if (_error != null && d == null) return PageBody(children: [ErrorBanner(_error!, onRetry: _load)]);

    final p = _profile;
    final q = _quality;
    return PageBody(children: [
      if (_loading) const LinearProgressIndicator(minHeight: 2),
      if (d != null && d.status == 'Failed')
        ErrorBanner('Profiling failed: ${d.errorMessage ?? 'the file could not be processed.'}', onRetry: () => _run('reprocess', () => s.api.reprocess(d.id))),
      if (_error != null) ErrorBanner(_error!, onRetry: _load),
      if (p != null) ...[
        _statsGrid(context, p, q),
        LayoutBuilder(builder: (context, c) {
          final issues = _issuesCard(context, q);
          final side = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _anomaliesCard(context),
            const SizedBox(height: 16),
            _plansCard(context),
            const SizedBox(height: 16),
            _versionsCard(context),
            const SizedBox(height: 16),
            _jobsCard(context),
          ]);
          if (c.maxWidth < 960) {
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [issues, const SizedBox(height: 16), side]);
          }
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 3, child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [issues, const SizedBox(height: 16), _previewCard(context), const SizedBox(height: 16), _columnsCard(context, p)])),
            const SizedBox(width: 18),
            Expanded(flex: 2, child: side),
          ]);
        }),
        if (MediaQuery.sizeOf(context).width < 960) ...[
          _previewCard(context),
          _columnsCard(context, p),
        ],
      ],
      if (_metrics != null && _metrics!.isNotEmpty) _savedMetricsCard(context, _metrics!),
      Wrap(spacing: 10, runSpacing: 10, crossAxisAlignment: WrapCrossAlignment.center, children: [
        ZButton(label: 'Upload another dataset', style: ZButtonStyle.secondary, onPressed: () => s.go(AppRoute.upload)),
        ZButton(
          label: 'Re-run profiling',
          icon: Icons.refresh_rounded,
          style: ZButtonStyle.secondary,
          loading: _busy == 'profile',
          onPressed: _busy != null ? null : () => _run('profile', () => s.api.runProfile(d!.id), success: 'Profile refreshed.'),
        ),
        ZButton(
          label: 'Reprocess file',
          style: ZButtonStyle.secondary,
          loading: _busy == 'reprocess',
          onPressed: _busy != null ? null : () => _run('reprocess', () => s.api.reprocess(d!.id), success: 'Reprocessing completed.'),
        ),
        ZButton(
          label: 'Download CSV/XLSX',
          icon: Icons.download_rounded,
          style: ZButtonStyle.secondary,
          loading: _busy == 'download',
          onPressed: _busy != null
              ? null
              : () => _run('download', () async {
                    final f = await s.api.downloadDataset(d!.id, d.originalFileName);
                    if (!context.mounted) return;
                    await saveBytes(context, f.bytes, f.fileName);
                  }, reload: false),
        ),
        ZButton(
          label: 'Delete dataset',
          style: ZButtonStyle.danger,
          loading: _busy == 'delete',
          onPressed: _busy != null
              ? null
              : () async {
                  final ok = await confirm(
                    context,
                    title: 'Delete dataset?',
                    message: '“${d!.originalFileName}” and all associated cleaning versions will be removed.',
                    confirmLabel: 'Delete',
                    danger: true,
                  );
                  if (!ok) return;
                  await _run('delete', () async {
                    await s.api.deleteDataset(d.id);
                    s.forgetDataset(d.id);
                    s.go(AppRoute.home);
                  }, success: 'Dataset deleted.', reload: false);
                },
        ),
        const SizedBox(width: 12),
        ZButton(
          label: 'Explore & visualize',
          icon: Icons.arrow_forward_rounded,
          onPressed: p == null ? null : () => s.go(AppRoute.dashboard),
        ),
      ]),
    ]);
  }

  Widget _statsGrid(BuildContext context, DatasetProfile p, QualityReport? q) {
    final z = context.z;
    final score = q?.score;
    final scoreColor = score == null ? z.textMuted : (score >= 80 ? z.successFg : (score >= 60 ? z.warnFg : z.errorFg));
    return KpiGrid(children: [
      KpiTile(label: 'ROWS', value: fmtInt(p.rowCount), caption: context.read<AppState>().currentDataset?.fileFormat.toUpperCase() ?? 'Tabular'),
      KpiTile(label: 'COLUMNS', value: fmtInt(p.columnCount), caption: '${p.columns.map((c) => c.type).toSet().length} distinct types'),
      KpiTile(label: 'MISSING CELLS', value: fmtPct(p.missingCellPct), caption: '${p.columnsWithMissing} columns affected'),
      KpiTile(label: 'DUPLICATE ROWS', value: fmtInt(p.duplicateRows), caption: '${fmtPct(p.rowCount == 0 ? 0 : p.duplicateRows / p.rowCount * 100)} of dataset'),
      ZCard(
        padding: const EdgeInsets.all(18),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('QUALITY SCORE', style: TextStyle(color: z.textMuted, fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: 0.4)),
          const SizedBox(height: 8),
          Row(crossAxisAlignment: CrossAxisAlignment.baseline, textBaseline: TextBaseline.alphabetic, children: [
            Text(score?.toString() ?? '—', style: heading(26, color: z.text)),
            Text(' / 100', style: TextStyle(color: z.textMuted, fontSize: 13)),
          ]),
          const SizedBox(height: 8),
          ProgressLine(value: (score ?? 0) / 100, color: scoreColor),
        ]),
      ),
    ]);
  }

  Widget _previewCard(BuildContext context) {
    final z = context.z;
    final p = _preview;
    return ZCard(
      padding: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 12),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Data preview', style: heading(16, color: z.text)),
                Text(
                  p == null
                      ? 'Sample rows unavailable'
                      : 'Page ${p.page} · showing ${p.sampleRows.length} rows of ${fmtInt(p.rows)}',
                  style: TextStyle(color: z.textMuted, fontSize: 12.5),
                ),
              ]),
            ),
            if (p != null) ...[
              IconButton(
                tooltip: 'Previous page',
                onPressed: _previewBusy || p.page <= 1 ? null : () => _loadPreviewPage(p.page - 1),
                icon: const Icon(Icons.chevron_left_rounded),
              ),
              IconButton(
                tooltip: 'Next page',
                onPressed: _previewBusy || !p.hasNext ? null : () => _loadPreviewPage(p.page + 1),
                icon: const Icon(Icons.chevron_right_rounded),
              ),
            ],
          ]),
        ),
        if (_previewBusy) const LinearProgressIndicator(minHeight: 2),
        if (p == null || p.sampleRows.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 20),
            child: Text('Row samples are unavailable for this dataset.', style: TextStyle(color: z.textMuted, fontSize: 13)),
          )
        else
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowColor: WidgetStatePropertyAll(z.surface2),
              columns: [
                for (final col in p.columnNames.take(12))
                  DataColumn(
                    label: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
                      Text(col, style: TextStyle(color: z.text, fontSize: 12.5, fontWeight: FontWeight.w700)),
                      Text(p.dtypes[col] ?? '', style: TextStyle(color: z.textMuted, fontSize: 10.5)),
                    ]),
                  ),
              ],
              rows: [
                for (final row in p.sampleRows)
                  DataRow(cells: [
                    for (final col in p.columnNames.take(12))
                      DataCell(
                        ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 180),
                          child: Text(
                            row[col]?.toString() ?? '—',
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(color: row[col] == null ? z.textFaint : z.textSecondary, fontSize: 12.5),
                          ),
                        ),
                      ),
                  ]),
              ],
            ),
          ),
      ]),
    );
  }

  Widget _columnsCard(BuildContext context, DatasetProfile p, {bool limitForMobile = false}) {
    final z = context.z;
    final cols = limitForMobile ? p.columns.take(8).toList() : p.columns;
    return ZCard(
      padding: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 12),
          child: SectionHeader(
            'Column schema (${p.columns.length})',
            subtitle: 'Detected types, semantic roles, completeness, and ranges',
            size: 16,
            trailing: limitForMobile && p.columns.length > 8
                ? ZLink(_showAllColumns ? 'Show less' : 'Show all ${p.columns.length}', onTap: () => setState(() => _showAllColumns = !_showAllColumns))
                : null,
          ),
        ),
        ZTable(
          minWidth: 640,
          columns: const ['Column', 'Type', 'Role', 'Missing', 'Unique', 'Summary'],
          numericColumns: const {3, 4},
          rows: [
            for (final c in cols)
              [
                Text(c.name, overflow: TextOverflow.ellipsis, style: cellText(context, strong: true)),
                Tag(_schema?.dtypes[c.name] ?? c.type),
                if (c.semanticRole != null) Pill(c.semanticRole!, tone: Tone.info) else Text('—', style: TextStyle(color: z.textFaint)),
                Text('${fmtInt(c.missingCount)} (${fmtPct(c.missingPercentage)})', style: cellText(context)),
                Text(fmtInt(c.uniqueCount), style: cellText(context)),
                Text(
                  c.isNumeric
                      ? 'μ=${fmtNum(c.mean, decimals: 1)} [${fmtNum(c.min, decimals: 1)}..${fmtNum(c.max, decimals: 1)}]'
                      : (c.topCategories.keys.isNotEmpty ? 'Top: ${c.topCategories.keys.take(2).join(', ')}' : '—'),
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: z.textMuted, fontSize: 12),
                ),
              ],
          ],
        ),
      ]),
    );
  }

  Widget _issuesCard(BuildContext context, QualityReport? q) {
    final z = context.z;
    final issues = q?.issues ?? [];
    final fixable = issues.where((i) => i.isDuplicates || i.isMissing).toList();
    final p = _profile;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(spacing: 10, runSpacing: 10, alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(
            q == null ? 'Quality report unavailable' : '${issues.length} quality issue${issues.length == 1 ? '' : 's'}',
            style: heading(16, color: z.text),
          ),
          Wrap(spacing: 8, runSpacing: 8, children: [
            ZButton(
              label: 'Custom transform',
              icon: Icons.tune_rounded,
              height: 34,
              style: ZButtonStyle.outline,
              onPressed: p == null || _busy != null ? null : _openCustomCleaningDialog,
            ),
            ZButton(
              label: 'Fix recommended',
              height: 34,
              loading: _busy == 'plan:Recommended fixes',
              onPressed: fixable.isEmpty || _busy != null
                  ? null
                  : () => _propose('Recommended fixes', [
                        if (fixable.any((i) => i.isDuplicates)) CleaningOperation(type: 'remove_duplicates'),
                        for (final i in fixable.where((i) => i.isMissing))
                          CleaningOperation(
                            type: 'handle_missing_values',
                            column: i.column,
                            strategy: (p?.column(i.column)?.isNumeric ?? false) ? 'fill_median' : 'drop',
                          ),
                      ]),
            ),
          ]),
        ]),
        const SizedBox(height: 14),
        if (issues.isEmpty)
          Text(q == null ? 'Run profiling to evaluate quality.' : 'No structural issues detected.', style: TextStyle(color: z.textMuted, fontSize: 13.5))
        else
          for (final i in issues) _issueTile(context, i),
      ]),
    );
  }

  Widget _issueTile(BuildContext context, QualityIssue i) {
    final z = context.z;
    final numeric = _profile?.column(i.column)?.isNumeric ?? false;
    final key = 'plan:${i.title}${i.column ?? ''}';
    final busy = _busy == key;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(Icons.warning_amber_rounded, size: 16, color: i.severity == 'error' ? z.errorFg : z.warnFg),
          const SizedBox(width: 8),
          Expanded(child: Text('${i.title}${i.column != null ? ' · ${i.column}' : ''}', style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600))),
          Pill(i.severity, tone: i.severity == 'error' ? Tone.error : (i.severity == 'info' ? Tone.neutral : Tone.warn)),
        ]),
        const SizedBox(height: 6),
        Text(i.issue, style: TextStyle(color: z.textSecondary, fontSize: 13, height: 1.4)),
        if (i.recommendation.isNotEmpty) ...[
          const SizedBox(height: 3),
          Text(i.recommendation, style: TextStyle(color: z.textMuted, fontSize: 12.5, height: 1.4)),
        ],
        if (i.isDuplicates || i.isMissing) ...[
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 8, children: [
            if (i.isDuplicates)
              ZButton(label: 'Remove duplicates', height: 32, style: ZButtonStyle.outline, loading: busy, onPressed: _busy != null ? null : () => _propose('${i.title}${i.column ?? ''}', _opsFor(i))),
            if (i.isMissing) ...[
              ZButton(label: 'Drop rows', height: 32, style: ZButtonStyle.outline, loading: busy, onPressed: _busy != null ? null : () => _propose('${i.title}${i.column ?? ''}', _opsFor(i))),
              if (numeric) ...[
                ZButton(label: 'Fill median', height: 32, style: ZButtonStyle.secondary, onPressed: _busy != null ? null : () => _propose('${i.title}${i.column ?? ''}', _opsFor(i, strategy: 'fill_median'))),
                ZButton(label: 'Fill mean', height: 32, style: ZButtonStyle.secondary, onPressed: _busy != null ? null : () => _propose('${i.title}${i.column ?? ''}', _opsFor(i, strategy: 'fill_mean'))),
              ] else
                ZButton(label: 'Fill mode', height: 32, style: ZButtonStyle.secondary, onPressed: _busy != null ? null : () => _propose('${i.title}${i.column ?? ''}', _opsFor(i, strategy: 'fill_mode'))),
            ],
          ]),
        ],
      ]),
    );
  }

  Widget _plansCard(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SectionHeader('Cleaning plans', subtitle: 'Preview impact and approve before modifying active data', size: 16),
        const SizedBox(height: 12),
        if (_plans.isEmpty)
          Text('No cleaning plans proposed yet.', style: TextStyle(color: z.textMuted, fontSize: 13))
        else
          for (final p in _plans.take(6))
            InkWell(
              onTap: () async {
                final s = context.read<AppState>();
                final fresh = await s.api.getCleaningPlan(s.currentDatasetId!, p.id).catchError((_) => p);
                if (mounted) await _reviewPlan(fresh);
              },
              borderRadius: BorderRadius.circular(ZRadii.sm),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(p.name, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
                      Text('${p.operations.length} ops · ${fmtRelative(p.createdAt)}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                    ]),
                  ),
                  Pill(p.status, tone: _planTone(p.status)),
                ]),
              ),
            ),
      ]),
    );
  }

  Widget _versionsCard(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SectionHeader('Dataset versions', subtitle: 'Immutable snapshots preserved in S3', size: 16),
        const SizedBox(height: 12),
        if (_versions.isEmpty)
          Text('Only initial version present.', style: TextStyle(color: z.textMuted, fontSize: 13))
        else
          for (final v in _versions.take(6))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Row(children: [
                Container(
                  width: 30,
                  height: 30,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.sm)),
                  child: Text('v${v.versionNumber}', style: TextStyle(color: z.text, fontSize: 12, fontWeight: FontWeight.w700)),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(v.changeDescription ?? 'Version ${v.versionNumber}', overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600)),
                    Text('${fmtInt(v.rowCount)} rows · ${fmtBytes(v.fileSizeBytes)} · ${fmtRelative(v.createdAt)}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                  ]),
                ),
              ]),
            ),
      ]),
    );
  }

  Widget _jobsCard(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SectionHeader('Processing history', subtitle: 'Background ingestion & profiling jobs', size: 16),
        const SizedBox(height: 12),
        if (_jobs.isEmpty)
          Text('No background jobs recorded.', style: TextStyle(color: z.textMuted, fontSize: 13))
        else
          for (final j in _jobs.take(5))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Row(children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(j.jobType, style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600)),
                    Text(
                      '${fmtRelative(j.createdAt)}${j.retryCount > 0 ? ' · ${j.retryCount} retries' : ''}',
                      style: TextStyle(color: z.textMuted, fontSize: 12),
                    ),
                    if (j.errorMessage != null && j.errorMessage!.isNotEmpty)
                      Text(j.errorMessage!, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.errorFg, fontSize: 12)),
                  ]),
                ),
                const SizedBox(width: 8),
                Pill(j.status, tone: _jobTone(j.status)),
              ]),
            ),
      ]),
    );
  }

  Widget _anomaliesCard(BuildContext context) {
    final z = context.z;
    final s = context.read<AppState>();
    final a = _anomalies;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SectionHeader(
          'Outliers',
          subtitle: a == null ? 'Run IQR scan on numeric columns' : '${fmtInt(a.total)} flagged observations',
          size: 16,
          trailing: ZButton(
            label: a == null ? 'Detect' : 'Re-check',
            height: 32,
            style: ZButtonStyle.outline,
            loading: _busy == 'anomalies',
            onPressed: _busy != null
                ? null
                : () => _run('anomalies', () async {
                      final r = await s.api.detectAnomalies(s.currentDatasetId!);
                      if (mounted) setState(() => _anomalies = r);
                    }, reload: false),
          ),
        ),
        const SizedBox(height: 10),
        if (a != null && a.items.isEmpty)
          Text('No statistical outliers detected.', style: TextStyle(color: z.textMuted, fontSize: 13))
        else
          for (final i in (a?.items ?? <AnomalyItem>[]).take(6))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Row(children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(i.column, style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600)),
                    Text(
                      i.type.replaceAll('_', ' ') +
                          (i.details['lower_bound'] != null ? ' · [${fmtNum(i.details['lower_bound'] as num?)} .. ${fmtNum(i.details['upper_bound'] as num?)}]' : ''),
                      style: TextStyle(color: z.textMuted, fontSize: 12),
                    ),
                  ]),
                ),
                Pill('${fmtInt(i.count)} rows', tone: Tone.warn),
              ]),
            ),
      ]),
    );
  }

  Widget _savedMetricsCard(BuildContext context, Map<String, dynamic> metrics) {
    final ns = metrics['numeric_summary'] as Map?;
    if (ns == null || ns.isEmpty) return const SizedBox.shrink();
    return ZCard(
      padding: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Padding(
          padding: EdgeInsets.fromLTRB(20, 18, 20, 12),
          child: SectionHeader('Persisted numeric summary', subtitle: 'Computed across stored dataset evidence', size: 16),
        ),
        ZTable(
          minWidth: 560,
          columns: const ['Column', 'Count', 'Sum', 'Mean', 'Median', 'Min – Max'],
          numericColumns: const {1, 2, 3, 4, 5},
          rows: [
            for (final entry in ns.entries)
              if (entry.value is Map)
                [
                  Text(entry.key.toString(), style: cellText(context, strong: true)),
                  Text(fmtInt(entry.value['count'] as num?), style: cellText(context)),
                  Text(fmtCompact(entry.value['sum'] as num?), style: cellText(context)),
                  Text(fmtNum(entry.value['mean'] as num?, decimals: 2), style: cellText(context)),
                  Text(fmtNum(entry.value['median'] as num?, decimals: 2), style: cellText(context)),
                  Text('${fmtCompact(entry.value['min'] as num?)} – ${fmtCompact(entry.value['max'] as num?)}', style: cellText(context)),
                ],
          ],
        ),
      ]),
    );
  }
}
