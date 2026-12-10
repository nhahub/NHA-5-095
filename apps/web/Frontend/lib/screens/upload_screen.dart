import 'dart:typed_data';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/dataset_inspector.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

const _defaultMaxUploadBytes = 100 * 1024 * 1024;
const _allowedExtensions = {'csv', 'xlsx', 'xls'};

class _PickedFile {
  _PickedFile(this.name, this.bytes);
  final String name;
  final Uint8List bytes;
  int? _tooBig;

  int get size => _tooBig ?? bytes.length;
  String get ext => name.contains('.') ? name.split('.').last.toLowerCase() : '';

  String? problem(int maxBytes) {
    if (!_allowedExtensions.contains(ext)) {
      return 'Unsupported format (.$ext). Upload a CSV, XLSX, or XLS file.';
    }
    if (size == 0) return 'The selected file is empty.';
    if (size > maxBytes) return 'File exceeds the ${maxBytes ~/ (1024 * 1024)} MB upload limit.';
    return null;
  }
}

class UploadScreen extends StatefulWidget {
  const UploadScreen({super.key});

  @override
  State<UploadScreen> createState() => _UploadScreenState();
}

class _UploadScreenState extends State<UploadScreen> {
  final List<_PickedFile> _files = [];
  final _nameCtrl = TextEditingController();
  final _descCtrl = TextEditingController();
  final _searchCtrl = TextEditingController();
  bool _dragging = false;
  bool _uploading = false;
  String? _error;
  String _statusFilter = 'All';
  String _sortBy = 'Recent';

  @override
  void dispose() {
    _nameCtrl.dispose();
    _descCtrl.dispose();
    _searchCtrl.dispose();
    super.dispose();
  }

  int _maxUploadBytes(AppState s) => s.capabilities?.maxUploadBytes ?? _defaultMaxUploadBytes;

  _PickedFile? _firstValid(AppState s) {
    final maxBytes = _maxUploadBytes(s);
    return _files.where((f) => f.problem(maxBytes) == null).firstOrNull;
  }

  void _add(Iterable<_PickedFile> items) {
    setState(() {
      _error = null;
      for (final i in items) {
        _files.removeWhere((x) => x.name == i.name);
        _files.add(i);
      }
      if (_nameCtrl.text.trim().isEmpty && _files.isNotEmpty) {
        final raw = _files.first.name;
        _nameCtrl.text = raw.contains('.') ? raw.substring(0, raw.lastIndexOf('.')) : raw;
      }
    });
  }

  Future<void> _addDropped(List<DropItem> items, int maxBytes) async {
    final picked = <_PickedFile>[];
    for (final f in items) {
      final length = await f.length();
      picked.add(length > maxBytes ? (_PickedFile(f.name, Uint8List(0)).._tooBig = length) : _PickedFile(f.name, await f.readAsBytes()));
    }
    if (mounted) _add(picked);
  }

  Future<void> _browse() async {
    final r = await FilePicker.pickFiles(
      dialogTitle: 'Select a dataset (CSV, XLSX, XLS)',
      type: FileType.custom,
      allowedExtensions: const ['csv', 'xlsx', 'xls'],
      allowMultiple: true,
      withData: true,
      lockParentWindow: true,
    );
    if (r == null) return;
    _add(r.files.where((f) => f.bytes != null).map((f) => _PickedFile(f.name, f.bytes!)));
  }

  Future<void> _upload() async {
    final s = context.read<AppState>();
    final f = _firstValid(s);
    if (f == null) return;
    final customName = _nameCtrl.text.trim();
    final fallbackName = f.name.contains('.') ? f.name.substring(0, f.name.lastIndexOf('.')) : f.name;
    final desc = _descCtrl.text.trim();
    setState(() {
      _uploading = true;
      _error = null;
    });
    try {
      final d = await s.api.uploadDataset(
        bytes: f.bytes,
        fileName: f.name,
        name: customName.isEmpty ? fallbackName : customName,
        description: desc.isEmpty ? null : desc,
      );
      s.selectDataset(d);
      s.refreshWorkspace();
      if (!mounted) return;
      if (d.status == 'Failed') {
        toast(context, d.errorMessage ?? 'Uploaded, but automatic profiling failed.', error: true);
      } else {
        toast(context, 'Uploaded and profiled "${d.name}".');
      }
      s.go(AppRoute.profile);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  List<Dataset> _filteredDatasets(AppState s) {
    final q = _searchCtrl.text.trim().toLowerCase();
    final list = s.datasets.where((d) {
      if (_statusFilter != 'All' && d.status != _statusFilter) return false;
      if (q.isNotEmpty) {
        final matchName = d.name.toLowerCase().contains(q) || d.originalFileName.toLowerCase().contains(q);
        final matchDesc = stripModuleTag(d.description).toLowerCase().contains(q);
        if (!matchName && !matchDesc) return false;
      }
      return true;
    }).toList();

    switch (_sortBy) {
      case 'Rows':
        list.sort((a, b) => (b.rowCount ?? 0).compareTo(a.rowCount ?? 0));
        break;
      case 'Quality':
        list.sort((a, b) => (b.qualityScore ?? -1).compareTo(a.qualityScore ?? -1));
        break;
      case 'Name':
        list.sort((a, b) => a.name.toLowerCase().compareTo(b.name.toLowerCase()));
        break;
      default:
        list.sort((a, b) => (b.lastActivity ?? DateTime(0)).compareTo(a.lastActivity ?? DateTime(0)));
    }
    return list;
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final valid = _firstValid(s);
    return AppShell(
      breadcrumb: 'Workspace',
      title: 'Datasets',
      actions: [
        ZButton(
          label: 'Refresh',
          icon: Icons.refresh_rounded,
          style: ZButtonStyle.secondary,
          onPressed: s.refreshDatasets,
        ),
      ],
      mobile: MobileChrome(
        title: 'Datasets',
        leading: MobileLeading.back,
        onLeading: () => s.go(AppRoute.home),
        body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _uploadCard(context, s),
          const SizedBox(height: 20),
          _libraryCard(context, s),
        ]),
        bottomBar: valid == null && !_uploading
            ? null
            : MobileButton(
                label: _uploading ? 'Uploading & profiling...' : 'Upload & profile dataset',
                loading: _uploading,
                onPressed: valid == null ? null : _upload,
              ),
      ),
      child: PageBody(children: [
        LayoutBuilder(builder: (context, c) {
          final upload = _uploadCard(context, s);
          final aside = _aside(context, s);
          if (c.maxWidth < 960) {
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [upload, const SizedBox(height: 18), aside]);
          }
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 2, child: upload),
            const SizedBox(width: 20),
            SizedBox(width: 340, child: aside),
          ]);
        }),
        _libraryCard(context, s),
      ]),
    );
  }

  Widget _uploadCard(BuildContext context, AppState s) {
    final z = context.z;
    final maxBytes = _maxUploadBytes(s);
    final valid = _firstValid(s);
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SectionHeader(
          'Upload structured data',
          subtitle: 'CSV, XLSX, or XLS up to ${maxBytes ~/ (1024 * 1024)} MB · Automatic schema & quality profiling',
        ),
        const SizedBox(height: 16),
        DropTarget(
          onDragEntered: (_) => setState(() => _dragging = true),
          onDragExited: (_) => setState(() => _dragging = false),
          onDragDone: (d) {
            setState(() => _dragging = false);
            _addDropped(d.files, maxBytes);
          },
          child: InkWell(
            onTap: _uploading ? null : _browse,
            borderRadius: BorderRadius.circular(ZRadii.lg),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 140),
              padding: const EdgeInsets.symmetric(vertical: 34, horizontal: 20),
              decoration: BoxDecoration(
                color: _dragging ? z.brandSoft : z.surface2,
                borderRadius: BorderRadius.circular(ZRadii.lg),
                border: Border.all(
                  color: _dragging ? z.brand : z.inputBorder,
                  width: _dragging ? 2 : 1.2,
                ),
              ),
              child: Column(children: [
                Container(
                  width: 52,
                  height: 52,
                  decoration: BoxDecoration(color: z.brandSoft, borderRadius: BorderRadius.circular(ZRadii.lg)),
                  child: Icon(Icons.cloud_upload_outlined, color: z.brand, size: 26),
                ),
                const SizedBox(height: 14),
                Text(
                  _dragging ? 'Drop files to stage for upload' : 'Drop CSV or Excel files here, or click to browse',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: z.text, fontSize: 15, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 6),
                Text(
                  'Stored privately in Amazon S3 with schema profiling, outlier scans, and cleaning versioning.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: z.textMuted, fontSize: 13),
                ),
                const SizedBox(height: 14),
                ZButton(
                  label: 'Browse files',
                  icon: Icons.folder_open_outlined,
                  style: ZButtonStyle.outline,
                  onPressed: _uploading ? null : _browse,
                ),
              ]),
            ),
          ),
        ),
        if (_files.isNotEmpty) ...[
          const SizedBox(height: 16),
          for (final f in _files) _fileRow(context, f, maxBytes),
          const SizedBox(height: 14),
          LayoutBuilder(builder: (context, c) {
            final nameField = ZTextField(
              label: 'Dataset display name',
              hint: 'e.g., Clinical Trial Cohort Q4',
              controller: _nameCtrl,
              enabled: !_uploading,
            );
            final descField = ZTextField(
              label: 'Description (optional)',
              hint: 'Brief notes on source or target objective',
              controller: _descCtrl,
              enabled: !_uploading,
            );
            if (c.maxWidth < 620) {
              return Column(children: [nameField, const SizedBox(height: 12), descField]);
            }
            return Row(children: [
              Expanded(child: nameField),
              const SizedBox(width: 12),
              Expanded(child: descField),
            ]);
          }),
        ],
        if (_error != null) ...[
          const SizedBox(height: 14),
          ErrorBanner(_error!),
        ],
        const SizedBox(height: 18),
        Wrap(alignment: WrapAlignment.end, spacing: 10, runSpacing: 8, children: [
          if (_files.isNotEmpty)
            ZButton(
              label: 'Clear',
              style: ZButtonStyle.secondary,
              onPressed: _uploading ? null : () => setState(() {
                _files.clear();
                _nameCtrl.clear();
                _descCtrl.clear();
              }),
            ),
          ZButton(
            label: _uploading ? 'Uploading & profiling...' : 'Upload & profile dataset',
            icon: Icons.check_circle_outline_rounded,
            loading: _uploading,
            onPressed: valid == null ? null : _upload,
          ),
        ]),
      ]),
    );
  }

  Widget _fileRow(BuildContext context, _PickedFile f, int maxBytes) {
    final z = context.z;
    final prob = f.problem(maxBytes);
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: prob == null ? z.surface2 : z.errorBg,
        borderRadius: BorderRadius.circular(ZRadii.md),
        border: Border.all(color: prob == null ? z.border : z.errorFg.withValues(alpha: 0.4)),
      ),
      child: Row(children: [
        Icon(prob == null ? Icons.insert_drive_file_outlined : Icons.error_outline_rounded, size: 18, color: prob == null ? z.brand : z.errorFg),
        const SizedBox(width: 10),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(f.name, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
            Text(
              prob ?? '${fmtBytes(f.size)} · Ready to upload',
              style: TextStyle(color: prob == null ? z.textMuted : z.errorFg, fontSize: 12),
            ),
          ]),
        ),
        IconButton(
          tooltip: 'Remove file',
          onPressed: _uploading ? null : () => setState(() => _files.remove(f)),
          icon: Icon(Icons.close_rounded, size: 18, color: z.textMuted),
        ),
      ]),
    );
  }

  Widget _aside(BuildContext context, AppState s) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('WHAT HAPPENS NEXT', style: TextStyle(color: z.textMuted, fontSize: 11.5, fontWeight: FontWeight.w700, letterSpacing: 0.6)),
        const SizedBox(height: 14),
        const _UploadStep(num: '1', title: 'Deterministic profiling', body: 'Column types, semantic roles, uniqueness, missing rates, and duplicates are computed cleanly.'),
        const SizedBox(height: 12),
        const _UploadStep(num: '2', title: 'Quality & outlier checks', body: 'Approve or customize cleaning steps before exploring distributions and correlations.'),
        const SizedBox(height: 12),
        const _UploadStep(num: '3', title: 'Copilot & AutoML', body: 'Ask grounded questions or train classification, regression, and clustering models.'),
        const SizedBox(height: 14),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md)),
          child: Text(
            'Security: Files are scoped strictly to your account with server-side validation and never shared publicly.',
            style: TextStyle(color: z.textMuted, fontSize: 12, height: 1.45),
          ),
        ),
      ]),
    );
  }

  Widget _libraryCard(BuildContext context, AppState s) {
    final z = context.z;
    final list = _filteredDatasets(s);
    return ZCard(
      padding: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 14),
          child: Wrap(
            spacing: 12,
            runSpacing: 12,
            crossAxisAlignment: WrapCrossAlignment.center,
            alignment: WrapAlignment.spaceBetween,
            children: [
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Workspace datasets', style: heading(18, color: z.text)),
                Text('${s.datasets.length} total · ${list.length} shown', style: TextStyle(color: z.textMuted, fontSize: 12.5)),
              ]),
              Wrap(spacing: 10, runSpacing: 10, children: [
                SizedBox(
                  width: 220,
                  child: ZTextField(
                    hint: 'Search name or description...',
                    controller: _searchCtrl,
                    prefixIcon: Icons.search_rounded,
                    height: 38,
                    onChanged: (_) => setState(() {}),
                  ),
                ),
                ZSelect<String>(
                  value: _statusFilter,
                  items: const ['All', 'Analyzed', 'Ready', 'Profiling', 'Failed'],
                  onChanged: (v) => setState(() => _statusFilter = v),
                  height: 38,
                ),
                ZSelect<String>(
                  value: _sortBy,
                  items: const ['Recent', 'Rows', 'Quality', 'Name'],
                  onChanged: (v) => setState(() => _sortBy = v),
                  height: 38,
                ),
              ]),
            ],
          ),
        ),
        if (s.datasetsLoading && s.datasets.isEmpty)
          const LoadingBox(label: 'Loading workspace datasets...', height: 160)
        else if (list.isEmpty)
          const EmptyState(
            icon: Icons.search_off_rounded,
            title: 'No matching datasets',
            message: 'Try clearing your search filter or upload a new CSV or Excel file above.',
          )
        else
          ZTable(
            minWidth: 740,
            columns: const ['Dataset', 'Format', 'Size', 'Dimensions', 'Quality', 'Status', 'Actions'],
            numericColumns: const {4},
            rows: [
              for (final d in list)
                [
                  Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      if (d.id == s.currentDatasetId)
                        Padding(padding: const EdgeInsets.only(right: 6), child: Icon(Icons.check_circle_rounded, size: 14, color: z.brand)),
                      Flexible(child: Text(d.name, overflow: TextOverflow.ellipsis, style: cellText(context, strong: true))),
                    ]),
                    Text(
                      stripModuleTag(d.description).isEmpty ? d.originalFileName : stripModuleTag(d.description),
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(color: z.textMuted, fontSize: 12),
                    ),
                  ]),
                  Tag(d.fileFormat.toUpperCase()),
                  Text(fmtBytes(d.fileSizeBytes), style: cellText(context)),
                  Text('${fmtInt(d.rowCount)} × ${fmtInt(d.columnCount)}', style: cellText(context)),
                  Text(d.qualityScore != null ? '${d.qualityScore!.toStringAsFixed(0)}%' : '—', style: cellText(context)),
                  Pill(s.sessionStatus(d).label, tone: toneFrom(s.sessionStatus(d).tone)),
                  Wrap(spacing: 6, children: [
                    ZLink('Profile', onTap: () => s.openDataset(d.id, goTo: AppRoute.profile)),
                    ZLink('Analyze', onTap: () => s.openDataset(d.id, goTo: AppRoute.dashboard)),
                  ]),
                ],
            ],
            onRowTap: (i) => s.openDataset(list[i].id, goTo: AppRoute.profile),
          ),
      ]),
    );
  }
}

class _UploadStep extends StatelessWidget {
  const _UploadStep({required this.num, required this.title, required this.body});
  final String num;
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Container(
        width: 24,
        height: 24,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: z.brandSoft, borderRadius: BorderRadius.circular(ZRadii.full)),
        child: Text(num, style: TextStyle(color: z.brand, fontSize: 12, fontWeight: FontWeight.w700)),
      ),
      const SizedBox(width: 10),
      Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
          const SizedBox(height: 2),
          Text(body, style: TextStyle(color: z.textMuted, fontSize: 12.5, height: 1.4)),
        ]),
      ),
    ]);
  }
}
