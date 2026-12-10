import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../platform/files.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

class ModelsScreen extends StatefulWidget {
  const ModelsScreen({super.key});

  @override
  State<ModelsScreen> createState() => _ModelsScreenState();
}

class _ModelsScreenState extends State<ModelsScreen> {
  List<MlModel> _models = [];
  MlModel? _selected;
  Map<String, dynamic>? _versions;
  ArtifactValidationReport? _validation;
  ModelPredictionResult? _prediction;
  final Map<String, TextEditingController> _featureCtrls = {};
  bool _loading = true;
  bool _downloading = false;
  bool _validating = false;
  bool _predicting = false;
  bool _showRawManifest = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _load();
    });
  }

  @override
  void dispose() {
    for (final c in _featureCtrls.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    final s = context.read<AppState>();
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final paged = await s.api.listModels(page: 1, pageSize: 50);
      if (!mounted) return;
      _models = paged.items;
      final requested = s.selectedModelId;
      s.selectedModelId = null;
      if (requested != null) {
        await _select(requested);
        if (!mounted || _selected?.id == requested) return;
      }
      if (_models.isNotEmpty) {
        final pick = _models.where((m) => m.id == _selected?.id).firstOrNull ??
            _models.where((m) => m.isSelected).firstOrNull ??
            _models.first;
        await _select(pick.id, silent: true);
      } else {
        _selected = null;
        _versions = null;
      }
    } on ApiException catch (e) {
      _error = e.message;
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  List<String> _featureColumnsFor(MlModel m) {
    final fromValidation = _validation?.expectedFeatures;
    if (fromValidation != null && fromValidation.isNotEmpty) return fromValidation;
    final fromManifest = m.manifest?['feature_columns'] ?? m.manifest?['expected_features'] ?? m.manifest?['features'];
    if (fromManifest is List) return fromManifest.map((e) => e.toString()).toList();
    return const [];
  }

  void _syncFeatureControllers(MlModel m) {
    final cols = _featureColumnsFor(m);
    for (final col in cols) {
      _featureCtrls.putIfAbsent(col, () => TextEditingController());
    }
  }

  Future<void> _select(String id, {bool silent = false}) async {
    final s = context.read<AppState>();
    try {
      final detail = await s.api.getModel(id);
      Map<String, dynamic>? versions;
      try {
        versions = await s.api.getModelVersions(id);
      } on ApiException {
        versions = null;
      }
      if (!mounted) return;
      setState(() {
        _selected = detail;
        _versions = versions;
        _validation = null;
        _prediction = null;
        _syncFeatureControllers(detail);
      });
    } on ApiException catch (e) {
      if (!silent && mounted) toast(context, e.message, error: true);
    }
  }

  Future<void> _downloadBundle(MlModel m) async {
    final s = context.read<AppState>();
    setState(() => _downloading = true);
    try {
      final file = await s.api.downloadModel(m.id, '${m.modelName.replaceAll(' ', '_')}_bundle.zip');
      await saveDownload(file.bytes, file.fileName, extensions: const ['zip']);
      if (mounted) toast(context, 'Downloaded ${file.fileName}');
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _downloading = false);
    }
  }

  Future<void> _downloadPdf(MlModel m) async {
    final s = context.read<AppState>();
    setState(() => _downloading = true);
    try {
      final file = await s.api.downloadModelReportPdf(m.id, '${m.modelName.replaceAll(' ', '_')}_report.pdf');
      if (mounted) await saveBytes(context, file.bytes, file.fileName, extensions: const ['pdf']);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _downloading = false);
    }
  }

  Future<void> _validate(MlModel m) async {
    final s = context.read<AppState>();
    setState(() => _validating = true);
    try {
      final report = await s.api.validateModel(m.id);
      if (mounted) {
        setState(() {
          _validation = report;
          _syncFeatureControllers(m);
        });
        toast(context, report.valid ? 'Artifact validated successfully.' : 'Artifact validation reported warnings or errors.', error: !report.valid);
      }
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _validating = false);
    }
  }

  Future<void> _runPrediction(MlModel m) async {
    final s = context.read<AppState>();
    final cols = _featureColumnsFor(m);
    if (cols.isEmpty) {
      toast(context, 'Validate the artifact first or supply JSON features.', error: true);
      return;
    }
    final record = <String, dynamic>{};
    for (final col in cols) {
      final raw = (_featureCtrls[col]?.text ?? '').trim();
      if (raw.isEmpty) {
        record[col] = null;
      } else {
        final numVal = num.tryParse(raw);
        record[col] = numVal ?? raw;
      }
    }
    setState(() => _predicting = true);
    try {
      final res = await s.api.predictModel(m.id, [record]);
      if (mounted) setState(() => _prediction = res);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _predicting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();

    final content = PageBody(
      maxWidth: 1280,
      gap: 20,
      children: [
        if (_loading)
          const LoadingBox(label: 'Loading model registry...')
        else if (_error != null)
          ErrorBanner(_error!, onRetry: _load)
        else if (_models.isEmpty)
          ZCard(
            child: EmptyState(
              icon: Icons.model_training_outlined,
              title: 'No trained models yet',
              message: 'Run an AutoML experiment to train, evaluate, and register models for live inference and export.',
              action: ZButton(label: 'Open AutoML Studio', icon: Icons.science_outlined, onPressed: () => s.go(AppRoute.experiments)),
            ),
          )
        else
          LayoutBuilder(builder: (context, c) {
            final list = _modelsList(context);
            final detail = _selected != null ? _detailCard(context, _selected!) : const SizedBox.shrink();
            if (c.maxWidth < 960) {
              return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [list, const SizedBox(height: 16), detail]);
            }
            return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SizedBox(width: 340, child: list),
              const SizedBox(width: 18),
              Expanded(child: detail),
            ]);
          }),
      ],
    );

    return AppShell(
      breadcrumb: 'Machine Learning',
      title: 'Models & Inference',
      actions: [
        ZButton(label: 'Refresh', style: ZButtonStyle.outline, icon: Icons.refresh_rounded, onPressed: _loading ? null : _load),
        ZButton(label: 'AutoML Studio', style: ZButtonStyle.secondary, icon: Icons.science_outlined, onPressed: () => s.go(AppRoute.experiments)),
      ],
      mobile: MobileChrome(
        title: 'Models',
        tabBar: true,
        actions: [
          MobileIconButton(icon: Icons.refresh_rounded, label: 'Refresh', onPressed: _load),
        ],
        body: content,
      ),
      child: content,
    );
  }

  Widget _modelsList(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SectionHeader('Trained models', subtitle: '${_models.length} model(s)', size: 16),
        const SizedBox(height: 12),
        for (final m in _models)
          InkWell(
            onTap: () => _select(m.id),
            borderRadius: BorderRadius.circular(ZRadii.md),
            child: Container(
              margin: const EdgeInsets.only(bottom: 8),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: _selected?.id == m.id ? z.brandSoft : z.surface2,
                borderRadius: BorderRadius.circular(ZRadii.md),
                border: Border.all(color: _selected?.id == m.id ? z.brand : z.border),
              ),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text(m.modelName, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontWeight: FontWeight.w600, fontSize: 13.5))),
                  Pill(m.isSelected ? 'Selected' : 'Candidate', tone: m.isSelected ? Tone.success : Tone.neutral),
                ]),
                const SizedBox(height: 4),
                Text(
                  '${m.algorithm} · ${m.taskType ?? 'ML'}${m.targetColumn != null ? ' → ${m.targetColumn}' : ''}',
                  style: TextStyle(color: z.textMuted, fontSize: 12),
                ),
                if (m.validationScore != null) ...[
                  const SizedBox(height: 4),
                  Text(
                    '${m.primaryMetric ?? 'score'}: ${m.validationScore!.toStringAsFixed(4)}',
                    style: TextStyle(color: z.textSecondary, fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                ],
              ]),
            ),
          ),
      ]),
    );
  }

  Widget _detailCard(BuildContext context, MlModel m) {
    final z = context.z;
    final candidates = (_versions?['models'] as List? ?? []).whereType<Map>().toList();
    final features = _featureColumnsFor(m);

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      ZCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SectionHeader(
            m.modelName,
            subtitle: 'Algorithm: ${m.algorithm} · Task: ${m.taskType ?? 'N/A'} · Target: ${m.targetColumn ?? 'N/A'}',
            trailing: Wrap(spacing: 8, runSpacing: 8, children: [
              ZButton(
                label: 'Validate artifact',
                icon: Icons.verified_outlined,
                style: ZButtonStyle.outline,
                height: 36,
                loading: _validating,
                onPressed: _validating ? null : () => _validate(m),
              ),
              ZButton(
                label: 'PDF report',
                icon: Icons.picture_as_pdf_outlined,
                style: ZButtonStyle.secondary,
                height: 36,
                loading: _downloading,
                onPressed: _downloading ? null : () => _downloadPdf(m),
              ),
              if (m.isSelected)
                ZButton(
                  label: 'Download bundle (.zip)',
                  icon: Icons.download_rounded,
                  height: 36,
                  loading: _downloading,
                  onPressed: _downloading ? null : () => _downloadBundle(m),
                ),
            ]),
          ),
          const SizedBox(height: 14),
          Wrap(spacing: 10, runSpacing: 8, children: [
            Pill('Primary metric: ${m.primaryMetric ?? 'N/A'}', tone: Tone.brand),
            if (m.validationScore != null) Pill('Validation: ${m.validationScore!.toStringAsFixed(4)}', tone: Tone.success),
            if (m.testScore != null) Pill('Held-out test: ${m.testScore!.toStringAsFixed(4)}', tone: Tone.success),
            if (m.criticVerdict != null)
              Pill('Critic verdict: ${m.criticVerdict}', tone: m.criticVerdict == 'accept' ? Tone.success : Tone.warn),
          ]),
          if (m.criticWarning != null) ...[
            const SizedBox(height: 12),
            ErrorBanner(m.criticWarning!, tone: Tone.warn),
          ],
          if (_validation != null) ...[
            const SizedBox(height: 14),
            _validationBox(context, _validation!),
          ],
          if (m.metrics != null && m.metrics!.isNotEmpty) ...[
            const SizedBox(height: 18),
            const SectionHeader('Evaluation metrics', size: 15),
            const SizedBox(height: 8),
            ZTable(
              minWidth: 360,
              columns: const ['Metric', 'Value'],
              numericColumns: const {1},
              rows: [
                for (final e in m.metrics!.entries)
                  [
                    Text(e.key, style: cellText(context, strong: true)),
                    Text(e.value is num ? fmtNum(e.value as num, decimals: 4) : e.value.toString(), style: cellText(context)),
                  ],
              ],
            ),
          ],
          if (m.manifest != null) ...[
            const SizedBox(height: 16),
            Row(children: [
              const Expanded(child: SectionHeader('Artifact manifest & environment', size: 15)),
              ZLink(_showRawManifest ? 'Hide JSON' : 'Inspect JSON', onTap: () => setState(() => _showRawManifest = !_showRawManifest)),
            ]),
            if (_showRawManifest) ...[
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
                child: SelectableText(
                  const JsonEncoder.withIndent('  ').convert(m.manifest),
                  style: TextStyle(color: z.textSecondary, fontSize: 12, fontFamily: 'monospace'),
                ),
              ),
            ],
          ],
        ]),
      ),
      const SizedBox(height: 16),

      // Interactive Prediction Playground
      ZCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SectionHeader(
            'Live inference playground',
            subtitle: features.isEmpty
                ? 'Run "Validate artifact" above to inspect expected input schema'
                : 'Score one observation against the exported scikit-learn pipeline (${features.length} features)',
            size: 16,
          ),
          const SizedBox(height: 14),
          if (features.isEmpty)
            Align(
              alignment: Alignment.centerLeft,
              child: ZButton(
                label: 'Load expected features via validation',
                icon: Icons.schema_outlined,
                style: ZButtonStyle.outline,
                loading: _validating,
                onPressed: _validating ? null : () => _validate(m),
              ),
            )
          else ...[
            Wrap(spacing: 12, runSpacing: 12, children: [
              for (final col in features)
                SizedBox(
                  width: 210,
                  child: ZTextField(
                    label: col,
                    hint: 'Enter value',
                    controller: _featureCtrls.putIfAbsent(col, () => TextEditingController()),
                  ),
                ),
            ]),
            const SizedBox(height: 16),
            Row(children: [
              ZButton(
                label: _predicting ? 'Predicting...' : 'Run prediction',
                icon: Icons.bolt_rounded,
                loading: _predicting,
                onPressed: _predicting ? null : () => _runPrediction(m),
              ),
              const SizedBox(width: 10),
              ZButton(
                label: 'Clear inputs',
                style: ZButtonStyle.secondary,
                onPressed: () {
                  for (final col in features) {
                    _featureCtrls[col]?.clear();
                  }
                  setState(() => _prediction = null);
                },
              ),
            ]),
            if (_prediction != null) ...[
              const SizedBox(height: 16),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(color: z.successBg, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.successFg.withValues(alpha: 0.35))),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Prediction output (${_prediction!.targetColumn ?? 'target'})', style: TextStyle(color: z.successFg, fontSize: 12.5, fontWeight: FontWeight.w700)),
                  const SizedBox(height: 6),
                  Text(
                    _prediction!.predictions.isEmpty ? 'No output returned' : '${_prediction!.predictions.first}',
                    style: heading(22, color: z.text),
                  ),
                  if (_prediction!.probabilities != null && _prediction!.probabilities!.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    Wrap(spacing: 8, runSpacing: 6, children: [
                      for (final e in _prediction!.probabilities!.first.entries)
                        Tag('${e.key}: ${(e.value * 100).toStringAsFixed(1)}%'),
                    ]),
                  ],
                ]),
              ),
            ],
          ],
        ]),
      ),

      if (candidates.isNotEmpty) ...[
        const SizedBox(height: 16),
        ZCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            SectionHeader('Experiment candidate comparison', subtitle: '${candidates.length} candidate(s)', size: 15),
            const SizedBox(height: 10),
            for (final c in candidates)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Row(children: [
                  Expanded(child: Text('${c['model_name']} (${c['algorithm']})', style: TextStyle(color: z.text, fontWeight: FontWeight.w600, fontSize: 13))),
                  Text(jsonEncode(c['metrics']), style: TextStyle(color: z.textMuted, fontSize: 12)),
                ]),
              ),
          ]),
        ),
      ],
    ]);
  }

  Widget _validationBox(BuildContext context, ArtifactValidationReport v) {
    final z = context.z;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: v.valid ? z.successBg : z.errorBg,
        borderRadius: BorderRadius.circular(ZRadii.md),
        border: Border.all(color: (v.valid ? z.successFg : z.errorFg).withValues(alpha: 0.35)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(v.valid ? Icons.verified_rounded : Icons.error_outline_rounded, size: 18, color: v.valid ? z.successFg : z.errorFg),
          const SizedBox(width: 8),
          Text(
            v.valid ? 'Artifact validation passed' : 'Artifact validation failed',
            style: TextStyle(color: v.valid ? z.successFg : z.errorFg, fontWeight: FontWeight.w700, fontSize: 13.5),
          ),
        ]),
        if (v.expectedFeatures.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text('Expected features (${v.expectedFeatures.length}): ${v.expectedFeatures.join(', ')}', style: TextStyle(color: z.textSecondary, fontSize: 12.5)),
        ],
        for (final w in v.versionWarnings) Text('Warning: $w', style: TextStyle(color: z.warnFg, fontSize: 12)),
        for (final e in [...v.versionErrors, ...v.errors]) Text('Error: $e', style: TextStyle(color: z.errorFg, fontSize: 12)),
      ]),
    );
  }
}
