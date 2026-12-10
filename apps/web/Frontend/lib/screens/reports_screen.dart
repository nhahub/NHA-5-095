import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/dashboard_engine.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../platform/files.dart';
import '../widgets/common.dart';
import '../widgets/markdown_renderer.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key});

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  List<Report> _reports = [];
  Report? _selected;
  bool _loading = true;
  String? _error;
  bool _generating = false;
  String? _busy;

  String? _aiText;
  String? _rawBody;
  bool _contentLoading = false;
  String? _contentError;
  DashboardData? _dash;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({String? select}) async {
    final s = context.read<AppState>();
    final id = s.currentDatasetId;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      _reports = id == null ? await s.api.listAllReports() : await s.api.listReports(id);
      final pick = select != null ? _reports.where((r) => r.id == select).firstOrNull : (_reports.isNotEmpty ? _reports.first : null);
      if (pick != null) {
        _select(pick);
      } else {
        _selected = null;
      }
      _loadDashboard();
    } on ApiException catch (e) {
      _error = e.message;
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _loadDashboard() async {
    final s = context.read<AppState>();
    final d = s.currentDataset;
    if (d == null) return;
    if (s.dashboards[d.id] != null) {
      setState(() => _dash = s.dashboards[d.id]);
      return;
    }
    try {
      final data = await DashboardEngine(s.api, d, config: s.analysisConfigFor(d.id)).build();
      s.dashboards[d.id] = data;
      if (mounted) setState(() => _dash = data);
    } on ApiException {
      // KPI strip stays hidden gracefully.
    }
  }

  Future<void> _select(Report r) async {
    final s = context.read<AppState>();
    setState(() {
      _selected = r;
      _aiText = null;
      _rawBody = null;
      _contentError = null;
    });
    try {
      final fresh = await s.api.getReport(r.id);
      if (!mounted || _selected?.id != r.id) return;
      setState(() => _selected = fresh);
      if (fresh.status != 'Completed') return;
      setState(() => _contentLoading = true);
      final ext = fresh.format.toLowerCase() == 'json' ? 'json' : 'html';
      final f = await s.api.downloadReport(fresh.id, '${fresh.title}.$ext');
      final text = utf8.decode(f.bytes, allowMalformed: true);
      if (!mounted || _selected?.id != r.id) return;
      setState(() {
        _rawBody = text;
        _aiText = fresh.format.toLowerCase() == 'json' ? _extractAiFromJson(text) : _extractAi(text);
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _contentError = e.message);
    } finally {
      if (mounted) setState(() => _contentLoading = false);
    }
  }

  static String? _extractAiFromJson(String raw) {
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map && decoded['aiAnalysis'] != null) {
        return decoded['aiAnalysis'].toString().trim();
      }
    } catch (_) {}
    return null;
  }

  static String? _extractAi(String html) {
    final m = RegExp(r'<h2>AI Analysis</h2>\s*<div[^>]*>(.*?)</div>\s*</div>', dotAll: true).firstMatch(html);
    if (m == null) return null;
    var t = m.group(1)!.replaceAll(RegExp(r'<br\s*/?>'), '\n');
    t = t.replaceAll(RegExp(r'</(p|h[1-6]|li|tr|blockquote|pre)>', caseSensitive: false), '\n');
    t = t.replaceAll(RegExp(r'<[^>]+>'), '');
    t = t
        .replaceAll('&quot;', '"')
        .replaceAll('&#39;', "'")
        .replaceAll('&#x27;', "'")
        .replaceAll('&lt;', '<')
        .replaceAll('&gt;', '>')
        .replaceAllMapped(RegExp(r'&#(\d+);'), (x) => String.fromCharCode(int.parse(x.group(1)!)))
        .replaceAll('&amp;', '&');
    try {
      final j = jsonDecode(t);
      if (j is Map && (j['answer'] ?? j['response']) != null) {
        return (j['answer'] ?? j['response']).toString().trim();
      }
    } catch (_) {}
    return t.trim();
  }

  Future<void> _generate() async {
    final s = context.read<AppState>();
    final d = s.currentDataset;
    if (d == null) return;
    final z = context.z;
    final title = TextEditingController(text: '${d.name} — Analytical Report (${fmtDate(DateTime.now())})');
    final desc = TextEditingController();
    var format = 'Html';
    var anomalies = true;
    var ai = true;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) => AlertDialog(
          title: Text('Generate report', style: heading(20, color: z.text)),
          content: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                ZTextField(label: 'Title', controller: title),
                const SizedBox(height: 14),
                ZTextField(label: 'Description (optional)', controller: desc, maxLines: 3, height: 84),
                const SizedBox(height: 14),
                ZSelect<String>(
                  label: 'Format',
                  value: format,
                  items: const ['Html', 'Json'],
                  width: 420,
                  onChanged: (v) => set(() => format = v),
                ),
                const SizedBox(height: 6),
                ToggleRow(
                  title: 'Include outlier analysis',
                  subtitle: 'Includes detected anomalies from dataset profile',
                  value: anomalies,
                  onChanged: (v) => set(() => anomalies = v),
                ),
                ToggleRow(
                  title: 'Include AI narrative',
                  subtitle: 'Generated by Copilot from persisted metrics & profile',
                  value: ai,
                  onChanged: (v) => set(() => ai = v),
                ),
              ]),
            ),
          ),
          actions: [
            ZButton(label: 'Cancel', style: ZButtonStyle.secondary, height: 40, onPressed: () => Navigator.pop(ctx, false)),
            ZButton(label: 'Generate', height: 40, onPressed: () => Navigator.pop(ctx, true)),
          ],
        ),
      ),
    );
    final titleText = title.text.trim();
    final descText = desc.text.trim();
    title.dispose();
    desc.dispose();
    if (ok != true || titleText.isEmpty) return;

    setState(() => _generating = true);
    try {
      final r = await s.api.createReport(
        d.id,
        title: titleText,
        description: descText.isEmpty ? null : descText,
        format: format,
        includeAnomalies: anomalies,
        includeAiInsights: ai,
      );
      if (mounted) {
        toast(context, r.status == 'Failed' ? (r.errorMessage ?? 'Report generation failed.') : 'Report generated.', error: r.status == 'Failed');
      }
      await _load(select: r.id);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _generating = false);
    }
  }

  Future<void> _openInBrowser(Report r) async {
    final s = context.read<AppState>();
    setState(() => _busy = 'open');
    try {
      final f = await s.api.downloadReport(r.id, '${r.title}.html');
      await openHtmlDocument(f.bytes, r.id);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _save(Report r, {bool pdf = false}) async {
    final s = context.read<AppState>();
    setState(() => _busy = pdf ? 'pdf' : 'save');
    try {
      final ext = r.format.toLowerCase() == 'json' ? 'json' : 'html';
      final f = pdf
          ? await s.api.downloadReportPdf(r.id, '${r.title}.pdf')
          : await s.api.downloadReport(r.id, '${r.title}.$ext');
      if (mounted) await saveBytes(context, f.bytes, f.fileName, extensions: [pdf ? 'pdf' : ext]);
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _delete(Report r) async {
    final s = context.read<AppState>();
    final ok = await confirm(context, title: 'Delete report?', message: '“${r.title}” will be permanently deleted.', confirmLabel: 'Delete', danger: true);
    if (!ok) return;
    try {
      await s.api.deleteReport(r.id);
      if (mounted) toast(context, 'Report deleted.');
      await _load();
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    return AppShell(
      breadcrumb: 'Outputs',
      title: 'Reports',
      actions: [
        const DatasetPicker(),
        ZButton(
          label: 'Generate report',
          icon: Icons.auto_awesome_outlined,
          loading: _generating,
          onPressed: s.currentDataset == null ? null : _generate,
        ),
      ],
      mobile: MobileChrome(
        title: _selected?.title ?? 'Reports',
        subtitle: _selected == null
            ? s.currentDataset?.originalFileName
            : 'Auto-generated report · ${fmtDate(_selected!.generatedAt ?? _selected!.createdAt)}',
        leading: MobileLeading.back,
        onLeading: () => s.go(AppRoute.home),
        actions: [
          MobileIconButton(icon: Icons.history_rounded, label: 'All reports', onPressed: () => _reportsSheet(context)),
        ],
        body: _mobileBody(context, s),
        bottomBar: s.currentDataset == null
            ? null
            : (_selected?.status == 'Completed'
                ? Row(children: [
                    Expanded(
                      child: MobileButton(
                        label: 'Save PDF',
                        style: ZButtonStyle.outline,
                        loading: _busy == 'pdf',
                        onPressed: _busy == null ? () => _save(_selected!, pdf: true) : null,
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: MobileButton(
                        label: 'Download',
                        loading: _busy == 'save',
                        onPressed: _busy == null ? () => _save(_selected!) : null,
                      ),
                    ),
                  ])
                : MobileButton(label: 'Generate report', loading: _generating, onPressed: _generate)),
      ),
      child: _body(context, s),
    );
  }

  void _reportsSheet(BuildContext context) {
    showMobileSheet(
      context,
      title: 'Report library',
      subtitle: context.read<AppState>().currentDataset?.originalFileName ?? 'All workspace reports',
      builder: (ctx) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (context.read<AppState>().currentDataset != null)
          MobileButton(
            label: 'Generate a new report',
            icon: Icons.auto_awesome_outlined,
            onPressed: () {
              Navigator.pop(ctx);
              _generate();
            },
          ),
        const SizedBox(height: 8),
        if (_reports.isEmpty) Padding(padding: const EdgeInsets.all(12), child: Text('No reports found.', style: TextStyle(color: ctx.z.textMuted))),
        for (final r in _reports)
          MobileListRow(
            title: r.title,
            subtitle: '${r.format.toUpperCase()} · ${fmtRelative(r.generatedAt ?? r.createdAt)}',
            trailing: Pill(r.status, tone: switch (r.status) { 'Completed' => Tone.success, 'Failed' => Tone.error, _ => Tone.warn }),
            onTap: () {
              Navigator.pop(ctx);
              _select(r);
            },
          ),
      ]),
    );
  }

  Widget _mobileBody(BuildContext context, AppState s) {
    if (_loading && _reports.isEmpty) return const LoadingBox(label: 'Loading reports...', height: 280);
    if (_error != null) return ErrorBanner(_error!, onRetry: _load);
    final z = context.z;
    final r = _selected;
    if (r == null) {
      return EmptyState(
        icon: Icons.description_outlined,
        title: 'No reports yet',
        message: s.currentDataset == null
            ? 'Select or upload a dataset first to generate analytical reports.'
            : 'Generate a report to capture metrics, anomalies, and AI insights.',
        action: s.currentDataset == null
            ? ZButton(label: 'Browse datasets', onPressed: () => s.go(AppRoute.upload))
            : ZButton(label: 'Generate report', onPressed: _generate),
      );
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (r.description != null && r.description!.isNotEmpty)
        Text(r.description!, style: TextStyle(color: z.textSecondary, fontSize: 14, height: 1.5)),
      const SizedBox(height: 12),
      if (r.status == 'Pending' || r.status == 'Generating')
        const LoadingBox(label: 'Generating report...', height: 120)
      else if (r.status == 'Failed')
        ErrorBanner(r.errorMessage ?? 'Report generation failed.')
      else if (_contentLoading)
        const LoadingBox(label: 'Loading report content...', height: 160)
      else if (_contentError != null)
        ErrorBanner(_contentError!, onRetry: () => _select(r))
      else if (_aiText != null && _aiText!.isNotEmpty)
        MarkdownRenderer(_aiText!)
      else
        Text('Open or download this ${r.format.toUpperCase()} report to view its full structured contents.', style: TextStyle(color: z.textMuted, fontSize: 14)),
    ]);
  }

  Widget _body(BuildContext context, AppState s) {
    if (_loading && _reports.isEmpty) return const PageBody(children: [LoadingBox(label: 'Loading reports...', height: 340)]);
    if (_error != null) return PageBody(children: [ErrorBanner(_error!, onRetry: _load)]);
    return PageBody(children: [
      LayoutBuilder(builder: (context, c) {
        final article = _selected == null ? _emptyArticle(context, s) : _article(context, s, _selected!);
        final list = _history(context);
        if (c.maxWidth < 960) return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [list, const SizedBox(height: 18), article]);
        return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: article),
          const SizedBox(width: 20),
          SizedBox(width: 320, child: list),
        ]);
      }),
    ]);
  }

  Widget _emptyArticle(BuildContext context, AppState s) => ZCard(
        child: EmptyState(
          icon: Icons.description_outlined,
          title: 'No reports yet',
          message: s.currentDataset == null
              ? 'Select a dataset to generate or filter reports.'
              : 'Generate an HTML or JSON report backed by "${s.currentDataset!.name}" metrics and AI commentary.',
          action: ZButton(
            label: s.currentDataset == null ? 'Select dataset' : 'Generate report',
            loading: _generating,
            onPressed: s.currentDataset == null ? () => s.go(AppRoute.upload) : _generate,
          ),
        ),
      );

  Widget _history(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SectionHeader(
          'Report library',
          size: 16,
          trailing: IconButton(tooltip: 'Refresh', onPressed: _load, icon: Icon(Icons.refresh_rounded, size: 18, color: z.textMuted)),
        ),
        const SizedBox(height: 8),
        if (_reports.isEmpty) Text('No reports available.', style: TextStyle(color: z.textMuted, fontSize: 13)),
        for (final r in _reports)
          Material(
            color: _selected?.id == r.id ? z.brandSoft : Colors.transparent,
            borderRadius: BorderRadius.circular(ZRadii.sm),
            child: InkWell(
              borderRadius: BorderRadius.circular(ZRadii.sm),
              onTap: () => _select(r),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                child: Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(r.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
                      Text('${r.format.toUpperCase()} · ${fmtRelative(r.generatedAt ?? r.createdAt)}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                    ]),
                  ),
                  Pill(r.status, tone: switch (r.status) { 'Completed' => Tone.success, 'Failed' => Tone.error, _ => Tone.warn }),
                ]),
              ),
            ),
          ),
      ]),
    );
  }

  Widget _article(BuildContext context, AppState s, Report r) {
    final z = context.z;
    final d = s.currentDataset;
    final dash = _dash;
    final isJson = r.format.toLowerCase() == 'json';

    return ZCard(
      padding: const EdgeInsets.all(28),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('ANALYTICAL REPORT · ${r.format.toUpperCase()}', style: TextStyle(color: z.brand, fontSize: 11.5, fontWeight: FontWeight.w700, letterSpacing: 0.7)),
        const SizedBox(height: 8),
        Text(r.title, style: heading(26, color: z.text)),
        const SizedBox(height: 6),
        Text(
          '${d != null ? '${d.name} · ${fmtInt(d.rowCount)} rows · ' : ''}Generated ${fmtDate(r.generatedAt ?? r.createdAt)}',
          style: TextStyle(color: z.textMuted, fontSize: 13),
        ),
        if (r.description != null && r.description!.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(r.description!, style: TextStyle(color: z.textSecondary, fontSize: 14, height: 1.5)),
        ],
        const SizedBox(height: 18),
        Wrap(spacing: 10, runSpacing: 10, children: [
          if (!isJson)
            ZButton(
              label: 'Preview HTML',
              icon: Icons.open_in_new_rounded,
              height: 38,
              loading: _busy == 'open',
              onPressed: r.status == 'Completed' && _busy == null ? () => _openInBrowser(r) : null,
            ),
          ZButton(
            label: isJson ? 'Save JSON' : 'Save HTML',
            style: ZButtonStyle.secondary,
            icon: Icons.download_rounded,
            height: 38,
            loading: _busy == 'save',
            onPressed: r.status == 'Completed' && _busy == null ? () => _save(r) : null,
          ),
          ZButton(
            label: 'Save PDF',
            style: ZButtonStyle.secondary,
            icon: Icons.picture_as_pdf_outlined,
            height: 38,
            loading: _busy == 'pdf',
            onPressed: r.status == 'Completed' && _busy == null ? () => _save(r, pdf: true) : null,
          ),
          ZButton(label: 'Delete', style: ZButtonStyle.danger, height: 38, onPressed: () => _delete(r)),
        ]),
        const SizedBox(height: 22),
        if (dash != null) ...[
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md)),
            child: Wrap(spacing: 28, runSpacing: 14, children: [
              for (final k in dash.kpis.where((k) => k.available).take(4))
                Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                  Text(k.label, style: TextStyle(color: z.textMuted, fontSize: 12)),
                  const SizedBox(height: 3),
                  Text('${k.value}${k.suffix}', style: heading(20, color: z.text)),
                ]),
            ]),
          ),
          const SizedBox(height: 22),
        ],
        if (r.status == 'Pending' || r.status == 'Generating')
          const LoadingBox(label: 'Report is generating...', height: 120)
        else if (r.status == 'Failed')
          ErrorBanner(r.errorMessage ?? 'Report generation failed.')
        else if (_contentLoading)
          const LoadingBox(label: 'Loading report content...', height: 160)
        else if (_contentError != null)
          ErrorBanner(_contentError!, onRetry: () => _select(r))
        else ...[
          Text('AI insights & recommendations', style: heading(18, color: z.text)),
          const SizedBox(height: 10),
          if (_aiText != null && _aiText!.isNotEmpty)
            MarkdownRenderer(_aiText!)
          else if (isJson && _rawBody != null)
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
              child: SelectableText(_rawBody!, style: TextStyle(color: z.textSecondary, fontSize: 12, fontFamily: 'monospace')),
            )
          else
            Text('Generated without AI narrative. Open HTML or PDF to inspect full dataset statistics.', style: TextStyle(color: z.textMuted, fontSize: 13.5)),
        ],
      ]),
    );
  }
}
