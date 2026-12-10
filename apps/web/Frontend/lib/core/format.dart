String _group(String digits) {
  final b = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) b.write(',');
    b.write(digits[i]);
  }
  return b.toString();
}

/// 12480 → "12,480"
String fmtInt(num? v) {
  if (v == null || v.isNaN) return '—';
  final neg = v < 0;
  final s = _group(v.abs().round().toString());
  return neg ? '-$s' : s;
}

/// 8450000 → "8.45M", 742000 → "742K"
String fmtCompact(num? v, {int decimals = 2}) {
  if (v == null || v.isNaN) return '—';
  final a = v.abs();
  String trim(String s) => s.contains('.') ? s.replaceFirst(RegExp(r'\.?0+$'), '') : s;
  if (a >= 1e9) return '${trim((v / 1e9).toStringAsFixed(decimals))}B';
  if (a >= 1e6) return '${trim((v / 1e6).toStringAsFixed(decimals))}M';
  if (a >= 1e4) return '${trim((v / 1e3).toStringAsFixed(a >= 1e5 ? 0 : 1))}K';
  if (a >= 100) return fmtInt(v);
  return trim(v.toStringAsFixed(decimals));
}

String fmtNum(num? v, {int decimals = 1}) {
  if (v == null || v.isNaN || v.isInfinite) return '—';
  if (v.abs() >= 1000) return fmtInt(v);
  final s = v.toStringAsFixed(decimals);
  return s.contains('.') ? s.replaceFirst(RegExp(r'\.?0+$'), '') : s;
}

String fmtPct(num? v, {int decimals = 1}) => (v == null || v.isNaN || v.isInfinite) ? '—' : '${v.toStringAsFixed(decimals)}%';

String fmtBytes(int bytes) {
  if (bytes >= 1024 * 1024) return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  if (bytes >= 1024) return '${(bytes / 1024).toStringAsFixed(0)} KB';
  return '$bytes B';
}

String fmtSigned(num v, {String suffix = '%', int decimals = 1}) => '${v >= 0 ? '+' : ''}${v.toStringAsFixed(decimals)}$suffix';

const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

String monthShort(int m) => _months[(m - 1) % 12];

String fmtDate(DateTime? d) => d == null ? '—' : '${d.day} ${monthShort(d.month)} ${d.year}';

String fmtDateTime(DateTime? d) {
  if (d == null) return '—';
  final hh = d.hour.toString().padLeft(2, '0');
  final mm = d.minute.toString().padLeft(2, '0');
  return '${fmtDate(d)}, $hh:$mm';
}

/// "2 hours ago", "Yesterday", "3 days ago", "Last week"
String fmtRelative(DateTime? d) {
  if (d == null) return '—';
  final diff = DateTime.now().difference(d);
  if (diff.inMinutes < 1) return 'Just now';
  if (diff.inMinutes < 60) return '${diff.inMinutes} min ago';
  if (diff.inHours < 24) return diff.inHours == 1 ? '1 hour ago' : '${diff.inHours} hours ago';
  if (diff.inDays == 1) return 'Yesterday';
  if (diff.inDays < 7) return '${diff.inDays} days ago';
  if (diff.inDays < 14) return 'Last week';
  return fmtDate(d);
}

String greeting() {
  final h = DateTime.now().hour;
  if (h < 12) return 'Good morning';
  if (h < 18) return 'Good afternoon';
  return 'Good evening';
}
