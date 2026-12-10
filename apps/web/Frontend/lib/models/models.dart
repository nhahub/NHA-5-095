// Data models matching TheAnalyst.API DTOs (camelCase JSON).

DateTime? _date(dynamic v) => v == null ? null : DateTime.tryParse(v.toString())?.toLocal();
int? _int(dynamic v) => v == null ? null : (v is num ? v.toInt() : int.tryParse(v.toString()));
double? _dbl(dynamic v) => v == null ? null : (v is num ? v.toDouble() : double.tryParse(v.toString()));
Map<String, dynamic> _map(dynamic v) => v is Map ? v.map((k, e) => MapEntry(k.toString(), e)) : <String, dynamic>{};

class UserDto {
  UserDto({required this.id, required this.email, required this.displayName, this.createdAt});
  final String id;
  final String email;
  final String displayName;
  final DateTime? createdAt;

  factory UserDto.fromJson(Map<String, dynamic> j) => UserDto(
        id: j['id'].toString(),
        email: j['email']?.toString() ?? '',
        displayName: j['displayName']?.toString() ?? '',
        createdAt: _date(j['createdAt']),
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'email': email,
        'displayName': displayName,
        'createdAt': createdAt?.toUtc().toIso8601String(),
      };

  String get initials {
    final parts = (displayName.isEmpty ? email : displayName).trim().split(RegExp(r'\s+'));
    if (parts.isEmpty || parts.first.isEmpty) return '?';
    if (parts.length == 1) return parts.first.substring(0, parts.first.length.clamp(1, 2)).toUpperCase();
    return (parts.first[0] + parts.last[0]).toUpperCase();
  }

  String get firstName {
    final n = displayName.trim();
    if (n.isEmpty) return email.split('@').first;
    return n.split(RegExp(r'\s+')).first;
  }
}

class AuthResponse {
  AuthResponse({required this.token, required this.expiresAt, required this.user, this.refreshToken, this.refreshTokenExpiresAt});
  final String token;
  final DateTime expiresAt;
  final UserDto user;
  final String? refreshToken;
  final DateTime? refreshTokenExpiresAt;

  factory AuthResponse.fromJson(Map<String, dynamic> j) => AuthResponse(
        token: j['token'].toString(),
        expiresAt: _date(j['expiresAt']) ?? DateTime.now().add(const Duration(hours: 2)),
        user: UserDto.fromJson(_map(j['user'])),
        refreshToken: j['refreshToken']?.toString(),
        refreshTokenExpiresAt: _date(j['refreshTokenExpiresAt']),
      );
}

class UserProfile {
  UserProfile({required this.id, required this.email, required this.displayName, this.createdAt, this.updatedAt, this.preferences});
  final String id;
  final String email;
  final String displayName;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final Map<String, dynamic>? preferences;

  UserDto toUserDto() => UserDto(id: id, email: email, displayName: displayName, createdAt: createdAt);

  factory UserProfile.fromJson(Map<String, dynamic> j) => UserProfile(
        id: j['id'].toString(),
        email: j['email']?.toString() ?? '',
        displayName: j['displayName']?.toString() ?? '',
        createdAt: _date(j['createdAt']),
        updatedAt: _date(j['updatedAt']),
        preferences: j['preferences'] is Map ? _map(j['preferences']) : null,
      );
}

class PagedResponse<T> {
  PagedResponse({required this.items, required this.page, required this.pageSize, required this.totalCount, required this.hasNext});
  final List<T> items;
  final int page;
  final int pageSize;
  final int totalCount;
  final bool hasNext;

  factory PagedResponse.fromJson(Map<String, dynamic> j, T Function(Map<String, dynamic>) f) => PagedResponse(
        items: (j['items'] as List? ?? []).map((e) => f(_map(e))).toList(),
        page: _int(j['page']) ?? 1,
        pageSize: _int(j['pageSize']) ?? 20,
        totalCount: _int(j['totalCount']) ?? 0,
        hasNext: j['hasNext'] == true,
      );
}

class Dataset {
  Dataset({
    required this.id,
    required this.name,
    this.description,
    required this.originalFileName,
    required this.fileFormat,
    required this.fileSizeBytes,
    required this.status,
    this.rowCount,
    this.columnCount,
    this.createdAt,
    this.updatedAt,
    this.profile,
    this.quality,
    int? qualityScore,
    this.errorMessage,
  }) : _qualityScore = qualityScore;

  final String id;
  final String name;
  final String? description;
  final String originalFileName;
  final String fileFormat;
  final int fileSizeBytes;

  /// Uploaded, Profiling, Ready, Cleaning, Analyzed, Failed, Deleted
  final String status;
  final int? rowCount;
  final int? columnCount;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final DatasetProfile? profile;
  final QualityReport? quality;
  final int? _qualityScore;
  int? get qualityScore => quality?.score ?? _qualityScore;
  final String? errorMessage;

  DateTime? get lastActivity => updatedAt ?? createdAt;

  factory Dataset.fromJson(Map<String, dynamic> j) => Dataset(
        id: j['id'].toString(),
        name: j['name']?.toString() ?? '',
        description: j['description']?.toString(),
        originalFileName: j['originalFileName']?.toString() ?? '',
        fileFormat: j['fileFormat']?.toString() ?? '',
        fileSizeBytes: _int(j['fileSizeBytes']) ?? 0,
        status: j['status']?.toString() ?? 'Uploaded',
        rowCount: _int(j['rowCount']),
        columnCount: _int(j['columnCount']),
        createdAt: _date(j['createdAt']),
        updatedAt: _date(j['updatedAt']),
        profile: j['profile'] is Map ? DatasetProfile.fromJson(_map(j['profile'])) : null,
        quality: j['quality'] is Map ? QualityReport.fromJson(_map(j['quality'])) : null,
        qualityScore: _int(j['qualityScore']),
        errorMessage: j['errorMessage']?.toString(),
      );
}

class ColumnProfile {
  ColumnProfile({
    required this.name,
    required this.type,
    this.semanticRole,
    required this.missingCount,
    required this.missingPercentage,
    required this.uniqueCount,
    this.min,
    this.max,
    this.mean,
    this.median,
    this.std,
    this.topCategories = const {},
    this.isConstant = false,
    this.isHighCardinality = false,
  });

  final String name;

  /// numeric, categorical, datetime, boolean, … (from the AI service)
  final String type;
  final String? semanticRole;
  final int missingCount;
  final double missingPercentage;
  final int uniqueCount;
  final double? min;
  final double? max;
  final double? mean;
  final double? median;
  final double? std;
  final Map<String, int> topCategories;
  final bool isConstant;
  final bool isHighCardinality;

  bool get isNumeric => type.toLowerCase() == 'numeric';

  factory ColumnProfile.fromJson(String key, Map<String, dynamic> j) => ColumnProfile(
        name: j['name']?.toString() ?? key,
        type: j['type']?.toString() ?? 'unknown',
        semanticRole: j['semantic_role']?.toString(),
        missingCount: _int(j['missing_count']) ?? 0,
        missingPercentage: _dbl(j['missing_percentage']) ?? 0,
        uniqueCount: _int(j['unique_count']) ?? 0,
        min: _dbl(j['min']),
        max: _dbl(j['max']),
        mean: _dbl(j['mean']),
        median: _dbl(j['median']),
        std: _dbl(j['std']),
        topCategories: _map(j['top_categories']).map((k, v) => MapEntry(k, _int(v) ?? 0)),
        isConstant: j['is_constant'] == true,
        isHighCardinality: j['is_high_cardinality'] == true,
      );
}

class DatasetProfile {
  DatasetProfile({required this.rowCount, required this.columnCount, required this.duplicateRows, required this.columns});
  final int rowCount;
  final int columnCount;
  final int duplicateRows;
  final List<ColumnProfile> columns;

  ColumnProfile? column(String? name) {
    if (name == null) return null;
    for (final c in columns) {
      if (c.name == name) return c;
    }
    return null;
  }

  int get totalMissing => columns.fold(0, (a, c) => a + c.missingCount);
  int get columnsWithMissing => columns.where((c) => c.missingCount > 0).length;
  double get missingCellPct => rowCount == 0 || columnCount == 0 ? 0 : totalMissing / (rowCount * columnCount) * 100;

  factory DatasetProfile.fromJson(Map<String, dynamic> j) {
    final cols = _map(j['columns']);
    return DatasetProfile(
      rowCount: _int(j['row_count']) ?? 0,
      columnCount: _int(j['column_count']) ?? cols.length,
      duplicateRows: _int(j['duplicate_rows']) ?? 0,
      columns: cols.entries.map((e) => ColumnProfile.fromJson(e.key, _map(e.value))).toList(),
    );
  }
}

class QualityIssue {
  QualityIssue({required this.severity, this.column, required this.issue, required this.recommendation});
  final String severity; // info, warning, error
  final String? column;
  final String issue;
  final String recommendation;

  factory QualityIssue.fromJson(Map<String, dynamic> j) => QualityIssue(
        severity: j['severity']?.toString() ?? 'info',
        column: j['column']?.toString(),
        issue: j['issue']?.toString() ?? '',
        recommendation: j['recommendation']?.toString() ?? '',
      );

  bool get isDuplicates => issue.toLowerCase().contains('duplicate');
  bool get isMissing => issue.toLowerCase().contains('missing');
  bool get isConstant => issue.toLowerCase().contains('constant');
  bool get isMixedTypes => issue.toLowerCase().contains('mixed');

  String get title {
    if (isDuplicates) return 'Duplicate records';
    if (isMissing) return 'Missing values';
    if (isConstant) return 'Constant column';
    if (isMixedTypes) return 'Inconsistent data types';
    return 'Data issue';
  }
}

class QualityReport {
  QualityReport({required this.score, required this.issues});
  final int score;
  final List<QualityIssue> issues;

  factory QualityReport.fromJson(Map<String, dynamic> j) => QualityReport(
        score: _int(j['score']) ?? 0,
        issues: (j['issues'] as List? ?? []).map((e) => QualityIssue.fromJson(_map(e))).toList(),
      );
}

class DatasetSchema {
  DatasetSchema({required this.columns, required this.dtypes, required this.numericColumns, required this.categoricalColumns, this.rowCount, this.columnCount});
  final List<String> columns;
  final Map<String, String> dtypes;
  final List<String> numericColumns;
  final List<String> categoricalColumns;
  final int? rowCount;
  final int? columnCount;

  factory DatasetSchema.fromJson(Map<String, dynamic> j) => DatasetSchema(
        columns: (j['columns'] as List? ?? []).map((e) => e.toString()).toList(),
        dtypes: _map(j['dtypes']).map((k, v) => MapEntry(k, v.toString())),
        numericColumns: (j['numericColumns'] as List? ?? []).map((e) => e.toString()).toList(),
        categoricalColumns: (j['categoricalColumns'] as List? ?? []).map((e) => e.toString()).toList(),
        rowCount: _int(j['rowCount']),
        columnCount: _int(j['columnCount']),
      );
}

class DatasetPreview {
  DatasetPreview({
    this.rows,
    this.columns,
    required this.columnNames,
    required this.dtypes,
    this.sampleRows = const [],
    this.hasNext = false,
    this.page = 1,
    this.pageSize = 20,
  });

  final int? rows;
  final int? columns;
  final List<String> columnNames;
  final Map<String, String> dtypes;
  final List<Map<String, dynamic>> sampleRows;
  final bool hasNext;
  final int page;
  final int pageSize;

  factory DatasetPreview.fromJson(Map<String, dynamic> j) => DatasetPreview(
        rows: _int(j['rows']),
        columns: _int(j['columns']),
        columnNames: (j['columnNames'] as List? ?? []).map((e) => e.toString()).toList(),
        dtypes: _map(j['dtypes']).map((k, v) => MapEntry(k, v.toString())),
        sampleRows: (j['sampleRows'] as List? ?? []).map((e) => _map(e)).toList(),
        hasNext: j['hasNext'] == true,
        page: _int(j['page']) ?? 1,
        pageSize: _int(j['pageSize']) ?? 20,
      );
}

class ProcessingJob {
  ProcessingJob({
    required this.id,
    required this.jobType,
    required this.status,
    this.errorMessage,
    this.startedAt,
    this.completedAt,
    this.retryCount = 0,
    this.createdAt,
  });

  final String id;
  final String jobType;
  final String status;
  final String? errorMessage;
  final DateTime? startedAt;
  final DateTime? completedAt;
  final int retryCount;
  final DateTime? createdAt;

  factory ProcessingJob.fromJson(Map<String, dynamic> j) => ProcessingJob(
        id: j['id'].toString(),
        jobType: j['jobType']?.toString() ?? 'Unknown',
        status: j['status']?.toString() ?? 'Pending',
        errorMessage: j['errorMessage']?.toString(),
        startedAt: _date(j['startedAt']),
        completedAt: _date(j['completedAt']),
        retryCount: _int(j['retryCount']) ?? 0,
        createdAt: _date(j['createdAt']),
      );
}

class DatasetVersion {
  DatasetVersion({required this.id, required this.versionNumber, this.changeDescription, required this.fileSizeBytes, this.rowCount, this.columnCount, this.createdAt});
  final String id;
  final int versionNumber;
  final String? changeDescription;
  final int fileSizeBytes;
  final int? rowCount;
  final int? columnCount;
  final DateTime? createdAt;

  factory DatasetVersion.fromJson(Map<String, dynamic> j) => DatasetVersion(
        id: j['id'].toString(),
        versionNumber: _int(j['versionNumber']) ?? 0,
        changeDescription: j['changeDescription']?.toString(),
        fileSizeBytes: _int(j['fileSizeBytes']) ?? 0,
        rowCount: _int(j['rowCount']),
        columnCount: _int(j['columnCount']),
        createdAt: _date(j['createdAt']),
      );
}

class CleaningOperation {
  CleaningOperation({required this.type, this.column, this.strategy, this.value, this.targetType, this.subsetColumns});
  final String type; // remove_duplicates, handle_missing_values
  final String? column;
  final String? strategy; // drop, fill_mean, fill_median
  final String? value;
  final String? targetType;
  final List<String>? subsetColumns;

  Map<String, dynamic> toJson() => {
        'type': type,
        if (column != null) 'column': column,
        if (strategy != null) 'strategy': strategy,
        if (value != null) 'value': value,
        if (targetType != null) 'targetType': targetType,
        if (subsetColumns != null) 'subsetColumns': subsetColumns,
      };

  factory CleaningOperation.fromJson(Map<String, dynamic> j) => CleaningOperation(
        type: (j['type'] ?? j['Type'] ?? '').toString(),
        column: (j['column'] ?? j['Column'])?.toString(),
        strategy: (j['strategy'] ?? j['Strategy'])?.toString(),
        value: (j['value'] ?? j['Value'])?.toString(),
        targetType: (j['targetType'] ?? j['TargetType'] ?? j['target_type'])?.toString(),
        subsetColumns: ((j['subsetColumns'] ?? j['SubsetColumns']) as List?)?.map((e) => e.toString()).toList(),
      );

  String describe() {
    switch (type) {
      case 'remove_duplicates':
        return 'Remove duplicate rows';
      case 'handle_missing_values':
        final s = switch (strategy) {
          'fill_mean' => 'fill with mean',
          'fill_median' => 'fill with median',
          'fill_mode' => 'fill with mode',
          'fill_value' => 'fill with "${value ?? ''}"',
          _ => 'drop rows',
        };
        return 'Missing values in ${column ?? 'all columns'}: $s';
      case 'normalize_whitespace':
        return 'Normalize whitespace in ${column ?? 'text columns'}';
      case 'convert_types':
        return 'Convert ${column ?? 'column'} type';
      default:
        return type;
    }
  }
}

class CleaningPlan {
  CleaningPlan({
    required this.id,
    required this.name,
    this.description,
    required this.status,
    required this.operations,
    this.preview,
    this.execution,
    this.affectedRowCount,
    this.approvedAt,
    this.executedAt,
    this.rejectedAt,
    this.createdAt,
  });

  final String id;
  final String name;
  final String? description;

  /// Proposed, Approved, Rejected, Executing, Completed, Failed
  final String status;
  final List<CleaningOperation> operations;
  final Map<String, dynamic>? preview;
  final Map<String, dynamic>? execution;
  final int? affectedRowCount;
  final DateTime? approvedAt;
  final DateTime? executedAt;
  final DateTime? rejectedAt;
  final DateTime? createdAt;

  int? get rowsRemoved => _int(preview?['rows_removed']);

  factory CleaningPlan.fromJson(Map<String, dynamic> j) => CleaningPlan(
        id: j['id'].toString(),
        name: j['name']?.toString() ?? '',
        description: j['description']?.toString(),
        status: j['status']?.toString() ?? 'Proposed',
        operations: (j['operations'] as List? ?? []).map((e) => CleaningOperation.fromJson(_map(e))).toList(),
        preview: j['previewResult'] is Map ? _map(j['previewResult']) : null,
        execution: j['executionResult'] is Map ? _map(j['executionResult']) : null,
        affectedRowCount: _int(j['affectedRowCount']),
        approvedAt: _date(j['approvedAt']),
        executedAt: _date(j['executedAt']),
        rejectedAt: _date(j['rejectedAt']),
        createdAt: _date(j['createdAt']),
      );
}

class Conversation {
  Conversation({required this.id, required this.title, this.datasetId, required this.isActive, required this.messageCount, this.createdAt, this.updatedAt});
  final String id;
  final String title;
  final String? datasetId;
  final bool isActive;
  final int messageCount;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  DateTime? get lastActivity => updatedAt ?? createdAt;

  factory Conversation.fromJson(Map<String, dynamic> j) => Conversation(
        id: j['id'].toString(),
        title: j['title']?.toString() ?? 'Conversation',
        datasetId: j['datasetId']?.toString(),
        isActive: j['isActive'] != false,
        messageCount: _int(j['messageCount']) ?? 0,
        createdAt: _date(j['createdAt']),
        updatedAt: _date(j['updatedAt']),
      );
}

class ChatMessage {
  ChatMessage({required this.id, required this.role, required this.content, this.tokensUsed, this.createdAt, this.agentRunId});
  final String id;

  /// User, Assistant, System, Tool
  final String role;
  final String content;
  final int? tokensUsed;
  final DateTime? createdAt;

  /// Set locally when the answer came from an agent run.
  final String? agentRunId;

  bool get isUser => role.toLowerCase() == 'user';

  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
        id: j['id'].toString(),
        role: j['role']?.toString() ?? 'Assistant',
        content: j['content']?.toString() ?? '',
        tokensUsed: _int(j['tokensUsed']),
        createdAt: _date(j['createdAt']),
      );
}

class AgentRun {
  AgentRun({
    required this.id,
    required this.status,
    this.userQuery,
    this.finalResponse,
    required this.toolCallCount,
    required this.maxToolCalls,
    this.startedAt,
    this.completedAt,
    this.errorMessage,
    this.createdAt,
  });

  final String id;
  final String status;
  final String? userQuery;
  final String? finalResponse;
  final int toolCallCount;
  final int maxToolCalls;
  final DateTime? startedAt;
  final DateTime? completedAt;
  final String? errorMessage;
  final DateTime? createdAt;

  factory AgentRun.fromJson(Map<String, dynamic> j) => AgentRun(
        id: j['id'].toString(),
        status: j['status']?.toString() ?? 'Pending',
        userQuery: j['userQuery']?.toString(),
        finalResponse: j['finalResponse']?.toString(),
        toolCallCount: _int(j['toolCallCount']) ?? 0,
        maxToolCalls: _int(j['maxToolCalls']) ?? 0,
        startedAt: _date(j['startedAt']),
        completedAt: _date(j['completedAt']),
        errorMessage: j['errorMessage']?.toString(),
        createdAt: _date(j['createdAt']),
      );
}

class ToolExecution {
  ToolExecution({required this.id, required this.toolName, required this.status, this.durationMs, this.errorMessage, this.input, this.output});
  final String id;
  final String toolName;
  final String status;
  final int? durationMs;
  final String? errorMessage;
  final dynamic input;
  final dynamic output;

  factory ToolExecution.fromJson(Map<String, dynamic> j) => ToolExecution(
        id: j['id'].toString(),
        toolName: j['toolName']?.toString() ?? 'tool',
        status: j['status']?.toString() ?? '',
        durationMs: _int(j['durationMs']),
        errorMessage: j['errorMessage']?.toString(),
        input: j['inputParameters'],
        output: j['output'],
      );
}

class Report {
  Report({required this.id, required this.title, this.description, required this.status, required this.format, this.generatedAt, this.errorMessage, required this.datasetId, this.createdAt});
  final String id;
  final String title;
  final String? description;

  /// Pending, Generating, Completed, Failed
  final String status;

  /// Html or Json
  final String format;
  final DateTime? generatedAt;
  final String? errorMessage;
  final String datasetId;
  final DateTime? createdAt;

  factory Report.fromJson(Map<String, dynamic> j) => Report(
        id: j['id'].toString(),
        title: j['title']?.toString() ?? 'Report',
        description: j['description']?.toString(),
        status: j['status']?.toString() ?? 'Pending',
        format: j['format']?.toString() ?? 'Html',
        generatedAt: _date(j['generatedAt']),
        errorMessage: j['errorMessage']?.toString(),
        datasetId: j['datasetId'].toString(),
        createdAt: _date(j['createdAt']),
      );
}

/// Response of GET /datasets/{id}/insights: the stored analysis context.
class DatasetInsights {
  DatasetInsights(this.raw);
  final Map<String, dynamic> raw;

  bool get hasProfile => raw['profile'] != null;
  bool get hasMetrics => raw['metrics'] != null;
  bool get hasAnomalies => raw['anomalies'] != null;
  bool get hasQuality => raw['quality'] != null;
}

class AnomalyItem {
  AnomalyItem({required this.column, required this.type, required this.count, required this.details});
  final String column;
  final String type;
  final int count;
  final Map<String, dynamic> details;

  factory AnomalyItem.fromJson(Map<String, dynamic> j) => AnomalyItem(
        column: j['column']?.toString() ?? '',
        type: j['anomaly_type']?.toString() ?? '',
        count: _int(j['count']) ?? 0,
        details: _map(j['details']),
      );
}

class AnomalyReport {
  AnomalyReport({required this.total, required this.items});
  final int total;
  final List<AnomalyItem> items;

  factory AnomalyReport.fromJson(Map<String, dynamic> j) => AnomalyReport(
        total: _int(j['total_anomalies']) ?? 0,
        items: (j['anomalies'] as List? ?? []).map((e) => AnomalyItem.fromJson(_map(e))).toList(),
      );
}

class MlExperiment {
  MlExperiment({
    required this.id,
    required this.datasetId,
    required this.name,
    required this.objective,
    required this.status,
    required this.threadId,
    this.pythonExperimentId,
    this.pythonRunId,
    this.currentNode,
    this.taskType,
    this.targetColumn,
    this.primaryMetric,
    this.pendingInterrupt,
    this.results,
    this.report,
    this.errorMessage,
    this.startedAt,
    this.completedAt,
    this.createdAt,
    this.updatedAt,
  });

  final String id;
  final String datasetId;
  final String name;
  final String objective;
  final String status;
  final String threadId;
  final String? pythonExperimentId;
  final String? pythonRunId;
  final String? currentNode;
  final String? taskType;
  final String? targetColumn;
  final String? primaryMetric;
  final Map<String, dynamic>? pendingInterrupt;
  final Map<String, dynamic>? results;
  final Map<String, dynamic>? report;
  final String? errorMessage;
  final DateTime? startedAt;
  final DateTime? completedAt;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  bool get isTerminal => status == 'Completed' || status == 'Failed' || status == 'Cancelled';
  bool get isWaitingApproval => status == 'AwaitingApproval' && pendingInterrupt != null;
  bool get isActive => !isTerminal && status != 'AwaitingApproval';

  factory MlExperiment.fromJson(Map<String, dynamic> j) => MlExperiment(
        id: j['id'].toString(),
        datasetId: j['datasetId'].toString(),
        name: j['name']?.toString() ?? 'Experiment',
        objective: j['objective']?.toString() ?? '',
        status: j['status']?.toString() ?? 'Pending',
        threadId: j['threadId']?.toString() ?? '',
        pythonExperimentId: j['pythonExperimentId']?.toString(),
        pythonRunId: j['pythonRunId']?.toString(),
        currentNode: j['currentNode']?.toString(),
        taskType: j['taskType']?.toString(),
        targetColumn: j['targetColumn']?.toString(),
        primaryMetric: j['primaryMetric']?.toString(),
        pendingInterrupt: j['pendingInterrupt'] is Map ? _map(j['pendingInterrupt']) : null,
        results: j['results'] is Map ? _map(j['results']) : null,
        report: j['report'] is Map ? _map(j['report']) : null,
        errorMessage: j['errorMessage']?.toString(),
        startedAt: _date(j['startedAt']),
        completedAt: _date(j['completedAt']),
        createdAt: _date(j['createdAt']),
        updatedAt: _date(j['updatedAt']),
      );
}

class MlExperimentStatus {
  MlExperimentStatus({
    required this.id,
    required this.status,
    required this.threadId,
    this.currentNode,
    this.pendingInterrupt,
    this.errorMessage,
  });

  final String id;
  final String status;
  final String threadId;
  final String? currentNode;
  final Map<String, dynamic>? pendingInterrupt;
  final String? errorMessage;

  factory MlExperimentStatus.fromJson(Map<String, dynamic> j) => MlExperimentStatus(
        id: j['id'].toString(),
        status: j['status']?.toString() ?? 'Pending',
        threadId: j['threadId']?.toString() ?? '',
        currentNode: j['currentNode']?.toString(),
        pendingInterrupt: j['pendingInterrupt'] is Map ? _map(j['pendingInterrupt']) : null,
        errorMessage: j['errorMessage']?.toString(),
      );
}

class MlModel {
  MlModel({
    required this.id,
    required this.experimentId,
    required this.modelId,
    required this.modelName,
    required this.algorithm,
    this.taskType,
    this.targetColumn,
    this.primaryMetric,
    this.validationScore,
    this.testScore,
    this.metrics,
    this.manifest,
    this.versions,
    this.criticVerdict,
    this.criticWarning,
    required this.isSelected,
    this.createdAt,
  });

  final String id;
  final String experimentId;
  final String modelId;
  final String modelName;
  final String algorithm;
  final String? taskType;
  final String? targetColumn;
  final String? primaryMetric;
  final double? validationScore;
  final double? testScore;
  final Map<String, dynamic>? metrics;
  final Map<String, dynamic>? manifest;
  final Map<String, dynamic>? versions;
  final String? criticVerdict;
  final String? criticWarning;
  final bool isSelected;
  final DateTime? createdAt;

  factory MlModel.fromJson(Map<String, dynamic> j) => MlModel(
        id: j['id'].toString(),
        experimentId: j['experimentId'].toString(),
        modelId: j['modelId']?.toString() ?? '',
        modelName: j['modelName']?.toString() ?? '',
        algorithm: j['algorithm']?.toString() ?? '',
        taskType: j['taskType']?.toString(),
        targetColumn: j['targetColumn']?.toString(),
        primaryMetric: j['primaryMetric']?.toString(),
        validationScore: _dbl(j['validationScore']),
        testScore: _dbl(j['testScore']),
        metrics: j['metrics'] is Map ? _map(j['metrics']) : null,
        manifest: j['manifest'] is Map ? _map(j['manifest']) : null,
        versions: j['versions'] is Map ? _map(j['versions']) : null,
        criticVerdict: j['criticVerdict']?.toString(),
        criticWarning: j['criticWarning']?.toString(),
        isSelected: j['isSelected'] == true,
        createdAt: _date(j['createdAt']),
      );
}

class CapabilityItem {
  CapabilityItem({
    required this.id,
    required this.name,
    required this.category,
    required this.available,
    required this.executionMode,
    required this.description,
  });

  final String id;
  final String name;
  final String category;
  final bool available;
  final String executionMode;
  final String description;

  factory CapabilityItem.fromJson(Map<String, dynamic> j) => CapabilityItem(
        id: j['id']?.toString() ?? '',
        name: j['name']?.toString() ?? '',
        category: j['category']?.toString() ?? '',
        available: j['available'] == true,
        executionMode: j['execution_mode']?.toString() ?? 'sync',
        description: j['description']?.toString() ?? '',
      );
}

class CapabilitiesReport {
  CapabilitiesReport({
    required this.maxUploadBytes,
    required this.aiServiceReachable,
    required this.supportedFormats,
    required this.automlConfigured,
    required this.e2bConfigured,
    required this.llmConfigured,
    required this.streamingChat,
    required this.supportedTasks,
    required this.algorithmsByTask,
    required this.capabilities,
  });

  final int maxUploadBytes;
  final bool aiServiceReachable;
  final List<String> supportedFormats;
  final bool automlConfigured;
  final bool e2bConfigured;
  final bool llmConfigured;
  final bool streamingChat;
  final List<String> supportedTasks;
  final Map<String, List<String>> algorithmsByTask;
  final List<CapabilityItem> capabilities;

  bool supports(String id) => capabilities.any((c) => c.id == id && c.available);

  factory CapabilitiesReport.fromJson(Map<String, dynamic> j) {
    final svc = _map(j['service']);
    final avail = _map(svc['runtime_availability']);
    final automl = _map(svc['automl']);
    final algosRaw = _map(automl['algorithms_by_task']);
    return CapabilitiesReport(
      maxUploadBytes: _int(j['max_upload_bytes']) ?? 104857600,
      aiServiceReachable: j['ai_service_reachable'] != false,
      supportedFormats: (svc['supported_file_formats'] as List? ?? ['.csv', '.xlsx', '.xls']).map((e) => e.toString()).toList(),
      automlConfigured: avail['automl_configured'] == true,
      e2bConfigured: avail['e2b_configured'] == true,
      llmConfigured: avail['llm_configured'] == true,
      streamingChat: avail['streaming_chat'] == true,
      supportedTasks: (automl['supported_tasks'] as List? ?? []).map((e) => e.toString()).toList(),
      algorithmsByTask: algosRaw.map((k, v) => MapEntry(k, (v as List? ?? []).map((e) => e.toString()).toList())),
      capabilities: (svc['capabilities'] as List? ?? []).map((e) => CapabilityItem.fromJson(_map(e))).toList(),
    );
  }
}

class HistogramBin {
  HistogramBin({required this.start, required this.end, required this.count});
  final double start;
  final double end;
  final int count;

  factory HistogramBin.fromJson(Map<String, dynamic> j) => HistogramBin(
        start: _dbl(j['start']) ?? 0,
        end: _dbl(j['end']) ?? 0,
        count: _int(j['count']) ?? 0,
      );
}

class NumericDistribution {
  NumericDistribution({
    required this.column,
    required this.count,
    required this.missingCount,
    this.min,
    this.q25,
    this.median,
    this.q75,
    this.max,
    this.mean,
    this.std,
    this.skewness,
    required this.bins,
  });

  final String column;
  final int count;
  final int missingCount;
  final double? min;
  final double? q25;
  final double? median;
  final double? q75;
  final double? max;
  final double? mean;
  final double? std;
  final double? skewness;
  final List<HistogramBin> bins;

  factory NumericDistribution.fromJson(Map<String, dynamic> j) => NumericDistribution(
        column: j['column']?.toString() ?? '',
        count: _int(j['count']) ?? 0,
        missingCount: _int(j['missing_count']) ?? 0,
        min: _dbl(j['min']),
        q25: _dbl(j['q25']),
        median: _dbl(j['median']),
        q75: _dbl(j['q75']),
        max: _dbl(j['max']),
        mean: _dbl(j['mean']),
        std: _dbl(j['std']),
        skewness: _dbl(j['skewness']),
        bins: (j['bins'] as List? ?? []).map((e) => HistogramBin.fromJson(_map(e))).toList(),
      );
}

class CategoryFrequency {
  CategoryFrequency({required this.label, required this.count, required this.percentage});
  final String label;
  final int count;
  final double percentage;

  factory CategoryFrequency.fromJson(Map<String, dynamic> j) => CategoryFrequency(
        label: j['label']?.toString() ?? '',
        count: _int(j['count']) ?? 0,
        percentage: _dbl(j['percentage']) ?? 0,
      );
}

class CategoricalDistribution {
  CategoricalDistribution({
    required this.column,
    required this.type,
    required this.uniqueCount,
    required this.missingCount,
    required this.topValues,
  });

  final String column;
  final String type;
  final int uniqueCount;
  final int missingCount;
  final List<CategoryFrequency> topValues;

  factory CategoricalDistribution.fromJson(Map<String, dynamic> j) => CategoricalDistribution(
        column: j['column']?.toString() ?? '',
        type: j['type']?.toString() ?? 'categorical',
        uniqueCount: _int(j['unique_count']) ?? 0,
        missingCount: _int(j['missing_count']) ?? 0,
        topValues: (j['top_values'] as List? ?? []).map((e) => CategoryFrequency.fromJson(_map(e))).toList(),
      );
}

class DistributionsReport {
  DistributionsReport({required this.numeric, required this.categorical});
  final List<NumericDistribution> numeric;
  final List<CategoricalDistribution> categorical;

  factory DistributionsReport.fromJson(Map<String, dynamic> j) => DistributionsReport(
        numeric: (j['numeric'] as List? ?? []).map((e) => NumericDistribution.fromJson(_map(e))).toList(),
        categorical: (j['categorical'] as List? ?? []).map((e) => CategoricalDistribution.fromJson(_map(e))).toList(),
      );
}

class TargetCandidate {
  TargetCandidate({required this.column, required this.taskType, required this.recommendedMetric, required this.reason});
  final String column;
  final String taskType;
  final String recommendedMetric;
  final String reason;

  factory TargetCandidate.fromJson(Map<String, dynamic> j) => TargetCandidate(
        column: j['column']?.toString() ?? '',
        taskType: j['task_type']?.toString() ?? 'regression',
        recommendedMetric: j['recommended_metric']?.toString() ?? 'rmse',
        reason: j['reason']?.toString() ?? '',
      );
}

class RecommendedOperation {
  RecommendedOperation({required this.capabilityId, required this.title, required this.available, required this.reason});
  final String capabilityId;
  final String title;
  final bool available;
  final String reason;

  factory RecommendedOperation.fromJson(Map<String, dynamic> j) => RecommendedOperation(
        capabilityId: j['capability_id']?.toString() ?? '',
        title: j['title']?.toString() ?? '',
        available: j['available'] == true,
        reason: j['reason']?.toString() ?? '',
      );
}

class DatasetRecommendations {
  DatasetRecommendations({
    required this.rowCount,
    required this.columnCount,
    this.qualityScore,
    required this.suggestedDefaults,
    required this.candidateTargets,
    required this.recommendedOperations,
  });

  final int rowCount;
  final int columnCount;
  final int? qualityScore;
  final Map<String, dynamic> suggestedDefaults;
  final List<TargetCandidate> candidateTargets;
  final List<RecommendedOperation> recommendedOperations;

  factory DatasetRecommendations.fromJson(Map<String, dynamic> j) => DatasetRecommendations(
        rowCount: _int(j['row_count']) ?? 0,
        columnCount: _int(j['column_count']) ?? 0,
        qualityScore: _int(j['quality_score']),
        suggestedDefaults: _map(j['suggested_defaults']),
        candidateTargets: (j['candidate_targets'] as List? ?? []).map((e) => TargetCandidate.fromJson(_map(e))).toList(),
        recommendedOperations: (j['recommended_operations'] as List? ?? []).map((e) => RecommendedOperation.fromJson(_map(e))).toList(),
      );
}

class ModelPredictionResult {
  ModelPredictionResult({
    required this.experimentId,
    required this.threadId,
    this.modelId,
    this.algorithm,
    this.taskType,
    this.targetColumn,
    required this.featureColumns,
    required this.count,
    required this.predictions,
    this.probabilities,
  });

  final String experimentId;
  final String threadId;
  final String? modelId;
  final String? algorithm;
  final String? taskType;
  final String? targetColumn;
  final List<String> featureColumns;
  final int count;
  final List<dynamic> predictions;
  final List<Map<String, double>>? probabilities;

  factory ModelPredictionResult.fromJson(Map<String, dynamic> j) => ModelPredictionResult(
        experimentId: j['experiment_id']?.toString() ?? '',
        threadId: j['thread_id']?.toString() ?? '',
        modelId: j['model_id']?.toString(),
        algorithm: j['algorithm']?.toString(),
        taskType: j['task_type']?.toString(),
        targetColumn: j['target_column']?.toString(),
        featureColumns: (j['feature_columns'] as List? ?? []).map((e) => e.toString()).toList(),
        count: _int(j['count']) ?? 0,
        predictions: (j['predictions'] as List? ?? []),
        probabilities: (j['probabilities'] as List?)
            ?.map((row) => _map(row).map((k, v) => MapEntry(k, _dbl(v) ?? 0.0)))
            .toList(),
      );
}

class ArtifactValidationReport {
  ArtifactValidationReport({
    required this.valid,
    required this.experimentId,
    this.modelId,
    this.algorithm,
    this.taskType,
    this.targetColumn,
    required this.expectedFeatures,
    required this.samplePredictions,
    required this.versionWarnings,
    required this.versionErrors,
    required this.errors,
  });

  final bool valid;
  final String experimentId;
  final String? modelId;
  final String? algorithm;
  final String? taskType;
  final String? targetColumn;
  final List<String> expectedFeatures;
  final List<dynamic> samplePredictions;
  final List<String> versionWarnings;
  final List<String> versionErrors;
  final List<String> errors;

  factory ArtifactValidationReport.fromJson(Map<String, dynamic> j) => ArtifactValidationReport(
        valid: j['valid'] == true,
        experimentId: j['experiment_id']?.toString() ?? '',
        modelId: j['model_id']?.toString(),
        algorithm: j['algorithm']?.toString(),
        taskType: j['task_type']?.toString(),
        targetColumn: j['target_column']?.toString(),
        expectedFeatures: (j['expected_features'] as List? ?? []).map((e) => e.toString()).toList(),
        samplePredictions: (j['sample_predictions'] as List? ?? []),
        versionWarnings: (j['version_warnings'] as List? ?? []).map((e) => e.toString()).toList(),
        versionErrors: (j['version_errors'] as List? ?? []).map((e) => e.toString()).toList(),
        errors: (j['errors'] as List? ?? []).map((e) => e.toString()).toList(),
      );
}
