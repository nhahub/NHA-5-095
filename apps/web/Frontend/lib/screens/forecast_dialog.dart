import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../core/dashboard_engine.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/charts.dart';
import '../widgets/common.dart';

class ForecastDialog extends StatefulWidget {
  const ForecastDialog({super.key, required this.api, required this.datasetId});

  final ZAnalystApi api;
  final String datasetId;

  @override
  State<ForecastDialog> createState() => _ForecastDialogState();
}

class _ForecastDialogState extends State<ForecastDialog> {
  late final Future<DatasetProfile> _profile;
  String? _dateColumn;
  String? _targetColumn;
  int _horizon = 6;
  String _aggregation = 'sum';
  bool _busy = false;
  String? _error;
  Map<String, dynamic>? _result;

  @override
  void initState() {
    super.initState();
    _profile = widget.api.getProfile(widget.datasetId);
  }

  Future<void> _run() async {
    setState(() {
      _busy = true;
      _error = null;
      _result = null;
    });
    try {
      final result = await widget.api.forecast(
        widget.datasetId,
        dateColumn: _dateColumn!,
        targetColumn: _targetColumn!,
        horizonMonths: _horizon,
        aggregation: _aggregation,
      );
      if (mounted) setState(() => _result = result);
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return AlertDialog(
      title: Text('Time-series forecast', style: heading(20, color: z.text)),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 680, maxHeight: 580),
        child: SingleChildScrollView(
          child: FutureBuilder<DatasetProfile>(
            future: _profile,
            builder: (context, snapshot) {
              if (snapshot.connectionState == ConnectionState.waiting) {
                return const LoadingBox(label: 'Inspecting temporal & numeric columns...', height: 140);
              }
              if (snapshot.hasError || !snapshot.hasData) {
                return ErrorBanner('${snapshot.error ?? 'Could not load dataset profile.'}');
              }
              final profile = snapshot.data!;
              final dateCols = profile.columns
                  .where((c) => c.type.toLowerCase() == 'datetime' || c.semanticRole == 'datetime')
                  .map((c) => c.name)
                  .toList();
              final numCols = profile.columns.where((c) => c.isNumeric).map((c) => c.name).toList();
              if (dateCols.isEmpty || numCols.isEmpty) {
                return const ErrorBanner(
                  'Forecasting requires at least one datetime column and one numeric target column.',
                  tone: Tone.warn,
                );
              }
              _dateColumn ??= dateCols.first;
              _targetColumn ??= numCols.first;

              return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
                Text(
                  'Fits rolling-origin backtested time-series models with 90% nominal prediction intervals.',
                  style: TextStyle(color: z.textMuted, fontSize: 13),
                ),
                const SizedBox(height: 16),
                Wrap(spacing: 12, runSpacing: 12, children: [
                  ZSelect<String>(
                    label: 'Date column',
                    width: 210,
                    value: _dateColumn!,
                    items: dateCols,
                    onChanged: _busy ? null : (v) => setState(() {
                      _dateColumn = v;
                      _result = null;
                    }),
                  ),
                  ZSelect<String>(
                    label: 'Target metric',
                    width: 210,
                    value: _targetColumn!,
                    items: numCols,
                    onChanged: _busy ? null : (v) => setState(() {
                      _targetColumn = v;
                      _result = null;
                    }),
                  ),
                  ZSelect<int>(
                    label: 'Horizon (months)',
                    width: 140,
                    value: _horizon,
                    items: const [3, 6, 9, 12],
                    onChanged: _busy ? null : (v) => setState(() {
                      _horizon = v;
                      _result = null;
                    }),
                  ),
                  ZSelect<String>(
                    label: 'Aggregation',
                    width: 140,
                    value: _aggregation,
                    items: const ['sum', 'mean', 'median'],
                    onChanged: _busy ? null : (v) => setState(() {
                      _aggregation = v;
                      _result = null;
                    }),
                  ),
                ]),
                const SizedBox(height: 16),
                Align(
                  alignment: Alignment.centerLeft,
                  child: ZButton(
                    label: _busy ? 'Computing forecast...' : 'Run forecast',
                    icon: Icons.trending_up_rounded,
                    loading: _busy,
                    onPressed: _busy ? null : _run,
                  ),
                ),
                if (_error != null) ...[
                  const SizedBox(height: 14),
                  ErrorBanner(_error!),
                ],
                if (_result != null) ...[
                  const SizedBox(height: 18),
                  _buildResults(context, _result!),
                ],
              ]);
            },
          ),
        ),
      ),
      actions: [
        ZButton(label: 'Close', style: ZButtonStyle.secondary, onPressed: () => Navigator.pop(context)),
      ],
    );
  }

  Widget _buildResults(BuildContext context, Map<String, dynamic> result) {
    final z = context.z;
    final model = result['selected_model']?.toString() ?? 'Auto';
    final rows = (result['forecast'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final scores = (result['backtest'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final patterns = (result['patterns'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final terminalScores = scores.where((r) => r['lead_months'] == _horizon).toList();

    final chartItems = [
      for (final r in rows)
        BarItem(
          r['month']?.toString() ?? '',
          (r['value'] as num?)?.toDouble() ?? 0,
          fmtNum(r['value'] as num?, decimals: 2),
        ),
    ];

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        Expanded(child: Text('Projected trajectory ($_targetColumn)', style: heading(15, color: z.text))),
        Pill('Model: $model', tone: Tone.info),
      ]),
      const SizedBox(height: 12),
      if (chartItems.isNotEmpty) SeriesChart(items: chartItems, height: 180),
      const SizedBox(height: 14),
      ZTable(
        minWidth: 440,
        columns: const ['Period', 'Forecast', 'Lower (90%)', 'Upper (90%)'],
        numericColumns: const {1, 2, 3},
        rows: [
          for (final row in rows)
            [
              Text(row['month']?.toString() ?? '', style: cellText(context, strong: true)),
              Text(fmtNum(row['value'] as num?, decimals: 2), style: cellText(context)),
              Text(fmtNum(row['lower'] as num?, decimals: 2), style: cellText(context)),
              Text(fmtNum(row['upper'] as num?, decimals: 2), style: cellText(context)),
            ],
        ],
      ),
      if (terminalScores.isNotEmpty) ...[
        const SizedBox(height: 14),
        Text('Backtest error at $_horizon-month horizon', style: TextStyle(color: z.textMuted, fontSize: 12, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final b in terminalScores)
            Tag('${b['model']}: MAPE ${b['mape'] != null ? '${(b['mape'] as num).toStringAsFixed(1)}%' : 'N/A'} · RMSE ${fmtNum(b['rmse'] as num?, decimals: 2)}'),
        ]),
      ],
      if (patterns.isNotEmpty) ...[
        const SizedBox(height: 14),
        for (final p in patterns)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text('• ${p['description'] ?? p.toString()}', style: TextStyle(color: z.textSecondary, fontSize: 12.5)),
          ),
      ],
    ]);
  }
}
