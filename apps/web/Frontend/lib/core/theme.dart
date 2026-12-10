import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

/// Spacing scale tokens following Material Design 3 4dp/8dp grid.
abstract final class ZSpacing {
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 24;
  static const double xxl = 32;
}

/// Shape radius tokens aligned with Material Design 3 shape scale.
abstract final class ZRadii {
  static const double xs = 6;
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 24;
  static const double full = 999;
}

/// PipeMind Material Design 3 semantic design tokens.
@immutable
class ZColors extends ThemeExtension<ZColors> {
  const ZColors({
    required this.bg,
    required this.sidebar,
    required this.sidebarBorder,
    required this.surface,
    required this.border,
    required this.surface2,
    required this.surface3,
    required this.inputBorder,
    required this.chip,
    required this.text,
    required this.textSecondary,
    required this.textMuted,
    required this.textFaint,
    required this.navInactive,
    required this.brand,
    required this.onBrand,
    required this.link,
    required this.brandSoft,
    required this.hero,
    required this.heroText,
    required this.heroTextMuted,
    required this.heroSoft,
    required this.heroField,
    required this.heroBorder,
    required this.heroIconBg,
    required this.heroIconFg,
    required this.outlineBg,
    required this.successFg,
    required this.successBg,
    required this.warnFg,
    required this.warnBg,
    required this.errorFg,
    required this.errorBg,
    required this.infoFg,
    required this.infoBg,
    required this.codeBg,
    required this.codeHeaderBg,
    required this.codeBorder,
    required this.codeText,
    required this.codeKeyword,
    required this.codeString,
    required this.codeComment,
    required this.codeNumber,
    required this.chartPalette,
  });

  final Color bg;
  final Color sidebar;
  final Color sidebarBorder;
  final Color surface;
  final Color border;
  final Color surface2;
  final Color surface3;
  final Color inputBorder;
  final Color chip;
  final Color text;
  final Color textSecondary;
  final Color textMuted;
  final Color textFaint;
  final Color navInactive;
  final Color brand;
  final Color onBrand;
  final Color link;
  final Color brandSoft;
  final Color hero;
  final Color heroText;
  final Color heroTextMuted;
  final Color heroSoft;
  final Color heroField;
  final Color heroBorder;
  final Color heroIconBg;
  final Color heroIconFg;
  final Color outlineBg;
  final Color successFg;
  final Color successBg;
  final Color warnFg;
  final Color warnBg;
  final Color errorFg;
  final Color errorBg;
  final Color infoFg;
  final Color infoBg;
  final Color codeBg;
  final Color codeHeaderBg;
  final Color codeBorder;
  final Color codeText;
  final Color codeKeyword;
  final Color codeString;
  final Color codeComment;
  final Color codeNumber;
  final List<Color> chartPalette;

  static const Color seedBrand = Color(0xFFC38761);

  // Warm neutral surfaces and muted copper accents.
  static const dark = ZColors(
    bg: Color(0xFF120E0C),
    sidebar: Color(0xFF191310),
    sidebarBorder: Color(0xFF332720),
    surface: Color(0xFF211915),
    border: Color(0xFF413228),
    surface2: Color(0xFF2B201A),
    surface3: Color(0xFF35271F),
    inputBorder: Color(0xFF6A5040),
    chip: Color(0xFF35271F),
    text: Color(0xFFF5E8DC),
    textSecondary: Color(0xFFE5D0BE),
    textMuted: Color(0xFFC3AC9B),
    textFaint: Color(0xFFA48B7A),
    navInactive: Color(0xFFD4BEAD),
    brand: Color(0xFFC38761),
    onBrand: Color(0xFF160F0B),
    link: Color(0xFFD8A17B),
    brandSoft: Color(0xFF3E2A20),
    hero: Color(0xFF2B201A),
    heroText: Color(0xFFF5E8DC),
    heroTextMuted: Color(0xFFDFC8B6),
    heroSoft: Color(0xFF35271F),
    heroField: Color(0xFF211915),
    heroBorder: Color(0xFF503B2D),
    heroIconBg: Color(0xFFC38761),
    heroIconFg: Color(0xFF160F0B),
    outlineBg: Color(0xFF2B201A),
    successFg: Color(0xFF5FD3A4),
    successBg: Color(0xFF132E23),
    warnFg: Color(0xFFF2BC64),
    warnBg: Color(0xFF332510),
    errorFg: Color(0xFFFF8F85),
    errorBg: Color(0xFF3E1916),
    infoFg: Color(0xFF7BB8F5),
    infoBg: Color(0xFF14283D),
    codeBg: Color(0xFF120E0C),
    codeHeaderBg: Color(0xFF2B201A),
    codeBorder: Color(0xFF413228),
    codeText: Color(0xFFF5E8DC),
    codeKeyword: Color(0xFFD8A17B),
    codeString: Color(0xFF7AD6A8),
    codeComment: Color(0xFF7B7F99),
    codeNumber: Color(0xFF88B9F2),
    chartPalette: [Color(0xFFC38761), Color(0xFFE5D0BE), Color(0xFF9DAD9F), Color(0xFFA193AF), Color(0xFF8096A4), Color(0xFFB4A06E), Color(0xFFCC8D83), Color(0xFF9C9791)],
  );

  static const light = ZColors(
    bg: Color(0xFFFCF8EE),
    sidebar: Color(0xFFF6EED7),
    sidebarBorder: Color(0xFFE5D7B7),
    surface: Color(0xFFFFFFFF),
    border: Color(0xFFE6D8B8),
    surface2: Color(0xFFF5E6C4),
    surface3: Color(0xFFEBD9B0),
    inputBorder: Color(0xFFD2C095),
    chip: Color(0xFFF5E6C4),
    text: Color(0xFF0B0B10),
    textSecondary: Color(0xFF1A1A2E),
    textMuted: Color(0xFF4F556E),
    textFaint: Color(0xFF7D8299),
    navInactive: Color(0xFF1A1A2E),
    brand: Color(0xFFC9A227),
    onBrand: Color(0xFF0B0B10),
    link: Color(0xFF967310),
    brandSoft: Color(0xFFF6ECCD),
    hero: Color(0xFF16213E),
    heroText: Color(0xFFF5E6C4),
    heroTextMuted: Color(0xFFD9CCA9),
    heroSoft: Color(0xFF202F57),
    heroField: Color(0xFF10172D),
    heroBorder: Color(0xFFC9A227),
    heroIconBg: Color(0xFFC9A227),
    heroIconFg: Color(0xFF0B0B10),
    outlineBg: Color(0xFFFAF2DD),
    successFg: Color(0xFF0E6F4E),
    successBg: Color(0xFFDFF4EC),
    warnFg: Color(0xFF8A5400),
    warnBg: Color(0xFFFCF0D6),
    errorFg: Color(0xFFB3261E),
    errorBg: Color(0xFFFCE4E2),
    infoFg: Color(0xFF195B96),
    infoBg: Color(0xFFE2F0FC),
    codeBg: Color(0xFFFAF4E4),
    codeHeaderBg: Color(0xFFF5E6C4),
    codeBorder: Color(0xFFE2D2AE),
    codeText: Color(0xFF0B0B10),
    codeKeyword: Color(0xFF8F6B0B),
    codeString: Color(0xFF146B47),
    codeComment: Color(0xFF6B728A),
    codeNumber: Color(0xFF16213E),
    chartPalette: [
      Color(0xFFC9A227),
      Color(0xFF16213E),
      Color(0xFF2B6CB0),
      Color(0xFF1F7A70),
      Color(0xFF6B46C1),
      Color(0xFF2F855A),
      Color(0xFFC53030),
      Color(0xFF546E7A),
    ],
  );

  @override
  ZColors copyWith({
    Color? bg,
    Color? sidebar,
    Color? sidebarBorder,
    Color? surface,
    Color? border,
    Color? surface2,
    Color? surface3,
    Color? inputBorder,
    Color? chip,
    Color? text,
    Color? textSecondary,
    Color? textMuted,
    Color? textFaint,
    Color? navInactive,
    Color? brand,
    Color? onBrand,
    Color? link,
    Color? brandSoft,
    Color? hero,
    Color? heroText,
    Color? heroTextMuted,
    Color? heroSoft,
    Color? heroField,
    Color? heroBorder,
    Color? heroIconBg,
    Color? heroIconFg,
    Color? outlineBg,
    Color? successFg,
    Color? successBg,
    Color? warnFg,
    Color? warnBg,
    Color? errorFg,
    Color? errorBg,
    Color? infoFg,
    Color? infoBg,
    Color? codeBg,
    Color? codeHeaderBg,
    Color? codeBorder,
    Color? codeText,
    Color? codeKeyword,
    Color? codeString,
    Color? codeComment,
    Color? codeNumber,
    List<Color>? chartPalette,
  }) =>
      ZColors(
        bg: bg ?? this.bg,
        sidebar: sidebar ?? this.sidebar,
        sidebarBorder: sidebarBorder ?? this.sidebarBorder,
        surface: surface ?? this.surface,
        border: border ?? this.border,
        surface2: surface2 ?? this.surface2,
        surface3: surface3 ?? this.surface3,
        inputBorder: inputBorder ?? this.inputBorder,
        chip: chip ?? this.chip,
        text: text ?? this.text,
        textSecondary: textSecondary ?? this.textSecondary,
        textMuted: textMuted ?? this.textMuted,
        textFaint: textFaint ?? this.textFaint,
        navInactive: navInactive ?? this.navInactive,
        brand: brand ?? this.brand,
        onBrand: onBrand ?? this.onBrand,
        link: link ?? this.link,
        brandSoft: brandSoft ?? this.brandSoft,
        hero: hero ?? this.hero,
        heroText: heroText ?? this.heroText,
        heroTextMuted: heroTextMuted ?? this.heroTextMuted,
        heroSoft: heroSoft ?? this.heroSoft,
        heroField: heroField ?? this.heroField,
        heroBorder: heroBorder ?? this.heroBorder,
        heroIconBg: heroIconBg ?? this.heroIconBg,
        heroIconFg: heroIconFg ?? this.heroIconFg,
        outlineBg: outlineBg ?? this.outlineBg,
        successFg: successFg ?? this.successFg,
        successBg: successBg ?? this.successBg,
        warnFg: warnFg ?? this.warnFg,
        warnBg: warnBg ?? this.warnBg,
        errorFg: errorFg ?? this.errorFg,
        errorBg: errorBg ?? this.errorBg,
        infoFg: infoFg ?? this.infoFg,
        infoBg: infoBg ?? this.infoBg,
        codeBg: codeBg ?? this.codeBg,
        codeHeaderBg: codeHeaderBg ?? this.codeHeaderBg,
        codeBorder: codeBorder ?? this.codeBorder,
        codeText: codeText ?? this.codeText,
        codeKeyword: codeKeyword ?? this.codeKeyword,
        codeString: codeString ?? this.codeString,
        codeComment: codeComment ?? this.codeComment,
        codeNumber: codeNumber ?? this.codeNumber,
        chartPalette: chartPalette ?? this.chartPalette,
      );

  @override
  ZColors lerp(ThemeExtension<ZColors>? other, double t) {
    if (other is! ZColors) return this;
    Color l(Color a, Color b) => Color.lerp(a, b, t) ?? a;
    return ZColors(
      bg: l(bg, other.bg),
      sidebar: l(sidebar, other.sidebar),
      sidebarBorder: l(sidebarBorder, other.sidebarBorder),
      surface: l(surface, other.surface),
      border: l(border, other.border),
      surface2: l(surface2, other.surface2),
      surface3: l(surface3, other.surface3),
      inputBorder: l(inputBorder, other.inputBorder),
      chip: l(chip, other.chip),
      text: l(text, other.text),
      textSecondary: l(textSecondary, other.textSecondary),
      textMuted: l(textMuted, other.textMuted),
      textFaint: l(textFaint, other.textFaint),
      navInactive: l(navInactive, other.navInactive),
      brand: l(brand, other.brand),
      onBrand: l(onBrand, other.onBrand),
      link: l(link, other.link),
      brandSoft: l(brandSoft, other.brandSoft),
      hero: l(hero, other.hero),
      heroText: l(heroText, other.heroText),
      heroTextMuted: l(heroTextMuted, other.heroTextMuted),
      heroSoft: l(heroSoft, other.heroSoft),
      heroField: l(heroField, other.heroField),
      heroBorder: l(heroBorder, other.heroBorder),
      heroIconBg: l(heroIconBg, other.heroIconBg),
      heroIconFg: l(heroIconFg, other.heroIconFg),
      outlineBg: l(outlineBg, other.outlineBg),
      successFg: l(successFg, other.successFg),
      successBg: l(successBg, other.successBg),
      warnFg: l(warnFg, other.warnFg),
      warnBg: l(warnBg, other.warnBg),
      errorFg: l(errorFg, other.errorFg),
      errorBg: l(errorBg, other.errorBg),
      infoFg: l(infoFg, other.infoFg),
      infoBg: l(infoBg, other.infoBg),
      codeBg: l(codeBg, other.codeBg),
      codeHeaderBg: l(codeHeaderBg, other.codeHeaderBg),
      codeBorder: l(codeBorder, other.codeBorder),
      codeText: l(codeText, other.codeText),
      codeKeyword: l(codeKeyword, other.codeKeyword),
      codeString: l(codeString, other.codeString),
      codeComment: l(codeComment, other.codeComment),
      codeNumber: l(codeNumber, other.codeNumber),
      chartPalette: t < 0.5 ? chartPalette : other.chartPalette,
    );
  }
}

extension ZThemeContext on BuildContext {
  ZColors get z => Theme.of(this).extension<ZColors>() ?? ZColors.dark;
  ColorScheme get cs => Theme.of(this).colorScheme;
  TextTheme get tt => Theme.of(this).textTheme;
}

/// Set to false in widget tests (no network for font downloads).
bool useGoogleFonts = true;

/// Space Grotesk display/heading text style integrated with M3 typography.
TextStyle heading(double size, {Color? color, FontWeight weight = FontWeight.w700}) {
  final style = TextStyle(
    fontSize: size,
    fontWeight: weight,
    color: color,
    letterSpacing: size >= 24 ? -0.015 * size : 0,
    height: 1.2,
  );
  return useGoogleFonts ? GoogleFonts.spaceGrotesk(textStyle: style) : style;
}

ThemeData buildTheme(ZColors c, Brightness brightness) {
  final seeded = ColorScheme.fromSeed(
    seedColor: ZColors.seedBrand,
    brightness: brightness,
  );
  final scheme = seeded.copyWith(
    primary: c.brand,
    onPrimary: c.onBrand,
    primaryContainer: c.brandSoft,
    onPrimaryContainer: c.text,
    secondary: c.link,
    secondaryContainer: c.surface2,
    onSecondaryContainer: c.text,
    surface: c.surface,
    onSurface: c.text,
    onSurfaceVariant: c.textMuted,
    surfaceContainerLowest: c.bg,
    surfaceContainerLow: c.sidebar,
    surfaceContainer: c.surface2,
    surfaceContainerHigh: c.surface3,
    surfaceContainerHighest: c.chip,
    outline: c.inputBorder,
    outlineVariant: c.border,
    error: c.errorFg,
    errorContainer: c.errorBg,
    onErrorContainer: c.errorFg,
  );

  final base = ThemeData(
    brightness: brightness,
    useMaterial3: true,
    scaffoldBackgroundColor: c.bg,
    colorScheme: scheme,
    extensions: [c],
  );

  final bodyTheme = (useGoogleFonts ? GoogleFonts.interTextTheme(base.textTheme) : base.textTheme).apply(
    bodyColor: c.text,
    displayColor: c.text,
  );
  final textTheme = bodyTheme.copyWith(
    displaySmall: heading(32, color: c.text),
    headlineMedium: heading(24, color: c.text),
    headlineSmall: heading(20, color: c.text),
    titleLarge: heading(18, color: c.text, weight: FontWeight.w600),
    titleMedium: bodyTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600, color: c.text),
    titleSmall: bodyTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600, color: c.textSecondary),
    bodyMedium: bodyTheme.bodyMedium?.copyWith(color: c.text, height: 1.45),
    bodySmall: bodyTheme.bodySmall?.copyWith(color: c.textMuted),
    labelLarge: bodyTheme.labelLarge?.copyWith(fontWeight: FontWeight.w600),
    labelMedium: bodyTheme.labelMedium?.copyWith(fontWeight: FontWeight.w600, color: c.textMuted),
  );

  return base.copyWith(
    textTheme: textTheme,
    dividerColor: c.border,
    dividerTheme: DividerThemeData(color: c.border, thickness: 1, space: 1),
    cardTheme: CardThemeData(
      color: c.surface,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(ZRadii.lg),
        side: BorderSide(color: c.border),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: c.brand,
        foregroundColor: c.onBrand,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md)),
        minimumSize: const Size(0, 42),
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 10),
        textStyle: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: c.text,
        side: BorderSide(color: c.inputBorder),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md)),
        minimumSize: const Size(0, 42),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
        textStyle: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: c.link,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.sm)),
        textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: c.surface2,
      isDense: true,
      hintStyle: TextStyle(color: c.textFaint, fontSize: 14),
      labelStyle: TextStyle(color: c.textMuted, fontSize: 13.5),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(ZRadii.md), borderSide: BorderSide(color: c.inputBorder)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(ZRadii.md), borderSide: BorderSide(color: c.inputBorder)),
      disabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(ZRadii.md), borderSide: BorderSide(color: c.border)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(ZRadii.md), borderSide: BorderSide(color: c.brand, width: 1.5)),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: c.surface2,
      selectedColor: c.brandSoft,
      side: BorderSide(color: c.border),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.full)),
      labelStyle: TextStyle(color: c.textSecondary, fontSize: 12.5, fontWeight: FontWeight.w500),
    ),
    navigationRailTheme: NavigationRailThemeData(
      backgroundColor: c.sidebar,
      indicatorColor: c.brandSoft,
      selectedIconTheme: IconThemeData(color: c.brand, size: 22),
      unselectedIconTheme: IconThemeData(color: c.navInactive, size: 20),
      selectedLabelTextStyle: TextStyle(color: c.text, fontSize: 13, fontWeight: FontWeight.w600),
      unselectedLabelTextStyle: TextStyle(color: c.navInactive, fontSize: 13, fontWeight: FontWeight.w500),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: c.sidebar,
      indicatorColor: c.brandSoft,
      elevation: 0,
      surfaceTintColor: Colors.transparent,
      iconTheme: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return IconThemeData(color: selected ? c.brand : c.navInactive, size: 22);
      }),
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return TextStyle(
          color: selected ? c.text : c.navInactive,
          fontSize: 11.5,
          fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
        );
      }),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: SegmentedButton.styleFrom(
        backgroundColor: c.surface2,
        selectedBackgroundColor: c.brandSoft,
        foregroundColor: c.textSecondary,
        selectedForegroundColor: c.text,
        side: BorderSide(color: c.border),
      ),
    ),
    tooltipTheme: TooltipThemeData(
      decoration: BoxDecoration(color: c.surface3, borderRadius: BorderRadius.circular(ZRadii.sm), border: Border.all(color: c.border)),
      textStyle: TextStyle(color: c.text, fontSize: 12),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: c.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.lg), side: BorderSide(color: c.border)),
    ),
    popupMenuTheme: PopupMenuThemeData(
      color: c.surface2,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md), side: BorderSide(color: c.border)),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: c.surface3,
      contentTextStyle: TextStyle(color: c.text),
      behavior: SnackBarBehavior.floating,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(ZRadii.md), side: BorderSide(color: c.border)),
    ),
    checkboxTheme: CheckboxThemeData(
      fillColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? c.brand : Colors.transparent),
      checkColor: WidgetStatePropertyAll(c.onBrand),
      side: BorderSide(color: c.inputBorder, width: 1.5),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? c.onBrand : c.textMuted),
      trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? c.brand : c.surface3),
      trackOutlineColor: WidgetStateProperty.all(c.border),
    ),
    progressIndicatorTheme: ProgressIndicatorThemeData(color: c.brand, linearTrackColor: c.surface2),
    scrollbarTheme: ScrollbarThemeData(
      thumbColor: WidgetStateProperty.all(c.inputBorder),
      thickness: WidgetStateProperty.all(8),
      radius: const Radius.circular(4),
    ),
  );
}
