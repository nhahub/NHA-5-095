import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/theme.dart';
import 'common.dart';

/// Safe, zero-dependency GitHub-Flavored Markdown + LaTeX Math + Syntax-Highlighted
/// Code Block renderer built for streaming and persisted PipeMind AI responses.
///
/// Security guarantees:
/// - Raw HTML tags are never parsed or executed.
/// - Links are strictly validated to `http://` or `https://` before opening.
/// - Code blocks are strictly read-only with manual copy only.
class MarkdownRenderer extends StatelessWidget {
  const MarkdownRenderer(
    this.data, {
    super.key,
    this.textColor,
    this.fontSize = 14.5,
    this.compact = false,
  });

  final String data;
  final Color? textColor;
  final double fontSize;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final blocks = _parseMarkdownBlocks(data);
    if (blocks.isEmpty) return const SizedBox.shrink();
    return SelectionArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (var i = 0; i < blocks.length; i++) ...[
            if (i > 0) SizedBox(height: compact ? 6 : 10),
            _buildBlock(context, blocks[i]),
          ],
        ],
      ),
    );
  }

  Widget _buildBlock(BuildContext context, _MdBlock block) {
    final z = context.z;
    final baseColor = textColor ?? z.text;
    final baseStyle = TextStyle(color: baseColor, fontSize: fontSize, height: 1.55);

    switch (block) {
      case _MdHeading(:final level, :final text):
        final size = switch (level) {
          1 => fontSize + 7,
          2 => fontSize + 4.5,
          3 => fontSize + 2.5,
          4 => fontSize + 1,
          _ => fontSize,
        };
        final style = heading(size, color: baseColor, weight: level <= 2 ? FontWeight.w700 : FontWeight.w600);
        return Padding(
          padding: EdgeInsets.only(top: level <= 2 ? 6 : 3, bottom: 2),
          child: Text.rich(TextSpan(style: style, children: _buildInlineSpans(context, text, style))),
        );

      case _MdHorizontalRule():
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Divider(height: 1, color: z.border),
        );

      case _MdCodeBlock(:final language, :final code, :final unclosed):
        return _CodeBlockView(language: language, code: code, streaming: unclosed);

      case _MdMathBlock(:final tex):
        return Container(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          decoration: BoxDecoration(
            color: z.surface2,
            borderRadius: BorderRadius.circular(ZRadii.md),
            border: Border.all(color: z.border),
          ),
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: SelectableText(
              formatLatexMath(tex),
              style: TextStyle(
                color: baseColor,
                fontSize: fontSize + 0.5,
                fontFamily: 'monospace',
                fontStyle: FontStyle.italic,
                height: 1.4,
              ),
            ),
          ),
        );

      case _MdBlockquote(:final lines):
        return Container(
          padding: const EdgeInsets.fromLTRB(14, 8, 12, 8),
          decoration: BoxDecoration(
            color: z.surface2.withValues(alpha: 0.6),
            border: Border(left: BorderSide(color: z.brand, width: 3)),
            borderRadius: const BorderRadius.horizontal(right: Radius.circular(ZRadii.sm)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (var i = 0; i < lines.length; i++) ...[
                if (i > 0) const SizedBox(height: 4),
                Text.rich(TextSpan(style: baseStyle.copyWith(color: z.textSecondary), children: _buildInlineSpans(context, lines[i], baseStyle.copyWith(color: z.textSecondary)))),
              ],
            ],
          ),
        );

      case _MdList(:final items):
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final item in items)
              Padding(
                padding: EdgeInsets.only(left: (item.depth * 18.0).clamp(0, 72), bottom: 4),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: item.ordered ? 26 : 18,
                      child: item.checked != null
                          ? Icon(
                              item.checked! ? Icons.check_box_rounded : Icons.check_box_outline_blank_rounded,
                              size: 16,
                              color: item.checked! ? z.successFg : z.textMuted,
                            )
                          : Text(
                              item.ordered ? '${item.number}.' : '•',
                              style: baseStyle.copyWith(color: z.link, fontWeight: FontWeight.w700),
                            ),
                    ),
                    Expanded(
                      child: Text.rich(TextSpan(style: baseStyle, children: _buildInlineSpans(context, item.text, baseStyle))),
                    ),
                  ],
                ),
              ),
          ],
        );

      case _MdTable(:final headers, :final alignments, :final rows):
        return Container(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(ZRadii.md),
            border: Border.all(color: z.border),
          ),
          clipBehavior: Clip.antiAlias,
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowColor: WidgetStatePropertyAll(z.surface2),
              dataRowMinHeight: 38,
              dataRowMaxHeight: 56,
              horizontalMargin: 14,
              columnSpacing: 20,
              dividerThickness: 1,
              columns: [
                for (var c = 0; c < headers.length; c++)
                  DataColumn(
                    numeric: c < alignments.length && alignments[c] == TextAlign.right,
                    label: Text.rich(
                      TextSpan(
                        style: TextStyle(color: z.text, fontSize: fontSize - 1, fontWeight: FontWeight.w700),
                        children: _buildInlineSpans(context, headers[c], TextStyle(color: z.text, fontSize: fontSize - 1, fontWeight: FontWeight.w700)),
                      ),
                    ),
                  ),
              ],
              rows: [
                for (final r in rows)
                  DataRow(
                    cells: [
                      for (var c = 0; c < headers.length; c++)
                        DataCell(
                          Text.rich(
                            TextSpan(
                              style: TextStyle(color: z.textSecondary, fontSize: fontSize - 1),
                              children: _buildInlineSpans(
                                context,
                                c < r.length ? r[c] : '',
                                TextStyle(color: z.textSecondary, fontSize: fontSize - 1),
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        );

      case _MdParagraph(:final text):
        return Text.rich(TextSpan(style: baseStyle, children: _buildInlineSpans(context, text, baseStyle)));
    }
  }

  List<InlineSpan> _buildInlineSpans(BuildContext context, String input, TextStyle base) {
    final z = context.z;
    final spans = <InlineSpan>[];
    var i = 0;

    void addPlain(String s) {
      if (s.isEmpty) return;
      spans.add(TextSpan(text: s));
    }

    while (i < input.length) {
      // Escaped character: \*, \_, \`, \\, \$
      if (input[i] == '\\' && i + 1 < input.length) {
        final next = input[i + 1];
        if (r'\`*_{}[]()#+-.!~$|<>'.contains(next)) {
          addPlain(next);
          i += 2;
          continue;
        }
      }

      // Inline code: `code`
      if (input[i] == '`') {
        final end = input.indexOf('`', i + 1);
        if (end > i + 1) {
          final code = input.substring(i + 1, end);
          spans.add(WidgetSpan(
            alignment: PlaceholderAlignment.baseline,
            baseline: TextBaseline.alphabetic,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
              margin: const EdgeInsets.symmetric(horizontal: 1),
              decoration: BoxDecoration(
                color: z.codeBg,
                borderRadius: BorderRadius.circular(ZRadii.xs),
                border: Border.all(color: z.codeBorder),
              ),
              child: Text(
                code,
                style: TextStyle(
                  color: z.codeText,
                  fontFamily: 'monospace',
                  fontSize: (base.fontSize ?? 14) - 1,
                ),
              ),
            ),
          ));
          i = end + 1;
          continue;
        }
      }

      // Inline math: $...$ or \(...\)
      if (input[i] == '\$' && (i == 0 || input[i - 1] != '\\')) {
        if (i + 1 < input.length && input[i + 1] != ' ') {
          final end = _findClosingDollar(input, i + 1);
          if (end > i + 1) {
            final tex = input.substring(i + 1, end);
            spans.add(TextSpan(
              text: formatLatexMath(tex),
              style: base.copyWith(
                fontFamily: 'monospace',
                fontStyle: FontStyle.italic,
                color: z.infoFg,
              ),
            ));
            i = end + 1;
            continue;
          }
        }
      }
      if (input.startsWith(r'\(', i)) {
        final end = input.indexOf(r'\)', i + 2);
        if (end > i + 2) {
          final tex = input.substring(i + 2, end);
          spans.add(TextSpan(
            text: formatLatexMath(tex),
            style: base.copyWith(fontFamily: 'monospace', fontStyle: FontStyle.italic, color: z.infoFg),
          ));
          i = end + 2;
          continue;
        }
      }

      // Markdown link: [label](url)
      if (input[i] == '[') {
        final m = RegExp(r'^\[([^\]]+)\]\(([^)\s]+)\)').firstMatch(input.substring(i));
        if (m != null) {
          final label = m.group(1)!;
          final rawUrl = m.group(2)!;
          final safeUri = safeExternalUri(rawUrl);
          if (safeUri != null) {
            spans.add(TextSpan(
              text: label,
              style: base.copyWith(color: z.link, decoration: TextDecoration.underline, fontWeight: FontWeight.w500),
              recognizer: TapGestureRecognizer()
                ..onTap = () => launchUrl(safeUri, mode: LaunchMode.externalApplication),
            ));
          } else {
            // Unsafe scheme (e.g. javascript:, data:) rendered inert as plain text
            spans.add(TextSpan(text: label, style: base));
          }
          i += m.end;
          continue;
        }
      }

      // Bold + italic: ***text***
      if (input.startsWith('***', i)) {
        final end = input.indexOf('***', i + 3);
        if (end > i + 3) {
          spans.add(TextSpan(
            style: base.copyWith(fontWeight: FontWeight.w700, fontStyle: FontStyle.italic),
            children: _buildInlineSpans(context, input.substring(i + 3, end), base.copyWith(fontWeight: FontWeight.w700, fontStyle: FontStyle.italic)),
          ));
          i = end + 3;
          continue;
        }
      }

      // Bold: **text** or __text__
      if (input.startsWith('**', i) || input.startsWith('__', i)) {
        final marker = input.substring(i, i + 2);
        final end = input.indexOf(marker, i + 2);
        if (end > i + 2) {
          final boldStyle = base.copyWith(fontWeight: FontWeight.w700);
          spans.add(TextSpan(
            style: boldStyle,
            children: _buildInlineSpans(context, input.substring(i + 2, end), boldStyle),
          ));
          i = end + 2;
          continue;
        }
      }

      // Strikethrough: ~~text~~
      if (input.startsWith('~~', i)) {
        final end = input.indexOf('~~', i + 2);
        if (end > i + 2) {
          final strikeStyle = base.copyWith(decoration: TextDecoration.lineThrough, color: z.textMuted);
          spans.add(TextSpan(
            style: strikeStyle,
            children: _buildInlineSpans(context, input.substring(i + 2, end), strikeStyle),
          ));
          i = end + 2;
          continue;
        }
      }

      // Italic: *text* or _text_
      if (input[i] == '*' || (input[i] == '_' && (i == 0 || input[i - 1] == ' '))) {
        final ch = input[i];
        final end = input.indexOf(ch, i + 1);
        if (end > i + 1 && input[i + 1] != ' ' && input[end - 1] != ' ') {
          final itStyle = base.copyWith(fontStyle: FontStyle.italic);
          spans.add(TextSpan(
            style: itStyle,
            children: _buildInlineSpans(context, input.substring(i + 1, end), itStyle),
          ));
          i = end + 1;
          continue;
        }
      }

      // Advance one plain character until the next special token
      final nextSpecial = _nextSpecialIndex(input, i + 1);
      addPlain(input.substring(i, nextSpecial));
      i = nextSpecial;
    }

    return spans;
  }

  static int _findClosingDollar(String s, int start) {
    for (var idx = start; idx < s.length; idx++) {
      if (s[idx] == '\n') return -1;
      if (s[idx] == '\$' && s[idx - 1] != '\\' && s[idx - 1] != ' ') {
        if (idx + 1 < s.length && RegExp(r'[0-9]').hasMatch(s[idx + 1])) continue;
        return idx;
      }
    }
    return -1;
  }

  static int _nextSpecialIndex(String s, int from) {
    for (var idx = from; idx < s.length; idx++) {
      final c = s[idx];
      if (c == '\\' || c == '`' || c == '*' || c == '_' || c == '~' || c == '[' || c == '\$') {
        return idx;
      }
    }
    return s.length;
  }
}

/// Validates external URLs strictly to http/https schemes.
Uri? safeExternalUri(String raw) {
  final uri = Uri.tryParse(raw.trim());
  if (uri == null || !uri.hasScheme) return null;
  final scheme = uri.scheme.toLowerCase();
  if (scheme != 'http' && scheme != 'https') return null;
  if (uri.host.isEmpty) return null;
  return uri;
}

/// Converts common LaTeX expressions into clean readable mathematical notation.
String formatLatexMath(String raw) {
  var t = raw.trim();
  // Fractions: \frac{a}{b} -> (a)/(b)
  final fracRe = RegExp(r'\\frac\{([^{}]+)\}\{([^{}]+)\}');
  while (fracRe.hasMatch(t)) {
    t = t.replaceAllMapped(fracRe, (m) => '(${m.group(1)})/(${m.group(2)})');
  }
  final sqrtRe = RegExp(r'\\sqrt\{([^{}]+)\}');
  while (sqrtRe.hasMatch(t)) {
    t = t.replaceAllMapped(sqrtRe, (m) => '√(${m.group(1)})');
  }
  const replacements = <String, String>{
    r'\alpha': 'α',
    r'\beta': 'β',
    r'\gamma': 'γ',
    r'\delta': 'δ',
    r'\epsilon': 'ε',
    r'\theta': 'θ',
    r'\lambda': 'λ',
    r'\mu': 'μ',
    r'\sigma': 'σ',
    r'\Sigma': 'Σ',
    r'\pi': 'π',
    r'\phi': 'φ',
    r'\omega': 'ω',
    r'\sum': '∑',
    r'\prod': '∏',
    r'\int': '∫',
    r'\infty': '∞',
    r'\approx': '≈',
    r'\neq': '≠',
    r'\ne': '≠',
    r'\leq': '≤',
    r'\le': '≤',
    r'\geq': '≥',
    r'\ge': '≥',
    r'\times': '×',
    r'\cdot': '·',
    r'\pm': '±',
    r'\div': '÷',
    r'\rightarrow': '→',
    r'\to': '→',
    r'\leftarrow': '←',
    r'\in': '∈',
    r'\forall': '∀',
    r'\exists': '∃',
    r'\left': '',
    r'\right': '',
    r'\text': '',
    r'\mathrm': '',
  };
  for (final entry in replacements.entries) {
    t = t.replaceAll(entry.key, entry.value);
  }
  t = t.replaceAll(RegExp(r'\s+'), ' ').trim();
  return t;
}

// ───────── Block AST & Parser (streaming-safe) ─────────

sealed class _MdBlock {}

class _MdHeading extends _MdBlock {
  _MdHeading(this.level, this.text);
  final int level;
  final String text;
}

class _MdHorizontalRule extends _MdBlock {}

class _MdCodeBlock extends _MdBlock {
  _MdCodeBlock(this.language, this.code, {this.unclosed = false});
  final String language;
  final String code;
  final bool unclosed;
}

class _MdMathBlock extends _MdBlock {
  _MdMathBlock(this.tex);
  final String tex;
}

class _MdBlockquote extends _MdBlock {
  _MdBlockquote(this.lines);
  final List<String> lines;
}

class _MdListItem {
  _MdListItem({required this.depth, required this.ordered, required this.number, required this.text, this.checked});
  final int depth;
  final bool ordered;
  final int number;
  final String text;
  final bool? checked;
}

class _MdList extends _MdBlock {
  _MdList(this.items);
  final List<_MdListItem> items;
}

class _MdTable extends _MdBlock {
  _MdTable(this.headers, this.alignments, this.rows);
  final List<String> headers;
  final List<TextAlign> alignments;
  final List<List<String>> rows;
}

class _MdParagraph extends _MdBlock {
  _MdParagraph(this.text);
  final String text;
}

List<_MdBlock> _parseMarkdownBlocks(String markdown) {
  final lines = markdown.replaceAll('\r\n', '\n').split('\n');
  final blocks = <_MdBlock>[];
  var i = 0;

  while (i < lines.length) {
    final raw = lines[i];
    final trimmed = raw.trim();

    if (trimmed.isEmpty) {
      i++;
      continue;
    }

    // Fenced code block (``` or ~~~) — tolerates unclosed fences during streaming!
    final fenceMatch = RegExp(r'^(`{3,}|~{3,})\s*([a-zA-Z0-9_+\-#.]*).*$').firstMatch(trimmed);
    if (fenceMatch != null) {
      final fence = fenceMatch.group(1)!;
      final lang = fenceMatch.group(2)!.trim();
      final codeLines = <String>[];
      var closed = false;
      i++;
      while (i < lines.length) {
        if (lines[i].trim().startsWith(fence[0] * fence.length)) {
          closed = true;
          i++;
          break;
        }
        codeLines.add(lines[i]);
        i++;
      }
      blocks.add(_MdCodeBlock(lang, codeLines.join('\n'), unclosed: !closed));
      continue;
    }

    // Display math block: $$ ... $$ or \[ ... \]
    if (trimmed.startsWith(r'$$') || trimmed.startsWith(r'\[')) {
      final endToken = trimmed.startsWith(r'$$') ? r'$$' : r'\]';
      final startLen = 2;
      if (trimmed.length > startLen && trimmed.endsWith(endToken)) {
        blocks.add(_MdMathBlock(trimmed.substring(startLen, trimmed.length - startLen).trim()));
        i++;
        continue;
      }
      final mathLines = <String>[if (trimmed.length > startLen) trimmed.substring(startLen)];
      i++;
      while (i < lines.length) {
        final cur = lines[i].trim();
        if (cur.endsWith(endToken)) {
          final prefix = cur.substring(0, cur.length - endToken.length);
          if (prefix.isNotEmpty) mathLines.add(prefix);
          i++;
          break;
        }
        mathLines.add(lines[i]);
        i++;
      }
      blocks.add(_MdMathBlock(mathLines.join('\n').trim()));
      continue;
    }

    // Heading: # .. ######
    final headingMatch = RegExp(r'^(#{1,6})\s+(.+)$').firstMatch(trimmed);
    if (headingMatch != null) {
      blocks.add(_MdHeading(headingMatch.group(1)!.length, headingMatch.group(2)!.trim()));
      i++;
      continue;
    }

    // Horizontal rule
    if (RegExp(r'^(\*{3,}|-{3,}|_{3,})$').hasMatch(trimmed)) {
      blocks.add(_MdHorizontalRule());
      i++;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      final quoteLines = <String>[];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.add(lines[i].trim().replaceFirst(RegExp(r'^>\s?'), ''));
        i++;
      }
      blocks.add(_MdBlockquote(quoteLines));
      continue;
    }

    // GFM Table: header row + separator row
    if (i + 1 < lines.length && trimmed.contains('|') && _isTableSeparator(lines[i + 1].trim())) {
      final headers = _splitTableRow(trimmed);
      final alignments = _parseTableAlignments(lines[i + 1].trim());
      i += 2;
      final rows = <List<String>>[];
      while (i < lines.length) {
        final rowLine = lines[i].trim();
        if (rowLine.isEmpty || !rowLine.contains('|')) break;
        rows.add(_splitTableRow(rowLine));
        i++;
      }
      blocks.add(_MdTable(headers, alignments, rows));
      continue;
    }

    // Unordered or ordered list (including nested indentation)
    final listStart = _matchListLine(raw);
    if (listStart != null) {
      final items = <_MdListItem>[];
      while (i < lines.length) {
        final cur = lines[i];
        if (cur.trim().isEmpty) break;
        final m = _matchListLine(cur);
        if (m == null) break;
        items.add(m);
        i++;
      }
      blocks.add(_MdList(items));
      continue;
    }

    // Paragraph (coalesces consecutive plain lines until blank or next block)
    final paraLines = <String>[raw.trimRight()];
    i++;
    while (i < lines.length) {
      final next = lines[i];
      final nt = next.trim();
      if (nt.isEmpty) break;
      if (nt.startsWith('```') ||
          nt.startsWith('~~~') ||
          nt.startsWith('>') ||
          nt.startsWith(r'$$') ||
          RegExp(r'^#{1,6}\s+').hasMatch(nt) ||
          RegExp(r'^(\*{3,}|-{3,}|_{3,})$').hasMatch(nt) ||
          _matchListLine(next) != null ||
          (i + 1 < lines.length && nt.contains('|') && _isTableSeparator(lines[i + 1].trim()))) {
        break;
      }
      paraLines.add(nt);
      i++;
    }
    blocks.add(_MdParagraph(paraLines.join(' ')));
  }

  return blocks;
}

_MdListItem? _matchListLine(String raw) {
  final m = RegExp(r'^(\s*)(?:([-*+•])|(\d+)[.)])\s+(.*)$').firstMatch(raw);
  if (m == null) return null;
  final indent = m.group(1)!.length;
  final depth = indent ~/ 2;
  final ordered = m.group(3) != null;
  final numVal = ordered ? (int.tryParse(m.group(3)!) ?? 1) : 0;
  var text = m.group(4)!.trim();
  bool? checked;
  if (!ordered) {
    final task = RegExp(r'^\[( |x|X)\]\s+(.*)$').firstMatch(text);
    if (task != null) {
      checked = task.group(1)!.toLowerCase() == 'x';
      text = task.group(2)!;
    }
  }
  return _MdListItem(depth: depth, ordered: ordered, number: numVal, text: text, checked: checked);
}

bool _isTableSeparator(String line) {
  if (!line.contains('-')) return false;
  final cleaned = line.replaceAll('|', '').replaceAll(':', '').replaceAll('-', '').trim();
  return cleaned.isEmpty;
}

List<String> _splitTableRow(String line) {
  var s = line.trim();
  if (s.startsWith('|')) s = s.substring(1);
  if (s.endsWith('|')) s = s.substring(0, s.length - 1);
  return s.split('|').map((c) => c.trim()).toList();
}

List<TextAlign> _parseTableAlignments(String line) {
  return _splitTableRow(line).map((cell) {
    final c = cell.trim();
    if (c.startsWith(':') && c.endsWith(':')) return TextAlign.center;
    if (c.endsWith(':')) return TextAlign.right;
    return TextAlign.left;
  }).toList();
}

// ───────── Code Block Widget with Language Badge, Syntax Highlight & Copy ─────────

class _CodeBlockView extends StatelessWidget {
  const _CodeBlockView({required this.language, required this.code, this.streaming = false});
  final String language;
  final String code;
  final bool streaming;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final label = language.isEmpty ? 'code' : language;
    return Container(
      decoration: BoxDecoration(
        color: z.codeBg,
        borderRadius: BorderRadius.circular(ZRadii.md),
        border: Border.all(color: z.codeBorder),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            decoration: BoxDecoration(
              color: z.codeHeaderBg,
              border: Border(bottom: BorderSide(color: z.codeBorder)),
            ),
            child: Row(children: [
              Text(
                label.toUpperCase(),
                style: TextStyle(color: z.textMuted, fontSize: 11.5, fontFamily: 'monospace', fontWeight: FontWeight.w600),
              ),
              if (streaming) ...[
                const SizedBox(width: 8),
                const Text('Streaming...', style: TextStyle(fontSize: 11)),
              ],
              const Spacer(),
              InkWell(
                borderRadius: BorderRadius.circular(ZRadii.xs),
                onTap: () {
                  Clipboard.setData(ClipboardData(text: code));
                  toast(context, 'Code copied to clipboard');
                },
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    Icon(Icons.copy_rounded, size: 14, color: z.textMuted),
                    const SizedBox(width: 4),
                    Text('Copy', style: TextStyle(color: z.textMuted, fontSize: 11.5, fontWeight: FontWeight.w600)),
                  ]),
                ),
              ),
            ]),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.all(14),
            child: SelectableText.rich(
              _highlightCode(code, label.toLowerCase(), z),
              style: TextStyle(
                color: z.codeText,
                fontFamily: 'monospace',
                fontSize: 13,
                height: 1.5,
              ),
            ),
          ),
        ],
      ),
    );
  }

  TextSpan _highlightCode(String src, String lang, ZColors z) {
    const keywords = {
      'def', 'class', 'import', 'from', 'as', 'return', 'if', 'elif', 'else', 'for', 'while', 'in', 'not', 'and', 'or',
      'try', 'except', 'finally', 'with', 'yield', 'async', 'await', 'lambda', 'True', 'False', 'None',
      'SELECT', 'FROM', 'WHERE', 'GROUP', 'BY', 'ORDER', 'LIMIT', 'JOIN', 'ON', 'AS', 'AND', 'OR', 'COUNT', 'SUM', 'AVG',
      'select', 'where', 'group', 'by', 'order', 'limit', 'join', 'on',
      'final', 'const', 'var', 'void', 'switch', 'case', 'break', 'continue', 'true', 'false', 'null',
      'function', 'let', 'export',
    };
    final tokenRe = RegExp(
      r'''(#[^\n]*|//[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)''',
    );
    final spans = <TextSpan>[];
    var pos = 0;
    for (final m in tokenRe.allMatches(src)) {
      if (m.start > pos) spans.add(TextSpan(text: src.substring(pos, m.start)));
      final tok = m.group(0)!;
      Color? color;
      FontWeight? weight;
      if (tok.startsWith('#') || tok.startsWith('//')) {
        color = z.codeComment;
      } else if (tok.startsWith('"') || tok.startsWith("'")) {
        color = z.codeString;
      } else if (RegExp(r'^\d').hasMatch(tok)) {
        color = z.codeNumber;
      } else if (keywords.contains(tok)) {
        color = z.codeKeyword;
        weight = FontWeight.w600;
      }
      spans.add(TextSpan(
        text: tok,
        style: color != null ? TextStyle(color: color, fontWeight: weight) : null,
      ));
      pos = m.end;
    }
    if (pos < src.length) spans.add(TextSpan(text: src.substring(pos)));
    return TextSpan(children: spans);
  }
}
