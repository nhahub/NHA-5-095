import '../models/models.dart';

/// Strips any legacy `[module:sales]` / `[module:hr]` / `[module:marketing]` prefix
/// stored in older dataset descriptions so UI displays clean text.
final _legacyModuleTagRe = RegExp(r'^\[module:\w+\]\s*');

String stripModuleTag(String? description) =>
    description == null ? '' : description.replaceFirst(_legacyModuleTagRe, '').trim();

/// User-overridable column roles for exploring any structured dataset.
class AnalysisConfig {
  const AnalysisConfig({
    this.dateColumn,
    this.groupByColumn,
    this.measureColumns = const [],
    this.targetColumn,
  });

  final String? dateColumn;
  final String? groupByColumn;
  final List<String> measureColumns;
  final String? targetColumn;

  Map<String, dynamic> toJson() => {
        'dateColumn': dateColumn,
        'groupByColumn': groupByColumn,
        'measureColumns': measureColumns,
        'targetColumn': targetColumn,
      };

  factory AnalysisConfig.fromJson(Map<String, dynamic> j) => AnalysisConfig(
        dateColumn: j['dateColumn']?.toString(),
        groupByColumn: j['groupByColumn']?.toString(),
        measureColumns: (j['measureColumns'] as List? ?? []).map((e) => e.toString()).toList(),
        targetColumn: j['targetColumn']?.toString(),
      );

  AnalysisConfig copyWith({
    String? Function()? dateColumn,
    String? Function()? groupByColumn,
    List<String>? measureColumns,
    String? Function()? targetColumn,
  }) =>
      AnalysisConfig(
        dateColumn: dateColumn != null ? dateColumn() : this.dateColumn,
        groupByColumn: groupByColumn != null ? groupByColumn() : this.groupByColumn,
        measureColumns: measureColumns ?? this.measureColumns,
        targetColumn: targetColumn != null ? targetColumn() : this.targetColumn,
      );
}

/// Deterministic, domain-independent inspector that discovers column roles
/// and analytical possibilities from any [DatasetProfile] + optional [DatasetRecommendations].
class DatasetInspector {
  DatasetInspector(this.profile, {this.recommendations});

  final DatasetProfile profile;
  final DatasetRecommendations? recommendations;

  List<ColumnProfile> get numericColumns =>
      profile.columns.where((c) => c.isNumeric && c.semanticRole != 'identifier' && !c.isConstant).toList();

  List<ColumnProfile> get allNumericColumns => profile.columns.where((c) => c.isNumeric).toList();

  List<ColumnProfile> get dateColumns => profile.columns
      .where((c) => c.type.toLowerCase() == 'datetime' || c.semanticRole == 'datetime')
      .toList();

  List<ColumnProfile> get categoricalDimensions => profile.columns
      .where((c) =>
          !c.isNumeric &&
          c.semanticRole != 'datetime' &&
          c.type.toLowerCase() != 'datetime' &&
          c.semanticRole != 'identifier' &&
          !c.isConstant &&
          c.uniqueCount >= 2 &&
          c.uniqueCount <= 50)
      .toList();

  List<ColumnProfile> get identifierColumns =>
      profile.columns.where((c) => c.semanticRole == 'identifier').toList();

  AnalysisConfig suggestDefaultConfig() {
    final defaults = recommendations?.suggestedDefaults;
    final dateCol = (defaults?['date_column'] as String?) ??
        (dateColumns.isNotEmpty ? dateColumns.first.name : null);
    final groupCol = (defaults?['group_by'] as String?) ??
        (categoricalDimensions.isNotEmpty ? categoricalDimensions.first.name : null);
    final rawMeasures = (defaults?['value_columns'] as List?)?.map((e) => e.toString()).toList() ?? [];
    final measures = rawMeasures.isNotEmpty
        ? rawMeasures.where((c) => profile.column(c)?.isNumeric ?? false).toList()
        : numericColumns.take(5).map((c) => c.name).toList();
    final target = recommendations?.candidateTargets.firstOrNull?.column;

    return AnalysisConfig(
      dateColumn: dateCol,
      groupByColumn: groupCol,
      measureColumns: measures.isNotEmpty ? measures : allNumericColumns.take(5).map((c) => c.name).toList(),
      targetColumn: target,
    );
  }

  /// Domain-independent Copilot question chips tailored to the dataset's actual columns.
  List<String> suggestedCopilotPrompts([Dataset? dataset]) {
    final prompts = <String>[
      'Summarize the key patterns and statistics in this dataset',
    ];
    final measures = numericColumns;
    final dims = categoricalDimensions;
    final dates = dateColumns;
    if (measures.isNotEmpty && dims.isNotEmpty) {
      prompts.add('How does ${measures.first.name} vary across ${dims.first.name}?');
    } else if (measures.isNotEmpty) {
      prompts.add('Analyze the distribution and outliers of ${measures.first.name}');
    }
    if (dates.isNotEmpty && measures.isNotEmpty) {
      prompts.add('Describe the trend of ${measures.first.name} over ${dates.first.name}');
    }
    if (profile.columnsWithMissing > 0 || profile.duplicateRows > 0) {
      prompts.add('Which data quality issues should be cleaned before modeling?');
    } else {
      prompts.add('Which columns are best suited as predictive ML targets?');
    }
    return prompts;
  }

  /// Objective templates dynamically constructed from the dataset's detected columns.
  List<({String label, String objective})> suggestedMlObjectives() {
    final out = <({String label, String objective})>[];
    final targets = recommendations?.candidateTargets ?? const <TargetCandidate>[];
    for (final t in targets.take(3)) {
      final verb = t.taskType == 'classification' ? 'Classify' : 'Predict';
      out.add((
        label: '$verb ${t.column}',
        objective: '$verb ${t.column} (${t.taskType}) optimizing ${t.recommendedMetric}',
      ));
    }
    if (out.isEmpty) {
      for (final c in numericColumns.take(2)) {
        out.add((
          label: 'Predict ${c.name}',
          objective: 'Predict ${c.name} (regression) minimizing RMSE',
        ));
      }
      for (final c in categoricalDimensions.take(2)) {
        out.add((
          label: 'Classify ${c.name}',
          objective: 'Classify ${c.name} optimizing F1 macro',
        ));
      }
    }
    return out;
  }
}
