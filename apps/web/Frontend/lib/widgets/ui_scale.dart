import 'dart:math' as math;

import 'package:flutter/material.dart';

/// Scales the whole UI (text, spacing, controls) with the window, so large
/// screens don't show tiny widgets surrounded by empty space.
///
/// The layout is designed at 1440×900. On a bigger window everything is
/// drawn larger by the same factor; on smaller windows the layout reflows at
/// 1× instead of shrinking, so text never gets smaller than designed.
class UiScale extends StatelessWidget {
  const UiScale({super.key, required this.child});
  final Widget child;

  static const designSize = Size(1440, 900);
  static const maxFactor = 2.2;

  static double factorFor(Size s) {
    if (s.isEmpty) return 1;
    final f = math.min(s.width / designSize.width, s.height / designSize.height);
    return f.clamp(1.0, maxFactor);
  }

  @override
  Widget build(BuildContext context) {
    final mq = MediaQuery.of(context);
    final f = factorFor(mq.size);
    if (f == 1) return child;
    final virtual = Size(mq.size.width / f, mq.size.height / f);
    return MediaQuery(
      data: mq.copyWith(
        size: virtual,
        devicePixelRatio: mq.devicePixelRatio * f,
        padding: mq.padding / f,
        viewPadding: mq.viewPadding / f,
        viewInsets: mq.viewInsets / f,
      ),
      child: ClipRect(
        child: Transform.scale(
          scale: f,
          alignment: Alignment.topLeft,
          child: OverflowBox(
            alignment: Alignment.topLeft,
            minWidth: virtual.width,
            maxWidth: virtual.width,
            minHeight: virtual.height,
            maxHeight: virtual.height,
            child: child,
          ),
        ),
      ),
    );
  }
}
