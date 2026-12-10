import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import '../core/theme.dart';
import '../platform/files.dart';

enum ZButtonStyle { primary, outline, secondary, ghost, danger }

class ZButton extends StatelessWidget {
  const ZButton({
    super.key,
    required this.label,
    this.onPressed,
    this.style = ZButtonStyle.primary,
    this.icon,
    this.loading = false,
    this.height = 42,
    this.expand = false,
    this.tooltip,
  });

  final String label;
  final VoidCallback? onPressed;
  final ZButtonStyle style;
  final IconData? icon;
  final bool loading;
  final double height;
  final bool expand;
  final String? tooltip;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final enabled = onPressed != null && !loading;
    final (bg, fg, border) = switch (style) {
      ZButtonStyle.primary => (z.brand, z.onBrand, Colors.transparent),
      ZButtonStyle.outline => (z.outlineBg, z.text, z.brand),
      ZButtonStyle.secondary => (z.surface2, z.text, z.inputBorder),
      ZButtonStyle.ghost => (Colors.transparent, z.link, Colors.transparent),
      ZButtonStyle.danger => (z.errorBg, z.errorFg, z.errorFg.withValues(alpha: 0.45)),
    };

    Widget child = Row(
      mainAxisSize: expand ? MainAxisSize.max : MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        if (loading)
          Padding(
            padding: const EdgeInsets.only(right: ZSpacing.sm),
            child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: fg)),
          )
        else if (icon != null)
          Padding(padding: const EdgeInsets.only(right: ZSpacing.sm), child: Icon(icon, size: 18, color: fg)),
        Flexible(
          child: Text(label, overflow: TextOverflow.ellipsis, style: TextStyle(color: fg, fontSize: 13.5, fontWeight: FontWeight.w600)),
        ),
      ],
    );

    child = Opacity(
      opacity: enabled || loading ? 1 : 0.45,
      child: Material(
        color: bg,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(ZRadii.md),
          side: border == Colors.transparent ? BorderSide.none : BorderSide(color: border, width: style == ZButtonStyle.outline ? 1.5 : 1),
        ),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: enabled ? onPressed : null,
          mouseCursor: enabled ? SystemMouseCursors.click : SystemMouseCursors.basic,
          child: Container(
            height: height,
            padding: EdgeInsets.symmetric(horizontal: style == ZButtonStyle.ghost ? ZSpacing.sm : ZSpacing.lg),
            alignment: expand ? Alignment.center : null,
            child: child,
          ),
        ),
      ),
    );
    if (tooltip != null) child = Tooltip(message: tooltip!, child: child);
    return child;
  }
}

class ZIconButton extends StatelessWidget {
  const ZIconButton({super.key, required this.icon, required this.label, this.onPressed, this.outlined = true, this.badge = false});
  final IconData icon;
  final String label;
  final VoidCallback? onPressed;
  final bool outlined;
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
          color: outlined ? z.surface2 : Colors.transparent,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md), side: outlined ? BorderSide(color: z.border) : BorderSide.none),
          child: InkWell(
            onTap: onPressed,
            borderRadius: BorderRadius.circular(ZRadii.md),
            child: SizedBox(
              width: 42,
              height: 42,
              child: Stack(alignment: Alignment.center, children: [
                Icon(icon, size: 20, color: onPressed == null ? z.textFaint : z.text),
                if (badge)
                  Positioned(
                    top: 9,
                    right: 10,
                    child: Container(width: 8, height: 8, decoration: BoxDecoration(color: z.warnFg, shape: BoxShape.circle)),
                  ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

class ZCard extends StatelessWidget {
  const ZCard({super.key, required this.child, this.padding = const EdgeInsets.all(20), this.color, this.radius = ZRadii.lg});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final double radius;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      padding: padding,
      decoration: BoxDecoration(
        color: color ?? z.surface,
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(color: z.border),
      ),
      child: child,
    );
  }
}

enum Tone { success, warn, error, info, neutral, brand }

Tone toneFrom(String s) => switch (s) {
      'success' => Tone.success,
      'warn' => Tone.warn,
      'error' => Tone.error,
      'info' => Tone.info,
      'brand' => Tone.brand,
      _ => Tone.neutral,
    };

class Pill extends StatelessWidget {
  const Pill(this.label, {super.key, this.tone = Tone.neutral, this.icon});
  final String label;
  final Tone tone;
  final String? icon;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final (fg, bg) = switch (tone) {
      Tone.success => (z.successFg, z.successBg),
      Tone.warn => (z.warnFg, z.warnBg),
      Tone.error => (z.errorFg, z.errorBg),
      Tone.info => (z.infoFg, z.infoBg),
      Tone.brand => (z.link, z.brandSoft),
      Tone.neutral => (z.textSecondary, z.chip),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(ZRadii.full)),
      child: Text('${icon != null ? '$icon ' : ''}$label', style: TextStyle(color: fg, fontSize: 12, fontWeight: FontWeight.w600)),
    );
  }
}

class Tag extends StatelessWidget {
  const Tag(this.label, {super.key, this.color, this.background});
  final String label;
  final Color? color;
  final Color? background;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: background ?? z.chip, borderRadius: BorderRadius.circular(ZRadii.full), border: Border.all(color: z.border)),
      child: Text(label, style: TextStyle(color: color ?? z.textSecondary, fontSize: 12, fontWeight: FontWeight.w500)),
    );
  }
}

class SourceTag extends StatelessWidget {
  const SourceTag(this.label, {super.key});
  final String label;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(color: z.brandSoft, borderRadius: BorderRadius.circular(ZRadii.xs)),
      child: Text('◆ $label', style: TextStyle(color: z.link, fontSize: 11.5, fontWeight: FontWeight.w600)),
    );
  }
}

class ZTextField extends StatelessWidget {
  const ZTextField({
    super.key,
    this.label,
    this.hint,
    this.controller,
    this.obscure = false,
    this.keyboardType,
    this.onSubmitted,
    this.onChanged,
    this.prefixIcon,
    this.suffix,
    this.autofocus = false,
    this.maxLines = 1,
    this.minLines,
    this.height = 44,
    this.enabled = true,
  });

  final String? label;
  final String? hint;
  final TextEditingController? controller;
  final bool obscure;
  final TextInputType? keyboardType;
  final ValueChanged<String>? onSubmitted;
  final ValueChanged<String>? onChanged;
  final IconData? prefixIcon;
  final Widget? suffix;
  final bool autofocus;
  final int maxLines;
  final int? minLines;
  final double height;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final field = TextField(
      controller: controller,
      obscureText: obscure,
      keyboardType: keyboardType,
      onSubmitted: onSubmitted,
      onChanged: onChanged,
      autofocus: autofocus,
      maxLines: maxLines,
      minLines: minLines,
      enabled: enabled,
      style: TextStyle(color: z.text, fontSize: 14.5),
      cursorColor: z.brand,
      decoration: InputDecoration(
        hintText: hint,
        prefixIcon: prefixIcon == null ? null : Icon(prefixIcon, size: 18, color: z.textMuted),
        prefixIconConstraints: const BoxConstraints(minWidth: 40),
        suffixIcon: suffix,
        contentPadding: EdgeInsets.symmetric(horizontal: 14, vertical: maxLines > 1 ? 12 : (height - 20) / 2),
      ),
    );
    if (label == null) return field;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(label!, style: TextStyle(color: z.text, fontSize: 13.5, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        field,
      ],
    );
  }
}

class ZSelect<T> extends StatelessWidget {
  const ZSelect({
    super.key,
    this.label,
    required this.value,
    required this.items,
    required this.onChanged,
    this.itemLabel,
    this.width,
    this.tooltip,
    this.height = 40,
  });
  final String? label;
  final T value;
  final List<T> items;
  final ValueChanged<T>? onChanged;
  final String Function(T)? itemLabel;
  final double? width;
  final String? tooltip;
  final double height;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    Widget box = Container(
      height: height,
      width: width,
      padding: const EdgeInsets.symmetric(horizontal: 12),
      decoration: BoxDecoration(
        color: z.surface2,
        borderRadius: BorderRadius.circular(ZRadii.md),
        border: Border.all(color: z.inputBorder),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<T>(
          value: items.contains(value) ? value : null,
          isExpanded: width != null,
          dropdownColor: z.surface2,
          borderRadius: BorderRadius.circular(ZRadii.md),
          icon: Icon(Icons.expand_more_rounded, size: 18, color: z.textMuted),
          style: (Theme.of(context).textTheme.bodyMedium ?? const TextStyle()).copyWith(color: z.text, fontSize: 13.5),
          onChanged: onChanged == null ? null : (v) => v == null ? null : onChanged!(v),
          items: [for (final i in items) DropdownMenuItem(value: i, child: Text(itemLabel?.call(i) ?? i.toString(), overflow: TextOverflow.ellipsis))],
        ),
      ),
    );
    if (tooltip != null) box = Tooltip(message: tooltip!, child: box);
    if (label == null) return box;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(label!, style: TextStyle(color: z.textMuted, fontSize: 12, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        box,
      ],
    );
  }
}

class SectionHeader extends StatelessWidget {
  const SectionHeader(this.title, {super.key, this.subtitle, this.trailing, this.size = 18});
  final String title;
  final String? subtitle;
  final Widget? trailing;
  final double size;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final headingBlock = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(title, style: heading(size, color: z.text)),
        if (subtitle != null) ...[
          const SizedBox(height: 3),
          Text(subtitle!, style: TextStyle(color: z.textMuted, fontSize: 13)),
        ],
      ],
    );
    if (trailing == null) return headingBlock;
    return LayoutBuilder(builder: (context, constraints) {
      final action = FittedBox(fit: BoxFit.scaleDown, alignment: Alignment.centerLeft, child: trailing!);
      return Wrap(
        spacing: 12,
        runSpacing: 8,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [headingBlock, action],
      );
    });
  }
}

class ZLink extends StatelessWidget {
  const ZLink(this.label, {super.key, required this.onTap, this.size = 13});
  final String label;
  final VoidCallback? onTap;
  final double size;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return MouseRegion(
      cursor: onTap == null ? SystemMouseCursors.basic : SystemMouseCursors.click,
      child: GestureDetector(
        onTap: onTap,
        child: Text(label, style: TextStyle(color: onTap == null ? z.textFaint : z.link, fontSize: size, fontWeight: FontWeight.w600)),
      ),
    );
  }
}

class ErrorBanner extends StatelessWidget {
  const ErrorBanner(this.message, {super.key, this.onRetry, this.tone = Tone.error});
  final String message;
  final VoidCallback? onRetry;
  final Tone tone;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final (fg, bg) = switch (tone) {
      Tone.warn => (z.warnFg, z.warnBg),
      Tone.info => (z.infoFg, z.infoBg),
      Tone.neutral => (z.textSecondary, z.surface2),
      Tone.success => (z.successFg, z.successBg),
      _ => (z.errorFg, z.errorBg),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(ZRadii.md), border: Border.all(color: fg.withValues(alpha: 0.2))),
      child: Row(
        children: [
          Icon(
            tone == Tone.neutral || tone == Tone.info
                ? Icons.info_outline_rounded
                : (tone == Tone.success ? Icons.check_circle_outline_rounded : Icons.warning_amber_rounded),
            color: fg,
            size: 18,
          ),
          const SizedBox(width: 10),
          Expanded(child: Text(message, style: TextStyle(color: fg, fontSize: 13.5, height: 1.4))),
          if (onRetry != null) ...[const SizedBox(width: 12), ZLink('Retry', onTap: onRetry)],
        ],
      ),
    );
  }
}

class LoadingBox extends StatelessWidget {
  const LoadingBox({super.key, this.label, this.height = 240});
  final String? label;
  final double height;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return SizedBox(
      height: height,
      child: Center(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const SizedBox(width: 28, height: 28, child: CircularProgressIndicator(strokeWidth: 2.5)),
          if (label != null) ...[const SizedBox(height: 14), Text(label!, style: TextStyle(color: z.textMuted, fontSize: 13.5))],
        ]),
      ),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, required this.message, this.action});
  final IconData icon;
  final String title;
  final String message;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 40, horizontal: 24),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 440),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Container(
              width: 56,
              height: 56,
              decoration: BoxDecoration(color: z.brandSoft, borderRadius: BorderRadius.circular(ZRadii.lg)),
              child: Icon(icon, color: z.brand, size: 26),
            ),
            const SizedBox(height: 16),
            Text(title, textAlign: TextAlign.center, style: heading(20, color: z.text)),
            const SizedBox(height: 8),
            Text(message, textAlign: TextAlign.center, style: TextStyle(color: z.textMuted, fontSize: 14, height: 1.5)),
            if (action != null) ...[const SizedBox(height: 20), action!],
          ]),
        ),
      ),
    );
  }
}

class ToggleRow extends StatelessWidget {
  const ToggleRow({super.key, required this.title, required this.subtitle, required this.value, required this.onChanged});
  final String title;
  final String subtitle;
  final bool value;
  final ValueChanged<bool>? onChanged;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: TextStyle(color: z.text, fontSize: 14, fontWeight: FontWeight.w600)),
            const SizedBox(height: 2),
            Text(subtitle, style: TextStyle(color: z.textMuted, fontSize: 13)),
          ]),
        ),
        Switch(value: value, onChanged: onChanged),
      ]),
    );
  }
}

class ZTable extends StatelessWidget {
  const ZTable({super.key, required this.columns, required this.rows, this.numericColumns = const {}, this.minWidth = 0, this.onRowTap});
  final List<String> columns;
  final List<List<Widget>> rows;
  final Set<int> numericColumns;
  final double minWidth;
  final void Function(int)? onRowTap;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    Widget cell(Widget child, int i, {bool header = false}) => Expanded(
          flex: i == 0 ? 3 : 2,
          child: Align(alignment: numericColumns.contains(i) ? Alignment.centerRight : Alignment.centerLeft, child: child),
        );
    final table = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Container(
          color: z.surface2,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          child: Row(children: [
            for (var i = 0; i < columns.length; i++)
              cell(Text(columns[i], style: TextStyle(color: z.textMuted, fontSize: 12, fontWeight: FontWeight.w600)), i, header: true),
          ]),
        ),
        for (var r = 0; r < rows.length; r++)
          InkWell(
            onTap: onRowTap == null ? null : () => onRowTap!(r),
            child: Container(
              decoration: BoxDecoration(border: Border(top: BorderSide(color: z.border))),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: Row(children: [for (var i = 0; i < rows[r].length; i++) cell(rows[r][i], i)]),
            ),
          ),
      ],
    );
    if (minWidth <= 0) return table;
    return LayoutBuilder(builder: (context, c) {
      if (c.maxWidth >= minWidth) return table;
      return SingleChildScrollView(scrollDirection: Axis.horizontal, child: SizedBox(width: minWidth, child: table));
    });
  }
}

TextStyle cellText(BuildContext context, {bool strong = false, Color? color, double size = 13.5}) =>
    TextStyle(color: color ?? (strong ? context.z.text : context.z.textSecondary), fontSize: size, fontWeight: strong ? FontWeight.w500 : FontWeight.w400);

void toast(BuildContext context, String message, {bool error = false}) {
  final z = context.z;
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Text(message, style: TextStyle(color: error ? z.errorFg : z.text)),
      width: 520,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md), side: BorderSide(color: error ? z.errorFg.withValues(alpha: 0.4) : z.border)),
    ));
}

Future<bool> confirm(BuildContext context, {required String title, required String message, String confirmLabel = 'Confirm', bool danger = false}) async {
  final z = context.z;
  final r = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(title, style: heading(20, color: z.text)),
      content: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 420), child: Text(message, style: TextStyle(color: z.textSecondary, height: 1.5))),
      actions: [
        ZButton(label: 'Cancel', style: ZButtonStyle.secondary, onPressed: () => Navigator.pop(ctx, false), height: 40),
        ZButton(label: confirmLabel, style: danger ? ZButtonStyle.danger : ZButtonStyle.primary, onPressed: () => Navigator.pop(ctx, true), height: 40),
      ],
    ),
  );
  return r == true;
}

Future<String?> saveBytes(BuildContext context, Uint8List bytes, String fileName, {List<String>? extensions}) async {
  final where = await saveDownload(bytes, fileName, extensions: extensions);
  if (where != null && context.mounted) toast(context, kIsWeb ? 'Downloaded $where' : 'Saved to $where');
  return where;
}

class KpiGrid extends StatelessWidget {
  const KpiGrid({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      const gap = 12.0;
      final columns = (constraints.maxWidth / 175).floor().clamp(1, 4);
      final width = (constraints.maxWidth - (columns - 1) * gap) / columns;
      return Wrap(
        spacing: gap,
        runSpacing: gap,
        children: [for (final child in children) SizedBox(width: width, child: child)],
      );
    },
  );
}

class KpiTile extends StatelessWidget {
  const KpiTile({super.key, required this.label, required this.value, required this.caption});

  final String label;
  final String value;
  final String caption;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: TextStyle(color: z.textMuted, fontSize: 11)),
        const SizedBox(height: 8),
        Text(value, style: heading(26, color: z.text)),
        const SizedBox(height: 6),
        Text(caption, style: TextStyle(color: z.textSecondary, fontSize: 12)),
      ]),
    );
  }
}
