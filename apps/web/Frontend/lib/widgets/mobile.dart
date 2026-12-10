import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_state.dart';
import '../core/theme.dart';
import 'common.dart';

const mobileBreakpoint = 700.0;
const tabletBreakpoint = 1100.0;

bool isMobileLayout(BuildContext context) => MediaQuery.sizeOf(context).width < mobileBreakpoint;
bool isTabletLayout(BuildContext context) {
  final w = MediaQuery.sizeOf(context).width;
  return w >= mobileBreakpoint && w < tabletBreakpoint;
}

enum MobileLeading { none, back, close }

class MobileChrome {
  const MobileChrome({
    this.title,
    this.subtitle,
    this.leading = MobileLeading.none,
    this.onLeading,
    this.actions = const [],
    this.header,
    this.step,
    this.stepLabel,
    this.below,
    required this.body,
    this.bottomBar,
    this.tabBar = false,
    this.scroll = true,
  });

  final String? title;
  final String? subtitle;
  final MobileLeading leading;
  final VoidCallback? onLeading;
  final List<Widget> actions;
  final Widget? header;
  final int? step;
  final String? stepLabel;
  final Widget? below;
  final Widget body;
  final Widget? bottomBar;
  final bool tabBar;
  final bool scroll;
}

class MobileScaffold extends StatelessWidget {
  const MobileScaffold({super.key, required this.chrome});
  final MobileChrome chrome;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final c = chrome;
    return Scaffold(
      backgroundColor: z.bg,
      body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Container(
          decoration: BoxDecoration(color: z.surface, border: Border(bottom: BorderSide(color: z.border))),
          child: SafeArea(bottom: false, child: c.header ?? _TitleHeader(chrome: c)),
        ),
        if (c.step != null) MobileStepBar(step: c.step!, label: c.stepLabel ?? ''),
        if (c.below != null) c.below!,
        Expanded(
          child: c.scroll
              ? SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 24), child: c.body)
              : c.body,
        ),
        if (c.bottomBar != null)
          Container(
            padding: EdgeInsets.fromLTRB(16, 12, 16, 12 + MediaQuery.paddingOf(context).bottom),
            decoration: BoxDecoration(color: z.surface, border: Border(top: BorderSide(color: z.border))),
            child: c.bottomBar,
          ),
        if (c.tabBar) const MobileTabBar(),
      ]),
    );
  }
}

class _TitleHeader extends StatelessWidget {
  const _TitleHeader({required this.chrome});
  final MobileChrome chrome;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final c = chrome;
    return Padding(
      padding: EdgeInsets.fromLTRB(c.leading == MobileLeading.none ? 16 : 6, 12, 16, 10),
      child: Row(children: [
        if (c.leading != MobileLeading.none)
          IconButton(
            onPressed: c.onLeading,
            tooltip: c.leading == MobileLeading.back ? 'Back' : 'Close',
            icon: Icon(c.leading == MobileLeading.back ? Icons.arrow_back_rounded : Icons.close_rounded, color: z.text, size: 24),
            constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
          ),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            Text(c.title ?? '', maxLines: 1, overflow: TextOverflow.ellipsis, style: heading(20, color: z.text)),
            if (c.subtitle != null) ...[
              const SizedBox(height: 1),
              Text(c.subtitle!, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.textMuted, fontSize: 12)),
            ],
          ]),
        ),
        for (final a in c.actions) ...[const SizedBox(width: 8), a],
      ]),
    );
  }
}

class MobileStepBar extends StatelessWidget {
  const MobileStepBar({super.key, required this.step, required this.label});
  final int step;
  final String label;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      color: z.bg,
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 10),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        MobileProgress(done: step, total: 3),
        const SizedBox(height: 6),
        Text('Step $step of 3 · $label', style: TextStyle(color: z.textMuted, fontSize: 12)),
      ]),
    );
  }
}

class MobileProgress extends StatelessWidget {
  const MobileProgress({super.key, required this.done, this.total = 3});
  final int done;
  final int total;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Row(children: [
      for (var i = 0; i < total; i++) ...[
        if (i > 0) const SizedBox(width: 4),
        Expanded(
          child: Container(height: 4, decoration: BoxDecoration(color: i < done ? z.brand : z.inputBorder, borderRadius: BorderRadius.circular(2))),
        ),
      ],
    ]);
  }
}

/// Official Material 3 NavigationBar for compact viewports.
class MobileTabBar extends StatelessWidget {
  const MobileTabBar({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final idx = switch (s.route) {
      AppRoute.home => 0,
      AppRoute.upload || AppRoute.profile || AppRoute.dashboard || AppRoute.copilot || AppRoute.reports => 1,
      AppRoute.experiments => 2,
      AppRoute.models => 3,
      AppRoute.settings => 4,
    };
    const targets = [
      AppRoute.home,
      AppRoute.upload,
      AppRoute.experiments,
      AppRoute.models,
      AppRoute.settings,
    ];
    return Container(
      decoration: BoxDecoration(border: Border(top: BorderSide(color: z.border))),
      child: NavigationBar(
        selectedIndex: idx,
        onDestinationSelected: (i) => s.go(targets[i]),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.upload_file_outlined), selectedIcon: Icon(Icons.upload_file_rounded), label: 'Upload'),
          NavigationDestination(icon: Icon(Icons.science_outlined), selectedIcon: Icon(Icons.science_rounded), label: 'AutoML'),
          NavigationDestination(icon: Icon(Icons.model_training_outlined), selectedIcon: Icon(Icons.model_training_rounded), label: 'Models'),
          NavigationDestination(icon: Icon(Icons.settings_outlined), selectedIcon: Icon(Icons.settings_rounded), label: 'Settings'),
        ],
      ),
    );
  }
}

class MobileIconButton extends StatelessWidget {
  const MobileIconButton({super.key, required this.icon, required this.label, this.onPressed, this.badge = false});
  final IconData icon;
  final String label;
  final VoidCallback? onPressed;
  final bool badge;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Tooltip(
      message: label,
      child: Semantics(
        button: true,
        label: label,
        child: Material(
          color: z.surface2,
          shape: CircleBorder(side: BorderSide(color: z.border)),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: onPressed,
            child: SizedBox(
              width: 42,
              height: 42,
              child: Stack(alignment: Alignment.center, children: [
                Icon(icon, size: 20, color: onPressed == null ? z.textFaint : z.text),
                if (badge) Positioned(top: 9, right: 10, child: Container(width: 8, height: 8, decoration: BoxDecoration(color: z.warnFg, shape: BoxShape.circle))),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

class MobileSectionTitle extends StatelessWidget {
  const MobileSectionTitle(this.title, {super.key, this.action, this.onAction, this.size = 16});
  final String title;
  final String? action;
  final VoidCallback? onAction;
  final double size;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Row(children: [
      Expanded(child: Text(title, style: TextStyle(color: z.text, fontSize: size, fontWeight: FontWeight.w700))),
      if (action != null) ZLink(action!, onTap: onAction),
    ]);
  }
}

class MobileCard extends StatelessWidget {
  const MobileCard({super.key, required this.child, this.padding = const EdgeInsets.all(14), this.color, this.borderColor, this.onTap});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final Color? borderColor;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Material(
      color: color ?? z.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.lg), side: BorderSide(color: borderColor ?? z.border, width: borderColor == null ? 1 : 1.5)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(onTap: onTap, child: Padding(padding: padding, child: child)),
    );
  }
}

class MobileKpiTile extends StatelessWidget {
  const MobileKpiTile({super.key, required this.label, required this.value, this.delta, this.deltaUp, this.caption});
  final String label;
  final String value;
  final String? delta;
  final bool? deltaUp;
  final String? caption;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final good = deltaUp ?? true;
    return MobileCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.textMuted, fontSize: 12, fontWeight: FontWeight.w500)),
        const SizedBox(height: 6),
        Text(value, maxLines: 1, overflow: TextOverflow.ellipsis, style: heading(22, color: z.text)),
        const SizedBox(height: 6),
        if (delta != null)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
            decoration: BoxDecoration(color: good ? z.successBg : z.errorBg, borderRadius: BorderRadius.circular(ZRadii.xs)),
            child: Text(delta!, style: TextStyle(color: good ? z.successFg : z.errorFg, fontSize: 11, fontWeight: FontWeight.w700)),
          )
        else
          Text(caption ?? '', maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.textMuted, fontSize: 11)),
      ]),
    );
  }
}

class MobileGrid extends StatelessWidget {
  const MobileGrid({super.key, required this.children, this.gap = 10});
  final List<Widget> children;
  final double gap;

  @override
  Widget build(BuildContext context) {
    final rows = <Widget>[];
    for (var i = 0; i < children.length; i += 2) {
      rows.add(IntrinsicHeight(
        child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Expanded(child: children[i]),
          SizedBox(width: gap),
          Expanded(child: i + 1 < children.length ? children[i + 1] : const SizedBox()),
        ]),
      ));
    }
    return Column(children: [for (var i = 0; i < rows.length; i++) ...[if (i > 0) SizedBox(height: gap), rows[i]]]);
  }
}

class MobileListRow extends StatelessWidget {
  const MobileListRow({super.key, required this.title, this.subtitle, this.dot, this.leading, this.trailing, this.onTap, this.chevron = false, this.divider = true});
  final String title;
  final String? subtitle;
  final Color? dot;
  final Widget? leading;
  final Widget? trailing;
  final VoidCallback? onTap;
  final bool chevron;
  final bool divider;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return InkWell(
      onTap: onTap,
      child: Container(
        constraints: const BoxConstraints(minHeight: 58),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        decoration: BoxDecoration(border: divider ? Border(top: BorderSide(color: z.border)) : null),
        child: Row(children: [
          if (dot != null) ...[Container(width: 8, height: 8, decoration: BoxDecoration(color: dot, shape: BoxShape.circle)), const SizedBox(width: 12)],
          if (leading != null) ...[leading!, const SizedBox(width: 12)],
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.text, fontSize: 14, fontWeight: FontWeight.w600)),
              if (subtitle != null) ...[
                const SizedBox(height: 2),
                Text(subtitle!, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: z.textMuted, fontSize: 12)),
              ],
            ]),
          ),
          if (trailing != null) ...[const SizedBox(width: 10), trailing!],
          if (chevron) ...[const SizedBox(width: 6), Icon(Icons.chevron_right_rounded, size: 20, color: z.textFaint)],
        ]),
      ),
    );
  }
}

class MobileListCard extends StatelessWidget {
  const MobileListCard({super.key, required this.title, this.action, this.onAction, required this.rows, this.trailing});
  final String title;
  final String? action;
  final VoidCallback? onAction;
  final List<Widget> rows;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      decoration: BoxDecoration(color: z.surface, borderRadius: BorderRadius.circular(ZRadii.lg), border: Border.all(color: z.border)),
      clipBehavior: Clip.antiAlias,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 8),
          child: Row(children: [
            Expanded(child: Text(title, style: TextStyle(color: z.text, fontSize: 15, fontWeight: FontWeight.w600))),
            if (trailing != null) trailing!,
            if (action != null) ZLink(action!, onTap: onAction),
          ]),
        ),
        ...rows,
      ]),
    );
  }
}

class MobileChip extends StatelessWidget {
  const MobileChip({super.key, required this.label, this.selected = false, this.onTap, this.icon, this.dropdown = false});
  final String label;
  final bool selected;
  final VoidCallback? onTap;
  final IconData? icon;
  final bool dropdown;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Material(
      color: selected ? z.brandSoft : z.surface,
      shape: StadiumBorder(side: BorderSide(color: selected ? z.brand : z.inputBorder)),
      child: InkWell(
        customBorder: const StadiumBorder(),
        onTap: onTap,
        child: Container(
          height: 36,
          padding: const EdgeInsets.symmetric(horizontal: 14),
          alignment: Alignment.center,
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (icon != null) ...[Icon(icon, size: 16, color: selected ? z.text : z.textSecondary), const SizedBox(width: 6)],
            Flexible(child: Text(label, overflow: TextOverflow.ellipsis, style: TextStyle(color: selected ? z.text : z.textSecondary, fontSize: 13, fontWeight: FontWeight.w600))),
            if (dropdown) ...[const SizedBox(width: 4), Icon(Icons.expand_more_rounded, size: 18, color: z.textMuted)],
          ]),
        ),
      ),
    );
  }
}

Future<T?> showMobileSheet<T>(BuildContext context, {required String title, String? subtitle, required Widget Function(BuildContext) builder, Widget Function(BuildContext)? footer}) {
  final z = context.z;
  return showModalBottomSheet<T>(
    context: context,
    isScrollControlled: true,
    backgroundColor: z.surface,
    barrierColor: Colors.black.withValues(alpha: 0.55),
    shape: RoundedRectangleBorder(borderRadius: const BorderRadius.vertical(top: Radius.circular(22)), side: BorderSide(color: z.border)),
    builder: (ctx) => SafeArea(
      top: false,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(ctx).height * 0.85),
        child: Padding(
          padding: EdgeInsets.fromLTRB(20, 10, 20, 20 + MediaQuery.viewInsetsOf(ctx).bottom),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Center(child: Container(width: 40, height: 4, decoration: BoxDecoration(color: z.inputBorder, borderRadius: BorderRadius.circular(2)))),
            const SizedBox(height: 14),
            Text(title, style: heading(20, color: z.text)),
            if (subtitle != null) ...[const SizedBox(height: 4), Text(subtitle, style: TextStyle(color: z.textMuted, fontSize: 13))],
            const SizedBox(height: 12),
            Flexible(child: SingleChildScrollView(child: builder(ctx))),
            if (footer != null) ...[const SizedBox(height: 12), footer(ctx)],
          ]),
        ),
      ),
    ),
  );
}

class MobileButton extends StatelessWidget {
  const MobileButton({super.key, required this.label, this.onPressed, this.style = ZButtonStyle.primary, this.loading = false, this.icon});
  final String label;
  final VoidCallback? onPressed;
  final ZButtonStyle style;
  final bool loading;
  final IconData? icon;

  @override
  Widget build(BuildContext context) => ZButton(label: label, onPressed: onPressed, style: style, loading: loading, icon: icon, height: 48, expand: true);
}
