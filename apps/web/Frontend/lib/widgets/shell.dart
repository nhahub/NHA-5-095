import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_state.dart';
import '../core/format.dart';
import '../core/theme.dart';
import 'common.dart';
import 'mobile.dart';

/// Adaptive Material Design 3 workspace shell:
/// - >= 1100px: collapsible expanded sidebar navigation
/// - 700..1099px: compact Material 3 NavigationRail
/// - < 700px: MobileScaffold with Material 3 NavigationBar
class AppShell extends StatelessWidget {
  const AppShell({
    super.key,
    required this.breadcrumb,
    required this.title,
    required this.child,
    this.actions = const [],
    this.scroll = true,
    this.below,
    this.mobile,
  });

  final String breadcrumb;
  final String title;
  final Widget child;
  final List<Widget> actions;
  final bool scroll;
  final Widget? below;
  final MobileChrome? mobile;

  @override
  Widget build(BuildContext context) {
    if (mobile != null && isMobileLayout(context)) {
      return MobileScaffold(chrome: mobile!);
    }
    final z = context.z;
    final compact = isTabletLayout(context);
    return Scaffold(
      backgroundColor: z.bg,
      body: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _AdaptiveSidebar(compact: compact),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                PageHeader(breadcrumb: breadcrumb, title: title, actions: actions),
                if (below != null) below!,
                Expanded(
                  child: scroll
                      ? Scrollbar(
                          child: SingleChildScrollView(
                            child: Align(alignment: Alignment.topLeft, child: child),
                          ),
                        )
                      : child,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class PageBody extends StatelessWidget {
  const PageBody({
    super.key,
    required this.children,
    this.maxWidth = 1360,
    this.gap = 20,
    this.padding = const EdgeInsets.fromLTRB(28, 24, 28, 36),
  });
  final List<Widget> children;
  final double maxWidth;
  final double gap;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: BoxConstraints(maxWidth: maxWidth),
      child: Padding(
        padding: padding,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = 0; i < children.length; i++) ...[if (i > 0) SizedBox(height: gap), children[i]],
          ],
        ),
      ),
    );
  }
}

class _NavDest {
  const _NavDest(this.route, this.label, this.icon, this.selectedIcon, this.group);
  final AppRoute route;
  final String label;
  final IconData icon;
  final IconData selectedIcon;
  final String group;
}

const _navDestinations = <_NavDest>[
  _NavDest(AppRoute.home, 'Home', Icons.home_outlined, Icons.home_rounded, 'WORKSPACE'),
  _NavDest(AppRoute.upload, 'Upload Dataset', Icons.upload_file_outlined, Icons.upload_file_rounded, 'WORKSPACE'),
  _NavDest(AppRoute.experiments, 'AutoML Experiments', Icons.science_outlined, Icons.science_rounded, 'AUTOML'),
  _NavDest(AppRoute.models, 'Trained Models', Icons.model_training_outlined, Icons.model_training_rounded, 'AUTOML'),
  _NavDest(AppRoute.settings, 'Settings', Icons.settings_outlined, Icons.settings_rounded, 'SYSTEM'),
];

class _AdaptiveSidebar extends StatelessWidget {
  const _AdaptiveSidebar({required this.compact});
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final expanded = !compact && s.navExpanded;
    final user = s.user;

    if (!expanded) {
      final selectedIndex = _navDestinations.indexWhere((d) => d.route == s.route).clamp(0, _navDestinations.length - 1);
      return Container(
        decoration: BoxDecoration(color: z.sidebar, border: Border(right: BorderSide(color: z.sidebarBorder))),
        child: Column(children: [
          const SizedBox(height: 12),
          IconButton(
            tooltip: compact ? 'PipeMind' : 'Expand navigation',
            onPressed: compact ? () => s.go(AppRoute.home) : () => s.setNavExpanded(true),
            icon: Icon(compact ? Icons.hub_outlined : Icons.menu_open_rounded, color: z.brand),
          ),
          const SizedBox(height: 4),
          Expanded(
            child: SingleChildScrollView(
              child: IntrinsicHeight(
                child: NavigationRail(
                  backgroundColor: Colors.transparent,
                  selectedIndex: selectedIndex,
                  labelType: NavigationRailLabelType.none,
                  onDestinationSelected: (i) => s.go(_navDestinations[i].route),
                  destinations: [
                    for (final d in _navDestinations)
                      NavigationRailDestination(
                        icon: Tooltip(message: d.label, child: Icon(d.icon)),
                        selectedIcon: Tooltip(message: d.label, child: Icon(d.selectedIcon)),
                        label: Text(d.label),
                      ),
                  ],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Tooltip(
              message: user?.displayName ?? 'Account',
              child: InkWell(
                customBorder: const CircleBorder(),
                onTap: () => s.go(AppRoute.settings),
                child: CircleAvatar(
                  radius: 16,
                  backgroundColor: z.brand,
                  child: Text(user?.initials ?? '?', style: TextStyle(color: z.onBrand, fontSize: 12, fontWeight: FontWeight.w700)),
                ),
              ),
            ),
          ),
        ]),
      );
    }

    String? lastGroup;
    return AnimatedContainer(
      duration: const Duration(milliseconds: 180),
      width: 248,
      decoration: BoxDecoration(color: z.sidebar, border: Border(right: BorderSide(color: z.sidebarBorder))),
      padding: const EdgeInsets.fromLTRB(14, 16, 14, 14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          Expanded(
            child: InkWell(
              onTap: () => s.go(AppRoute.home),
              borderRadius: BorderRadius.circular(ZRadii.sm),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 6),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: Image.asset(
                    Theme.of(context).brightness == Brightness.dark ? 'assets/images/logo_light.png' : 'assets/images/logo.png',
                    height: 36,
                    fit: BoxFit.contain,
                    filterQuality: FilterQuality.medium,
                  ),
                ),
              ),
            ),
          ),
          IconButton(
            tooltip: 'Collapse navigation',
            onPressed: () => s.setNavExpanded(false),
            icon: Icon(Icons.chevron_left_rounded, size: 20, color: z.textMuted),
          ),
        ]),
        const SizedBox(height: 8),
        Expanded(
          child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (final d in _navDestinations) ...[
                if (d.group != lastGroup) ...[
                  Padding(
                    padding: EdgeInsets.fromLTRB(10, lastGroup == null ? 6 : 16, 10, 6),
                    child: Text(
                      lastGroup = d.group,
                      style: TextStyle(color: z.textFaint, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.8),
                    ),
                  ),
                ],
                _NavItem(
                  icon: s.route == d.route ? d.selectedIcon : d.icon,
                  label: d.label,
                  active: s.route == d.route,
                  onTap: () => s.go(d.route),
                ),
              ],
            ]),
          ),
        ),
        const SizedBox(height: 10),
        Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
          child: Row(children: [
            CircleAvatar(
              radius: 17,
              backgroundColor: z.brand,
              child: Text(user?.initials ?? '?', style: TextStyle(color: z.onBrand, fontWeight: FontWeight.w600, fontSize: 13)),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(user?.displayName ?? '', overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
                Text(user?.email ?? '', overflow: TextOverflow.ellipsis, style: TextStyle(color: z.textMuted, fontSize: 11.5)),
              ]),
            ),
            PopupMenuButton<String>(
              tooltip: 'Account options',
              padding: EdgeInsets.zero,
              icon: Icon(Icons.more_vert_rounded, size: 18, color: z.textMuted),
              onSelected: (v) {
                if (v == 'settings') s.go(AppRoute.settings);
                if (v == 'signout') s.signOut();
              },
              itemBuilder: (_) => [
                PopupMenuItem(value: 'settings', child: Text('Settings', style: TextStyle(color: z.text))),
                PopupMenuItem(value: 'signout', child: Text('Sign out', style: TextStyle(color: z.errorFg))),
              ],
            ),
          ]),
        ),
      ]),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({required this.icon, required this.label, required this.active, required this.onTap});
  final IconData icon;
  final String label;
  final bool active;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Padding(
      padding: const EdgeInsets.only(bottom: 2),
      child: Material(
        color: active ? z.brandSoft : Colors.transparent,
        borderRadius: BorderRadius.circular(ZRadii.md),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(ZRadii.md),
          child: SizedBox(
            height: 40,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Row(children: [
                Icon(icon, size: 18, color: active ? z.brand : z.navInactive),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    label,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      color: active ? z.text : z.navInactive,
                      fontSize: 13.5,
                      fontWeight: active ? FontWeight.w600 : FontWeight.w500,
                    ),
                  ),
                ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

class PageHeader extends StatefulWidget {
  const PageHeader({super.key, required this.breadcrumb, required this.title, this.actions = const []});
  final String breadcrumb;
  final String title;
  final List<Widget> actions;

  @override
  State<PageHeader> createState() => _PageHeaderState();
}

class _PageHeaderState extends State<PageHeader> {
  late final TextEditingController _search;

  @override
  void initState() {
    super.initState();
    _search = TextEditingController(text: context.read<AppState>().searchQuery);
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final s = context.watch<AppState>();
    final themeIcon = switch (s.themeMode) {
      ThemeMode.light => Icons.light_mode_outlined,
      ThemeMode.dark => Icons.dark_mode_outlined,
      ThemeMode.system => Icons.brightness_auto_outlined,
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 14),
      decoration: BoxDecoration(color: z.surface, border: Border(bottom: BorderSide(color: z.border))),
      child: Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        alignment: WrapAlignment.spaceBetween,
        runSpacing: 10,
        spacing: 16,
        children: [
          Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            Text(widget.breadcrumb, style: TextStyle(color: z.textMuted, fontSize: 12)),
            const SizedBox(height: 2),
            Text(widget.title, style: heading(22, color: z.text)),
          ]),
          Wrap(spacing: 10, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            SizedBox(
              width: 240,
              child: ZTextField(
                controller: _search,
                hint: 'Search datasets and models…',
                prefixIcon: Icons.search_rounded,
                height: 38,
                onChanged: s.setSearch,
                onSubmitted: (q) {
                  s.setSearch(q);
                  if (s.route != AppRoute.home) s.go(AppRoute.home);
                },
              ),
            ),
            ZIconButton(
              icon: themeIcon,
              label: 'Switch theme (${s.themeMode.name})',
              onPressed: () {
                final next = switch (s.themeMode) {
                  ThemeMode.dark => ThemeMode.light,
                  ThemeMode.light => ThemeMode.system,
                  ThemeMode.system => ThemeMode.dark,
                };
                s.setThemeMode(next);
              },
            ),
            const WorkspaceNotifications(),
            ...widget.actions,
          ]),
        ],
      ),
    );
  }
}

class WorkspaceNotifications extends StatelessWidget {
  const WorkspaceNotifications({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final recent = s.datasets.take(5).toList();
    final attention = recent.any((d) => d.status == 'Failed' || d.status == 'Profiling') ||
        s.experiments.any((e) => e.isWaitingApproval || e.status == 'Failed');
    return MenuAnchor(
      style: MenuStyle(
        backgroundColor: WidgetStatePropertyAll(z.surface2),
        shape: WidgetStatePropertyAll(RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md), side: BorderSide(color: z.border))),
      ),
      alignmentOffset: const Offset(-260, 8),
      menuChildren: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 6),
          child: Text('Workspace activity', style: heading(15, color: z.text)),
        ),
        if (recent.isEmpty && s.experiments.isEmpty)
          Padding(padding: const EdgeInsets.all(16), child: Text('No recent activity yet.', style: TextStyle(color: z.textMuted))),
        for (final e in s.experiments.where((x) => x.isWaitingApproval || x.status == 'Failed').take(3))
          MenuItemButton(
            onPressed: () => s.openExperiments(datasetId: e.datasetId, experimentId: e.id),
            child: SizedBox(
              width: 300,
              child: Row(children: [
                Icon(e.isWaitingApproval ? Icons.pending_actions_rounded : Icons.error_outline_rounded, size: 16, color: e.isWaitingApproval ? z.warnFg : z.errorFg),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(e.name, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600)),
                    Text('AutoML · ${e.status}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                  ]),
                ),
              ]),
            ),
          ),
        for (final d in recent)
          MenuItemButton(
            onPressed: () => s.openDataset(d.id, goTo: AppRoute.profile).catchError((_) => d),
            child: SizedBox(
              width: 300,
              child: Row(children: [
                Icon(Icons.table_chart_outlined, size: 16, color: z.brand),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(d.originalFileName, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600)),
                    Text('${s.sessionStatus(d).label} · ${fmtRelative(d.lastActivity)}', style: TextStyle(color: z.textMuted, fontSize: 12)),
                  ]),
                ),
              ]),
            ),
          ),
        const SizedBox(height: 6),
      ],
      builder: (context, controller, _) => ZIconButton(
        icon: Icons.notifications_none_rounded,
        label: 'Workspace activity',
        badge: attention,
        onPressed: () => controller.isOpen ? controller.close() : controller.open(),
      ),
    );
  }
}

class NoDatasetState extends StatelessWidget {
  const NoDatasetState({super.key, this.message = 'Upload a CSV or Excel file, or select a dataset from your workspace.'});
  final String message;

  @override
  Widget build(BuildContext context) {
    final s = context.read<AppState>();
    return EmptyState(
      icon: Icons.table_chart_outlined,
      title: 'No dataset selected',
      message: message,
      action: Wrap(spacing: 12, runSpacing: 8, alignment: WrapAlignment.center, children: [
        ZButton(label: 'Upload dataset', icon: Icons.upload_rounded, onPressed: () => s.go(AppRoute.upload)),
        ZButton(label: 'Workspace Overview', style: ZButtonStyle.secondary, onPressed: () => s.go(AppRoute.home)),
      ]),
    );
  }
}

class DatasetPicker extends StatelessWidget {
  const DatasetPicker({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final list = s.datasets.where((d) => d.status != 'Deleted').toList();
    final current = s.currentDataset;
    return PopupMenuButton<String>(
      tooltip: 'Switch active dataset',
      onSelected: (id) => s.openDataset(id).catchError((e) {
        if (context.mounted) toast(context, e.toString(), error: true);
        return s.currentDataset!;
      }),
      itemBuilder: (_) => [
        if (list.isEmpty) PopupMenuItem(enabled: false, child: Text('No datasets uploaded yet', style: TextStyle(color: z.textMuted))),
        for (final d in list)
          PopupMenuItem(
            value: d.id,
            child: Row(children: [
              Icon(Icons.table_chart_outlined, size: 16, color: d.id == current?.id ? z.brand : z.textMuted),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  d.originalFileName,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: z.text, fontWeight: d.id == current?.id ? FontWeight.w700 : FontWeight.w400),
                ),
              ),
            ]),
          ),
      ],
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(color: z.surface2, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: z.border)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(Icons.dataset_outlined, size: 16, color: z.brand),
          const SizedBox(width: 8),
          Text('Dataset: ', style: TextStyle(color: z.textMuted, fontSize: 13)),
          Flexible(
            child: Text(
              current?.originalFileName ?? 'None',
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: z.text, fontSize: 13, fontWeight: FontWeight.w600),
            ),
          ),
          const SizedBox(width: 4),
          Icon(Icons.expand_more_rounded, size: 16, color: z.textMuted),
        ]),
      ),
    );
  }
}
