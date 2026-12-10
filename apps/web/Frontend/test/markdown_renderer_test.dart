import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:project_de_finale_desktop_app/core/theme.dart';
import 'package:project_de_finale_desktop_app/widgets/markdown_renderer.dart';

void main() {
  setUp(() => useGoogleFonts = false);

  Widget wrap(Widget child, {ThemeData? theme}) => MaterialApp(
        theme: theme ?? buildTheme(ZColors.light, Brightness.light),
        home: Scaffold(body: SingleChildScrollView(child: child)),
      );

  testWidgets('renders headings, emphasis, lists, blockquotes, tables, code blocks, and math', (tester) async {
    const md = r'''
# Cohort Analysis

Summary with **bold**, *italic*, ~~deprecated~~, `inline_code`, and inline math \$E = mc^2\$.

> Grounded in 1,200 validated patient observations.

---

- Unordered item
  - Nested bullet
1. Ordered step
- [x] Verified metric

| Metric | Value | Notes |
|---|---:|---|
| ROC-AUC | 0.914 | Validation |
| F1 | 0.872 | Held-out |

\$\$
\\frac{\\alpha + \\beta}{2} \\le 1.0
\$\$

```python
def score(x):
    return x * 2
```
''';

    await tester.pumpWidget(wrap(const MarkdownRenderer(md)));
    expect(find.textContaining('Cohort Analysis'), findsOneWidget);
    expect(find.textContaining('ROC-AUC'), findsOneWidget);
    expect(find.text('PYTHON'), findsOneWidget);
    expect(find.text('Copy'), findsOneWidget);
  });

  testWidgets('handles incomplete streaming code fence gracefully without crashing', (tester) async {
    const partial = '''
Calculating metric...

```sql
SELECT cohort, COUNT(*)
FROM observations
''';
    await tester.pumpWidget(wrap(const MarkdownRenderer(partial)));
    expect(find.text('SQL'), findsOneWidget);
    expect(find.text('Streaming...'), findsOneWidget);
  });

  testWidgets('dark theme renders cleanly and blocks unsafe links', (tester) async {
    expect(safeExternalUri('https://pipemind.duckdns.org/docs'), isNotNull);
    expect(safeExternalUri('http://localhost:8080'), isNotNull);
    expect(safeExternalUri('javascript:alert(1)'), isNull);
    expect(safeExternalUri('file:///etc/passwd'), isNull);
    expect(safeExternalUri('data:text/html,<script>alert(1)</script>'), isNull);

    await tester.pumpWidget(wrap(
      const MarkdownRenderer('[Click safely](https://example.org) and [bad](javascript:alert(1)) <script>alert(1)</script>'),
      theme: buildTheme(ZColors.dark, Brightness.dark),
    ));
    expect(find.textContaining('Click safely'), findsOneWidget);
  });

  test('formatLatexMath converts common Greek symbols, superscripts, and operators', () {
    final rendered = formatLatexMath(r'\alpha + \beta \times x^2 \le \infty');
    expect(rendered, contains('α'));
    expect(rendered, contains('β'));
    expect(rendered, contains('≤'));
    expect(rendered, contains('∞'));
  });
}
