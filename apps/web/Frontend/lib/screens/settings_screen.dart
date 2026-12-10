import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _nameCtrl = TextEditingController();
  final _baseUrlCtrl = TextEditingController();
  bool _refreshingMe = false;
  bool _savingProfile = false;
  bool _deleting = false;
  int _deleted = 0;

  @override
  void initState() {
    super.initState();
    _baseUrlCtrl.text = context.read<AppState>().baseUrl;
    _refreshMe();
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _baseUrlCtrl.dispose();
    super.dispose();
  }

  Future<void> _refreshMe() async {
    final s = context.read<AppState>();
    setState(() => _refreshingMe = true);
    try {
      final profile = await s.api.getUserProfile();
      s.user = profile.toUserDto();
      _nameCtrl.text = profile.displayName;
    } on ApiException catch (e) {
      if (mounted && !e.isUnauthorized) {
        _nameCtrl.text = s.user?.displayName ?? '';
        toast(context, e.message, error: true);
      }
    } finally {
      if (mounted) setState(() => _refreshingMe = false);
    }
  }

  Future<void> _saveProfile() async {
    final name = _nameCtrl.text.trim();
    if (name.isEmpty) {
      toast(context, 'Display name cannot be empty.', error: true);
      return;
    }
    final s = context.read<AppState>();
    setState(() => _savingProfile = true);
    try {
      final updated = await s.api.updateUserProfile(
        displayName: name,
        preferences: {
          'theme': s.themeMode.name,
          'shareKpis': s.pref('shareKpis', true),
          'markGeneral': s.pref('markGeneral', true),
        },
      );
      s.user = updated.toUserDto();
      if (mounted) toast(context, 'Profile and preferences saved.');
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _savingProfile = false);
    }
  }

  Future<void> _deleteAll() async {
    final s = context.read<AppState>();
    await s.refreshDatasets();
    if (!mounted) return;
    final count = s.datasets.length;
    if (count == 0) {
      toast(context, 'Your workspace has no datasets.');
      return;
    }
    final ok = await confirm(
      context,
      title: 'Delete all $count datasets?',
      message: 'Every uploaded dataset, profile, and dashboard cache in your workspace will be removed.',
      confirmLabel: 'Delete all',
      danger: true,
    );
    if (!ok) return;
    setState(() {
      _deleting = true;
      _deleted = 0;
    });
    try {
      for (final d in List.of(s.datasets)) {
        await s.api.deleteDataset(d.id);
        s.forgetDataset(d.id);
        if (mounted) setState(() => _deleted++);
      }
      if (mounted) toast(context, 'All datasets deleted.');
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _deleting = false);
    }
  }

  Widget _section(BuildContext context, String title, String subtitle, List<Widget> children) => ZCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SectionHeader(title, subtitle: subtitle, size: 17),
          const SizedBox(height: 16),
          ...children,
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final u = s.user;
    final caps = s.capabilities;

    return AppShell(
      breadcrumb: 'System',
      title: 'Settings',
      actions: [
        ZButton(label: 'Refresh status', icon: Icons.refresh_rounded, style: ZButtonStyle.secondary, onPressed: () {
          s.checkHealth();
          s.refreshCapabilities();
          _refreshMe();
        }),
      ],
      mobile: MobileChrome(
        title: 'Settings',
        subtitle: u?.email,
        tabBar: true,
        body: _settingsContent(context, s, z, u, caps),
      ),
      child: PageBody(maxWidth: 960, children: [_settingsContent(context, s, z, u, caps)]),
    );
  }

  Widget _settingsContent(BuildContext context, AppState s, ZColors z, dynamic u, dynamic caps) {
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _section(context, 'Account & profile', 'Manage your PipeMind workspace identity.', [
        Row(children: [
          CircleAvatar(
            radius: 24,
            backgroundColor: z.brand,
            child: Text(u?.initials ?? '?', style: TextStyle(color: z.onBrand, fontWeight: FontWeight.w700)),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(u?.displayName ?? 'Workspace user', style: TextStyle(color: z.text, fontSize: 15.5, fontWeight: FontWeight.w600)),
              Text(u?.email ?? '', style: TextStyle(color: z.textMuted, fontSize: 13)),
            ]),
          ),
        ]),
        if (s.tokenExpiresAt != null) ...[
          const SizedBox(height: 8),
          Text('Session expires ${fmtDateTime(s.tokenExpiresAt)}', style: TextStyle(color: z.textMuted, fontSize: 12)),
        ],
        const SizedBox(height: 18),
        Wrap(spacing: 12, runSpacing: 12, crossAxisAlignment: WrapCrossAlignment.end, children: [
          SizedBox(
            width: 300,
            child: ZTextField(label: 'Display name', controller: _nameCtrl, enabled: !_refreshingMe && !_savingProfile),
          ),
          ZButton(label: 'Save profile & preferences', loading: _savingProfile, onPressed: _savingProfile ? null : _saveProfile),
        ]),
      ]),
      const SizedBox(height: 18),

      _section(context, 'Appearance & formatting', 'Persisted locally across sessions.', [
        Wrap(spacing: 16, runSpacing: 14, children: [
          ZSelect<ThemeMode>(
            label: 'Color theme (Material Design 3)',
            width: 240,
            value: s.themeMode,
            items: const [ThemeMode.light, ThemeMode.dark, ThemeMode.system],
            itemLabel: (m) => switch (m) {
              ThemeMode.light => 'Light',
              ThemeMode.dark => 'Dark',
              _ => 'Match system',
            },
            onChanged: s.setThemeMode,
          ),
        ]),
        const SizedBox(height: 12),
        ToggleRow(
          title: 'Expanded desktop sidebar',
          subtitle: 'Keep full navigation labels visible on wide displays.',
          value: s.navExpanded,
          onChanged: s.setNavExpanded,
        ),
      ]),
      const SizedBox(height: 18),

      _section(context, 'AI Copilot & grounding', 'Control Copilot formatting and contextual grounding.', [
        ToggleRow(
          title: 'Share calculated statistics with AI Copilot',
          subtitle: 'Ground responses in dataset profile, quality metrics, and exploratory summaries.',
          value: s.pref('shareKpis', true),
          onChanged: (v) => s.setPref('shareKpis', v),
        ),
        ToggleRow(
          title: 'Distinguish general guidance from dataset facts',
          subtitle: 'Prompt Copilot to separate dataset evidence from general statistical recommendations.',
          value: s.pref('markGeneral', true),
          onChanged: (v) => s.setPref('markGeneral', v),
        ),
      ]),
      const SizedBox(height: 18),

      _section(context, 'Backend & runtime capabilities', 'Live platform connectivity discovered from ASP.NET Core & Python AI service.', [
        Wrap(spacing: 10, runSpacing: 10, children: [
          Pill(
            s.apiHealthy == true ? 'API Healthy' : (s.apiHealthy == false ? 'API Unreachable' : 'Checking API'),
            tone: s.apiHealthy == true ? Tone.success : (s.apiHealthy == false ? Tone.error : Tone.neutral),
          ),
          Pill(
            s.apiReady == true ? 'DB/S3/AI Ready' : 'Readiness Pending',
            tone: s.apiReady == true ? Tone.success : Tone.warn,
          ),
          if (caps != null) ...[
            Pill(caps.e2bConfigured ? 'E2B Sandbox Enabled' : 'E2B Disabled', tone: caps.e2bConfigured ? Tone.success : Tone.neutral),
            Pill(caps.streamingChat ? 'SSE Streaming Enabled' : 'Standard Chat', tone: Tone.info),
          ],
        ]),
        if (!kIsWeb) ...[
          const SizedBox(height: 16),
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Expanded(
              child: ZTextField(
                label: 'API base URL',
                hint: 'https://pipemind.duckdns.org/api',
                controller: _baseUrlCtrl,
              ),
            ),
            const SizedBox(width: 10),
            ZButton(
              label: 'Apply URL',
              style: ZButtonStyle.outline,
              onPressed: () {
                s.setBaseUrl(_baseUrlCtrl.text);
                toast(context, 'Updated backend URL and re-checking health.');
              },
            ),
          ]),
        ] else ...[
          const SizedBox(height: 10),
          Text('Connected gateway: ${s.baseUrl}', style: TextStyle(color: z.textMuted, fontSize: 12.5)),
        ],
      ]),
      const SizedBox(height: 18),

      _section(context, 'Workspace storage & session', 'Manage uploaded files and active credentials.', [
        Wrap(spacing: 12, runSpacing: 12, alignment: WrapAlignment.spaceBetween, children: [
          ZButton(
            label: _deleting ? 'Deleting... ($_deleted)' : 'Delete all workspace datasets',
            style: ZButtonStyle.danger,
            loading: _deleting,
            onPressed: _deleting ? null : _deleteAll,
          ),
          ZButton(
            label: 'Sign out',
            style: ZButtonStyle.secondary,
            icon: Icons.logout_rounded,
            onPressed: s.signOut,
          ),
        ]),
      ]),
    ]);
  }
}
