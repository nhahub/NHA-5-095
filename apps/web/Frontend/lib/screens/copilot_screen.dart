import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/dataset_inspector.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/common.dart';
import '../widgets/markdown_renderer.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

/// Marker separating user prompt text from appended calculated analytics context.
const _ctxMarker = '\n\n---\n[PipeMind calculated results]\n';

String cleanAiText(String s) => s.trim();

String _visible(String content) {
  final i = content.indexOf(_ctxMarker);
  return i < 0 ? content : content.substring(0, i);
}

/// Backward-compatible alias backed by the full GFM + Math + CodeBlock renderer.
class RichAnswer extends StatelessWidget {
  const RichAnswer(this.text, {super.key, this.color});
  final String text;
  final Color? color;

  @override
  Widget build(BuildContext context) => MarkdownRenderer(text, textColor: color);
}

class CopilotScreen extends StatefulWidget {
  const CopilotScreen({super.key});

  @override
  State<CopilotScreen> createState() => _CopilotScreenState();
}

class _CopilotScreenState extends State<CopilotScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();

  List<Conversation> _conversations = [];
  bool _loadingList = true;
  Conversation? _active;
  List<ChatMessage> _messages = [];
  bool _loadingMessages = false;
  bool _sending = false;
  String _streamingContent = '';
  String? _lastFailedPrompt;
  String? _error;
  bool _userScrolledUp = false;
  StreamSubscription<CopilotStreamEvent>? _streamSub;
  DatasetInsights? _insights;

  @override
  void initState() {
    super.initState();
    final s = context.read<AppState>();
    if (s.copilotDraft != null) {
      _input.text = s.copilotDraft!;
      s.copilotDraft = null;
    }
    _scroll.addListener(_onScroll);
    _loadConversations(selectFirst: true);
    _loadInsights();
  }

  void _onScroll() {
    if (!_scroll.hasClients) return;
    final distFromBottom = _scroll.position.maxScrollExtent - _scroll.position.pixels;
    final up = distFromBottom > 80;
    if (up != _userScrolledUp && mounted) {
      setState(() => _userScrolledUp = up);
    }
  }

  @override
  void dispose() {
    _streamSub?.cancel();
    _scroll.removeListener(_onScroll);
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _loadConversations({bool selectFirst = false}) async {
    final s = context.read<AppState>();
    setState(() => _loadingList = true);
    try {
      final r = await s.api.listConversations(pageSize: 100);
      _conversations = r.items.where((c) => c.isActive).toList()
        ..sort((a, b) => (b.lastActivity ?? DateTime(0)).compareTo(a.lastActivity ?? DateTime(0)));
      if (selectFirst && _active == null && _conversations.isNotEmpty && _input.text.isEmpty) {
        await _open(_conversations.first);
      }
    } on ApiException catch (e) {
      _error = e.message;
    } finally {
      if (mounted) setState(() => _loadingList = false);
    }
  }

  Future<void> _loadInsights() async {
    final s = context.read<AppState>();
    final id = s.currentDatasetId;
    if (id == null) return;
    try {
      final r = await s.api.insights(id);
      if (mounted) setState(() => _insights = r);
    } on ApiException {
      // Insights panel handles missing data gracefully.
    }
  }

  Future<void> _open(Conversation c) async {
    final s = context.read<AppState>();
    await _streamSub?.cancel();
    setState(() {
      _active = c;
      _loadingMessages = true;
      _sending = false;
      _streamingContent = '';
      _error = null;
      _messages = [];
      _userScrolledUp = false;
    });
    try {
      final fresh = await s.api.getConversation(c.id);
      final msgs = await s.api.messages(c.id);
      if (!mounted || _active?.id != c.id) return;
      setState(() {
        _active = fresh;
        _messages = msgs..sort((a, b) => (a.createdAt ?? DateTime(0)).compareTo(b.createdAt ?? DateTime(0)));
      });
      if (fresh.datasetId != null && fresh.datasetId != s.currentDatasetId) {
        s.openDataset(fresh.datasetId!).then((_) => _loadInsights()).catchError((_) => s.currentDataset!);
      }
      _toBottom(force: true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loadingMessages = false);
    }
  }

  void _newConversation() {
    _streamSub?.cancel();
    setState(() {
      _active = null;
      _messages = [];
      _streamingContent = '';
      _sending = false;
      _error = null;
      _userScrolledUp = false;
    });
  }

  void _toBottom({bool force = false}) {
    if (_userScrolledUp && !force) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOut,
        );
      }
    });
  }

  void _stopStreaming() {
    _streamSub?.cancel();
    _streamSub = null;
    if (!mounted) return;
    setState(() {
      if (_streamingContent.trim().isNotEmpty) {
        _messages = [
          ..._messages,
          ChatMessage(
            id: 'partial-${DateTime.now().microsecondsSinceEpoch}',
            role: 'Assistant',
            content: '${_streamingContent.trim()}\n\n*(Generation stopped)*',
            createdAt: DateTime.now(),
          ),
        ];
      }
      _streamingContent = '';
      _sending = false;
    });
  }

  String _withContext(AppState s, String question) {
    final id = s.currentDatasetId;
    final dash = id == null ? null : s.dashboards[id];
    if (dash == null || !s.pref('shareKpis', true)) return question;
    return '$question$_ctxMarker${dash.context}';
  }

  Future<void> _send([String? preset]) async {
    final s = context.read<AppState>();
    final text = (preset ?? _input.text).trim();
    if (text.isEmpty || _sending) return;
    setState(() {
      _sending = true;
      _streamingContent = '';
      _error = null;
      _lastFailedPrompt = null;
      _userScrolledUp = false;
    });
    try {
      var conv = _active;
      if (conv == null) {
        final title = text.length > 60 ? '${text.substring(0, 57)}…' : text;
        conv = await s.api.createConversation(title: title, datasetId: s.currentDatasetId);
        if (!mounted) return;
        _active = conv;
        _conversations.insert(0, conv);
      }
      final local = ChatMessage(
        id: 'local-${DateTime.now().microsecondsSinceEpoch}',
        role: 'User',
        content: text,
        createdAt: DateTime.now(),
      );
      setState(() {
        _messages = [..._messages, local];
        if (preset == null) _input.clear();
      });
      _toBottom(force: true);

      final content = _withContext(s, text);
      await _sendStreamingOrFallback(s, conv.id, content);
      _toBottom();
      _loadConversations();
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _lastFailedPrompt = text;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _sending = false;
          _streamingContent = '';
        });
      }
    }
  }

  Future<void> _sendStreamingOrFallback(AppState s, String conversationId, String content) async {
    var receivedAny = false;
    ChatMessage? completedMsg;
    final completer = Completer<void>();

    _streamSub = s.api.streamMessage(conversationId, content).listen(
      (evt) {
        if (!mounted) return;
        if (evt.delta != null && evt.delta!.isNotEmpty) {
          receivedAny = true;
          setState(() => _streamingContent += evt.delta!);
          _toBottom();
        }
        if (evt.done) {
          completedMsg = evt.message;
        }
      },
      onError: (Object err) async {
        if (!receivedAny) {
          // Graceful fallback to non-streaming /messages endpoint (e.g. mock clients or older servers)
          try {
            final reply = await s.api.sendMessage(conversationId, content);
            completedMsg = reply;
            if (!completer.isCompleted) completer.complete();
          } catch (fallbackErr) {
            if (!completer.isCompleted) completer.completeError(fallbackErr);
          }
        } else {
          if (!completer.isCompleted) completer.completeError(err);
        }
      },
      onDone: () {
        if (!completer.isCompleted) completer.complete();
      },
      cancelOnError: true,
    );

    await completer.future;
    _streamSub = null;
    if (!mounted) return;
    if (completedMsg != null) {
      setState(() {
        _messages = [..._messages, completedMsg!];
        _streamingContent = '';
      });
    } else if (_streamingContent.trim().isNotEmpty) {
      setState(() {
        _messages = [
          ..._messages,
          ChatMessage(
            id: 'stream-${DateTime.now().microsecondsSinceEpoch}',
            role: 'Assistant',
            content: _streamingContent.trim(),
            createdAt: DateTime.now(),
          ),
        ];
        _streamingContent = '';
      });
    }
  }

  Future<void> _rename(Conversation c) async {
    final s = context.read<AppState>();
    final z = context.z;
    final ctrl = TextEditingController(text: c.title);
    String? title;
    try {
      title = await showDialog<String>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Rename conversation', style: heading(20, color: z.text)),
          content: SizedBox(width: 400, child: ZTextField(controller: ctrl, autofocus: true, onSubmitted: (v) => Navigator.pop(ctx, v))),
          actions: [
            ZButton(label: 'Cancel', style: ZButtonStyle.secondary, height: 40, onPressed: () => Navigator.pop(ctx)),
            ZButton(label: 'Save', height: 40, onPressed: () => Navigator.pop(ctx, ctrl.text)),
          ],
        ),
      );
    } finally {
      ctrl.dispose();
    }
    if (title == null || title.trim().isEmpty) return;
    try {
      await s.api.renameConversation(c.id, title.trim());
      await _loadConversations();
      if (mounted && _active?.id == c.id) {
        setState(() => _active = _conversations.firstWhere((x) => x.id == c.id, orElse: () => c));
      }
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    }
  }

  Future<void> _delete(Conversation c) async {
    final s = context.read<AppState>();
    final ok = await confirm(
      context,
      title: 'Delete conversation?',
      message: '“${c.title}” will be removed from your conversation history.',
      confirmLabel: 'Delete',
      danger: true,
    );
    if (!ok) return;
    try {
      await s.api.deleteConversation(c.id);
      if (_active?.id == c.id) _newConversation();
      await _loadConversations();
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    }
  }

  Future<void> _exportConversation() async {
    final s = context.read<AppState>();
    final b = StringBuffer('# ${_active?.title ?? 'Copilot conversation'}\n\n');
    b.writeln('Dataset: ${s.currentDataset?.originalFileName ?? '—'}  ');
    b.writeln('Exported: ${fmtDateTime(DateTime.now())}\n');
    for (final m in _messages) {
      b.writeln('**${m.isUser ? (s.user?.displayName ?? 'You') : 'PipeMind Copilot'}** · ${fmtDateTime(m.createdAt)}\n');
      b.writeln('${_visible(m.content)}\n');
    }
    await saveBytes(
      context,
      Uint8List.fromList(utf8.encode(b.toString())),
      '${(_active?.title ?? 'conversation').replaceAll(RegExp(r'[^\w\- ]'), '').trim()}.md',
      extensions: ['md'],
    );
  }

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return AppShell(
      breadcrumb: 'Workspace / AI Copilot',
      title: 'AI Copilot',
      scroll: false,
      actions: [
        const DatasetPicker(),
        const Pill('Streaming Markdown', tone: Tone.info),
      ],
      mobile: MobileChrome(
        title: 'AI Copilot',
        subtitle: _active?.title ?? context.watch<AppState>().currentDataset?.originalFileName ?? 'No dataset selected',
        actions: [
          MobileIconButton(icon: Icons.forum_outlined, label: 'Conversations', onPressed: () => _conversationsSheet(context)),
          PopupMenuButton<String>(
            tooltip: 'Conversation options',
            onSelected: (v) {
              switch (v) {
                case 'new':
                  _newConversation();
                case 'rename':
                  if (_active != null) _rename(_active!);
                case 'delete':
                  if (_active != null) _delete(_active!);
                case 'export':
                  if (_messages.isNotEmpty) _exportConversation();
              }
            },
            itemBuilder: (_) => [
              PopupMenuItem(value: 'new', child: Text('New conversation', style: TextStyle(color: z.text))),
              if (_active != null) PopupMenuItem(value: 'rename', child: Text('Rename', style: TextStyle(color: z.text))),
              if (_messages.isNotEmpty) PopupMenuItem(value: 'export', child: Text('Export Markdown', style: TextStyle(color: z.text))),
              if (_active != null) PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: z.errorFg))),
            ],
            child: const IgnorePointer(child: MobileIconButton(icon: Icons.more_horiz_rounded, label: 'Options', onPressed: _noop)),
          ),
        ],
        below: _mobileContextBar(context),
        body: _conversation(context),
        scroll: false,
        tabBar: true,
      ),
      child: LayoutBuilder(builder: (context, c) {
        final wide = c.maxWidth >= 1060;
        return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SizedBox(width: wide ? 260 : 220, child: _conversationList(context)),
          Expanded(child: _conversation(context)),
          if (wide) SizedBox(width: 300, child: _contextPanel(context)),
        ]);
      }),
    );
  }

  Widget _conversationList(BuildContext context) {
    final z = context.z;
    return Container(
      decoration: BoxDecoration(color: z.surface, border: Border(right: BorderSide(color: z.border))),
      padding: const EdgeInsets.all(14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        ZButton(label: 'New conversation', icon: Icons.add_rounded, style: ZButtonStyle.outline, height: 40, onPressed: _newConversation),
        const SizedBox(height: 12),
        if (_loadingList && _conversations.isEmpty) const LinearProgressIndicator(minHeight: 2),
        Expanded(
          child: ListView.builder(
            itemCount: _conversations.isEmpty && !_loadingList ? 1 : _conversations.length,
            itemBuilder: (_, i) {
              if (_conversations.isEmpty) {
                return Padding(padding: const EdgeInsets.all(8), child: Text('No conversations yet.', style: TextStyle(color: z.textMuted, fontSize: 13)));
              }
              return _conversationTile(context, _conversations[i]);
            },
          ),
        ),
      ]),
    );
  }

  Widget _conversationTile(BuildContext context, Conversation c) {
    final z = context.z;
    final s = context.read<AppState>();
    final active = _active?.id == c.id;
    final ds = c.datasetId == null ? null : s.datasets.where((d) => d.id == c.datasetId).firstOrNull;
    return Padding(
      padding: const EdgeInsets.only(bottom: 3),
      child: Material(
        color: active ? z.brandSoft : Colors.transparent,
        borderRadius: BorderRadius.circular(ZRadii.sm),
        child: InkWell(
          borderRadius: BorderRadius.circular(ZRadii.sm),
          onTap: () => _open(c),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(10, 8, 2, 8),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(c.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: active ? FontWeight.w600 : FontWeight.w500)),
                  const SizedBox(height: 2),
                  Text(
                    '${ds?.originalFileName ?? 'General'} · ${fmtRelative(c.lastActivity).toLowerCase()}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: z.textMuted, fontSize: 11.5),
                  ),
                ]),
              ),
              PopupMenuButton<String>(
                tooltip: 'Conversation options',
                icon: Icon(Icons.more_horiz, size: 16, color: z.textMuted),
                onSelected: (v) => v == 'rename' ? _rename(c) : _delete(c),
                itemBuilder: (_) => [
                  PopupMenuItem(value: 'rename', child: Text('Rename', style: TextStyle(color: z.text))),
                  PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: z.errorFg))),
                ],
              ),
            ]),
          ),
        ),
      ),
    );
  }

  List<String> _suggestionsFor(AppState s) {
    final p = s.currentDataset?.profile;
    if (p != null) return DatasetInspector(p).suggestedCopilotPrompts(s.currentDataset);
    return const [
      'Summarize the structure and key statistics of my dataset',
      'What data quality issues should be cleaned first?',
      'Which analytical operations or ML tasks fit this data?',
    ];
  }

  Widget _conversation(BuildContext context) {
    final z = context.z;
    final s = context.watch<AppState>();
    final suggestions = _suggestionsFor(s);
    final mobile = isMobileLayout(context);
    final side = mobile ? 16.0 : 28.0;
    final chips = [
      for (final q in suggestions)
        ActionChip(
          label: Text(q, style: TextStyle(color: z.textSecondary, fontSize: 12.5)),
          backgroundColor: z.surface2,
          side: BorderSide(color: z.border),
          onPressed: _sending ? null : () => _send(q),
        ),
    ];

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Expanded(
        child: Stack(children: [
          _loadingMessages
              ? const LoadingBox(label: 'Loading conversation…')
              : ListView(
                  controller: _scroll,
                  padding: EdgeInsets.fromLTRB(side, mobile ? 12 : 20, side, 16),
                  children: [
                    if (_messages.isEmpty && !_sending)
                      EmptyState(
                        icon: Icons.auto_awesome_outlined,
                        title: 'Ask PipeMind Copilot',
                        message: s.currentDataset == null
                            ? 'Select a dataset to ground answers in verified statistics, profiles, and computed metrics.'
                            : 'Grounded in ${s.currentDataset!.originalFileName} (${fmtInt(s.currentDataset!.rowCount)} rows).',
                      ),
                    for (final m in _messages) _bubble(context, m),
                    if (_sending && _streamingContent.isNotEmpty) _streamingBubble(context, _streamingContent),
                    if (_sending && _streamingContent.isEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Row(children: [
                          const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                          const SizedBox(width: 10),
                          Text('Copilot is generating…', style: TextStyle(color: z.textMuted, fontSize: 13)),
                        ]),
                      ),
                    if (_error != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: ErrorBanner(
                          _error!,
                          onRetry: _lastFailedPrompt == null ? null : () => _send(_lastFailedPrompt),
                        ),
                      ),
                  ],
                ),
          if (_userScrolledUp)
            Positioned(
              bottom: 12,
              right: side,
              child: FloatingActionButton.small(
                heroTag: 'copilot_scroll_bottom',
                onPressed: () => _toBottom(force: true),
                tooltip: 'Scroll to latest',
                child: const Icon(Icons.arrow_downward_rounded, size: 18),
              ),
            ),
        ]),
      ),
      Container(
        padding: EdgeInsets.fromLTRB(side, 10, side, mobile ? 10 : 16),
        decoration: BoxDecoration(color: z.surface, border: Border(top: BorderSide(color: z.border))),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (_messages.isEmpty) ...[
            if (mobile)
              SizedBox(
                height: 38,
                child: ListView.separated(scrollDirection: Axis.horizontal, itemCount: chips.length, separatorBuilder: (_, _) => const SizedBox(width: 8), itemBuilder: (_, i) => chips[i]),
              )
            else
              Wrap(spacing: 8, runSpacing: 8, children: chips),
            const SizedBox(height: 10),
          ],
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Expanded(
              child: Focus(
                onKeyEvent: (node, event) {
                  if (!mobile &&
                      event is KeyDownEvent &&
                      event.logicalKey == LogicalKeyboardKey.enter &&
                      !HardwareKeyboard.instance.isShiftPressed) {
                    if (!_sending && _input.text.trim().isNotEmpty) {
                      _send();
                      return KeyEventResult.handled;
                    }
                  }
                  return KeyEventResult.ignored;
                },
                child: ZTextField(
                  controller: _input,
                  hint: s.currentDataset == null
                      ? 'Ask a data science question… (Shift+Enter for newline)'
                      : 'Ask about ${s.currentDataset!.originalFileName}…',
                  minLines: 1,
                  maxLines: 5,
                  keyboardType: TextInputType.multiline,
                  enabled: !_sending,
                ),
              ),
            ),
            const SizedBox(width: 10),
            if (_sending)
              Tooltip(
                message: 'Stop generating',
                child: Material(
                  color: z.errorBg,
                  borderRadius: BorderRadius.circular(ZRadii.md),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(ZRadii.md),
                    onTap: _stopStreaming,
                    child: SizedBox(width: 44, height: 44, child: Icon(Icons.stop_rounded, color: z.errorFg, size: 22)),
                  ),
                ),
              )
            else
              Tooltip(
                message: 'Send message',
                child: Material(
                  color: z.brand,
                  borderRadius: BorderRadius.circular(ZRadii.md),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(ZRadii.md),
                    onTap: _sending ? null : _send,
                    child: SizedBox(width: 44, height: 44, child: Icon(Icons.send_rounded, color: z.onBrand, size: 20)),
                  ),
                ),
              ),
          ]),
          if (!mobile) ...[
            const SizedBox(height: 8),
            Text(
              'Grounded in calculated statistics and dataset profiles. Code blocks are read-only.',
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: z.textMuted, fontSize: 12),
            ),
          ],
        ]),
      ),
    ]);
  }

  Widget _streamingBubble(BuildContext context, String partialMarkdown) {
    final z = context.z;
    return Container(
      margin: EdgeInsets.only(bottom: 16, right: isMobileLayout(context) ? 0 : 64),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(
          width: 32,
          height: 32,
          decoration: BoxDecoration(color: z.brand, borderRadius: BorderRadius.circular(ZRadii.sm)),
          child: Icon(Icons.auto_awesome, size: 16, color: z.onBrand),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(color: z.surface, borderRadius: BorderRadius.circular(ZRadii.lg), border: Border.all(color: z.brand.withValues(alpha: 0.5))),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              MarkdownRenderer(partialMarkdown),
              const SizedBox(height: 8),
              Row(children: [
                const SizedBox(width: 12, height: 12, child: CircularProgressIndicator(strokeWidth: 1.8)),
                const SizedBox(width: 8),
                Text('Streaming response…', style: TextStyle(color: z.textMuted, fontSize: 11.5)),
              ]),
            ]),
          ),
        ),
      ]),
    );
  }

  Widget _bubble(BuildContext context, ChatMessage m) {
    final z = context.z;
    final s = context.read<AppState>();
    final text = _visible(m.content);
    if (m.isUser) {
      return Align(
        alignment: Alignment.centerRight,
        child: Container(
          constraints: const BoxConstraints(maxWidth: 560),
          margin: EdgeInsets.only(bottom: 14, left: isMobileLayout(context) ? 36 : 72),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 11),
          decoration: BoxDecoration(
            color: z.brand,
            borderRadius: BorderRadius.circular(ZRadii.lg).copyWith(bottomRight: const Radius.circular(4)),
          ),
          child: SelectableText(text, style: TextStyle(color: z.onBrand, fontSize: 14, height: 1.45)),
        ),
      );
    }

    return Container(
      margin: EdgeInsets.only(bottom: 16, right: isMobileLayout(context) ? 0 : 64),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(
          width: 32,
          height: 32,
          decoration: BoxDecoration(color: z.brandSoft, borderRadius: BorderRadius.circular(ZRadii.sm)),
          child: Icon(Icons.auto_awesome, size: 16, color: z.brand),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(color: z.surface, borderRadius: BorderRadius.circular(ZRadii.lg), border: Border.all(color: z.border)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              MarkdownRenderer(text),
              const SizedBox(height: 10),
              Wrap(spacing: 14, crossAxisAlignment: WrapCrossAlignment.center, children: [
                ZLink('Explore data →', onTap: () => s.go(AppRoute.dashboard)),
                ZLink('Copy Markdown', onTap: () {
                  Clipboard.setData(ClipboardData(text: text));
                  toast(context, 'Response copied to clipboard');
                }),
                if (m.createdAt != null) Text(fmtRelative(m.createdAt), style: TextStyle(color: z.textFaint, fontSize: 11.5)),
              ]),
            ]),
          ),
        ),
      ]),
    );
  }

  static void _noop() {}

  Widget _mobileContextBar(BuildContext context) {
    final s = context.watch<AppState>();
    final d = s.currentDataset;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 8),
      child: Row(children: [
        Flexible(
          child: MobileChip(
            icon: Icons.dataset_outlined,
            label: d == null ? 'Context: no dataset' : 'Context: ${d.originalFileName}',
            dropdown: true,
            onTap: () => _contextSheet(context),
          ),
        ),
      ]),
    );
  }

  void _conversationsSheet(BuildContext context) {
    showMobileSheet(
      context,
      title: 'Conversations',
      builder: (ctx) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        MobileButton(
          label: 'New conversation',
          style: ZButtonStyle.outline,
          icon: Icons.add_rounded,
          onPressed: () {
            Navigator.pop(ctx);
            _newConversation();
          },
        ),
        const SizedBox(height: 8),
        if (_conversations.isEmpty) Padding(padding: const EdgeInsets.all(12), child: Text('No conversations yet.', style: TextStyle(color: ctx.z.textMuted))),
        for (final c in _conversations)
          MobileListRow(
            title: c.title,
            subtitle: fmtRelative(c.lastActivity),
            trailing: _active?.id == c.id ? Icon(Icons.check_rounded, color: ctx.z.successFg) : null,
            onTap: () {
              Navigator.pop(ctx);
              _open(c);
            },
          ),
      ]),
    );
  }

  void _contextSheet(BuildContext context) {
    final s = context.read<AppState>();
    final d = s.currentDataset;
    final dash = d == null ? null : s.dashboards[d.id];
    showMobileSheet(
      context,
      title: 'Context in use',
      subtitle: 'Only dataset statistics and computed aggregates are sent — never raw rows.',
      builder: (ctx) {
        final z = ctx.z;
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('DATASET', style: TextStyle(color: z.textFaint, fontSize: 11, fontWeight: FontWeight.w600, letterSpacing: 0.8)),
          for (final x in s.datasets.take(10))
            MobileListRow(
              leading: Icon(Icons.table_chart_outlined, size: 18, color: z.brand),
              title: x.originalFileName,
              subtitle: '${fmtInt(x.rowCount)} rows · ${fmtInt(x.columnCount)} cols',
              trailing: x.id == d?.id ? Icon(Icons.check_rounded, color: z.successFg) : null,
              onTap: () async {
                Navigator.pop(ctx);
                await s.openDataset(x.id).catchError((_) => x);
                _loadInsights();
              },
            ),
          const SizedBox(height: 14),
          Text('SHARED EVIDENCE', style: TextStyle(color: z.textFaint, fontSize: 11, fontWeight: FontWeight.w600, letterSpacing: 0.8)),
          const SizedBox(height: 8),
          if (dash == null && _insights == null)
            Text('Open Exploratory Analysis to calculate metrics and distributions for Copilot.', style: TextStyle(color: z.textMuted, fontSize: 13)),
          for (final r in dash?.sharedResults ?? <String>[])
            Padding(padding: const EdgeInsets.symmetric(vertical: 3), child: Text('✓  $r', style: TextStyle(color: z.textSecondary, fontSize: 13))),
        ]);
      },
    );
  }

  Widget _contextPanel(BuildContext context) {
    final z = context.z;
    final s = context.watch<AppState>();
    final d = s.currentDataset;
    final dash = d == null ? null : s.dashboards[d.id];
    final shared = <String>[
      ...?dash?.sharedResults,
      if (_insights != null) ...[
        if (_insights!.hasProfile) 'Dataset profile & schema',
        if (_insights!.hasQuality) 'Quality audit report',
        if (_insights!.hasMetrics && dash == null) 'Stored metrics',
        if (_insights!.hasAnomalies) 'Outlier detection summary',
      ],
    ];
    return Container(
      decoration: BoxDecoration(color: z.surface, border: Border(left: BorderSide(color: z.border))),
      padding: const EdgeInsets.all(18),
      child: ListView(children: [
        Text('Context in use', style: heading(16, color: z.text)),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
          child: Row(children: [
            Icon(Icons.dataset_outlined, size: 18, color: d == null ? z.textFaint : z.brand),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(d?.name ?? 'No dataset selected', overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
                Text(
                  d == null ? 'Select a dataset below' : '${fmtInt(d.rowCount)} rows · ${fmtInt(d.columnCount)} columns',
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: z.textMuted, fontSize: 12),
                ),
              ]),
            ),
          ]),
        ),
        const SizedBox(height: 10),
        const DatasetPicker(),
        const SizedBox(height: 18),
        Text('SHARED EVIDENCE', style: TextStyle(color: z.textFaint, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.8)),
        const SizedBox(height: 8),
        if (shared.isEmpty) Text('Open Exploratory Analysis to calculate metrics and distributions.', style: TextStyle(color: z.textMuted, fontSize: 12.5, height: 1.45)),
        for (final r in shared)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Row(children: [
              Icon(Icons.check_rounded, size: 15, color: z.successFg),
              const SizedBox(width: 8),
              Expanded(child: Text(r, style: TextStyle(color: z.textSecondary, fontSize: 13))),
            ]),
          ),
        if (dash != null && !s.pref('shareKpis', true))
          Padding(padding: const EdgeInsets.only(top: 6), child: Text('KPI sharing is off in Settings.', style: TextStyle(color: z.warnFg, fontSize: 12))),
        const SizedBox(height: 16),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: z.infoBg, borderRadius: BorderRadius.circular(ZRadii.md)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Icon(Icons.shield_outlined, size: 16, color: z.infoFg),
              const SizedBox(width: 6),
              Flexible(child: Text('Privacy guarantee', style: TextStyle(color: z.infoFg, fontSize: 13, fontWeight: FontWeight.w700))),
            ]),
            const SizedBox(height: 4),
            Text('Only aggregated statistics and schema metadata are sent — never raw dataset rows.', style: TextStyle(color: z.textSecondary, fontSize: 12.5, height: 1.45)),
          ]),
        ),
        const SizedBox(height: 16),
        ZButton(label: 'Export Markdown', style: ZButtonStyle.secondary, icon: Icons.download_rounded, expand: true, onPressed: _messages.isEmpty ? null : _exportConversation),
      ]),
    );
  }
}
