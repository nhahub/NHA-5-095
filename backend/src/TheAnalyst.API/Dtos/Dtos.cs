using System.ComponentModel.DataAnnotations;
using System.Text.Json.Serialization;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Dtos;

// ──────────── Auth DTOs ────────────
public record RegisterRequest(
    [Required][EmailAddress] string Email,
    [Required][MinLength(8)] string Password,
    [Required][MaxLength(200)] string DisplayName
);

public record LoginRequest(
    [Required][EmailAddress] string Email,
    [Required] string Password
);

public record AuthResponse(
    string Token,
    DateTime ExpiresAt,
    UserDto User,
    string? RefreshToken = null,
    DateTime? RefreshTokenExpiresAt = null
);

public record RefreshTokenRequest(
    [Required] string RefreshToken
);

public record LogoutRequest(
    string? RefreshToken = null
);

public record UserDto(
    Guid Id,
    string Email,
    string DisplayName,
    DateTime CreatedAt
);

public record UserProfileResponse(
    Guid Id,
    string Email,
    string DisplayName,
    DateTime CreatedAt,
    DateTime? UpdatedAt,
    object? Preferences
);

public record UpdateUserProfileRequest(
    [Required][MaxLength(200)] string DisplayName,
    object? Preferences = null
);

// ──────────── Dataset DTOs ────────────
public record DatasetUploadRequest(
    [Required][MaxLength(200)] string Name,
    [MaxLength(2000)] string? Description
);

public record DatasetResponse(
    Guid Id,
    string Name,
    string? Description,
    string OriginalFileName,
    string FileFormat,
    long FileSizeBytes,
    string Status,
    int? RowCount,
    int? ColumnCount,
    DateTime CreatedAt,
    DateTime? UpdatedAt
);

public record DatasetDetailResponse(
    Guid Id,
    string Name,
    string? Description,
    string OriginalFileName,
    string FileFormat,
    long FileSizeBytes,
    string Status,
    int? RowCount,
    int? ColumnCount,
    object? Schema,
    object? Profile,
    object? Quality,
    string? ErrorMessage,
    DateTime CreatedAt,
    DateTime? UpdatedAt
);

public record DatasetVersionResponse(
    Guid Id,
    int VersionNumber,
    string? ChangeDescription,
    long FileSizeBytes,
    int? RowCount,
    int? ColumnCount,
    DateTime CreatedAt
);

// ──────────── Processing Job DTOs ────────────
public record ProcessingJobResponse(
    Guid Id,
    string JobType,
    string Status,
    string? ErrorMessage,
    DateTime? StartedAt,
    DateTime? CompletedAt,
    int RetryCount,
    DateTime CreatedAt
);

// ──────────── Cleaning Plan DTOs ────────────
public record CreateCleaningPlanRequest(
    [Required][MaxLength(200)] string Name,
    [MaxLength(2000)] string? Description,
    [Required] List<CleaningOperation> Operations
);

public record CleaningOperation(
    [Required] string Type,  // handle_missing_values, remove_duplicates, convert_types, normalize_whitespace, parse_dates, normalize_categories, handle_outliers
    string? Column,
    string? Strategy,       // drop, fill_mean, fill_median, fill_mode, fill_value
    string? Value,          // for fill_value
    string? TargetType,     // for convert_types
    string? DateFormat,     // for parse_dates
    Dictionary<string, string>? Mapping,  // for normalize_categories
    List<string>? SubsetColumns  // for remove_duplicates
);

public record CleaningPlanResponse(
    Guid Id,
    string Name,
    string? Description,
    string Status,
    List<CleaningOperation> Operations,
    object? PreviewResult,
    object? ExecutionResult,
    int? AffectedRowCount,
    DateTime? ApprovedAt,
    DateTime? ExecutedAt,
    DateTime? RejectedAt,
    DateTime CreatedAt
);

// ──────────── Metrics DTOs ────────────
public record MetricsRequest(
    List<string> MetricTypes,        // numeric_summary, group_aggregation, group_counts, correlation
    string? GroupBy,
    string? TimeColumn,
    List<string>? ValueColumns,
    int TopN = 10,
    bool Persist = true
);

public record AnomalyRequest(
    List<string>? Columns = null,
    [RegularExpression("^(iqr|zscore)$")] string Method = "iqr",
    [Range(double.Epsilon, double.MaxValue)] double Threshold = 1.5
);

// ──────────── AI/Analysis DTOs ────────────
public record AnalyzeRequest(
    [Required] string Question,
    Guid? DatasetId
);

public record AnalyzeResponse(
    string Answer,
    object? Metrics,
    object? Anomalies,
    List<string>? Citations,
    bool IsPartial
);

// ──────────── Report DTOs ────────────
public record CreateReportRequest(
    [Required][MaxLength(300)] string Title,
    [MaxLength(2000)] string? Description = null,
    string Format = "Html",
    List<string>? IncludeMetrics = null,
    bool IncludeAnomalies = true,
    bool IncludeAiInsights = true
);

public record ReportResponse(
    Guid Id,
    string Title,
    string? Description,
    string Status,
    string Format,
    DateTime? GeneratedAt,
    string? ErrorMessage,
    Guid DatasetId,
    DateTime CreatedAt
);

// ──────────── Conversation DTOs ────────────
public record CreateConversationRequest(
    [Required][MaxLength(300)] string Title,
    Guid? DatasetId
);

public record UpdateConversationRequest(
    [MaxLength(300)] string? Title
);

public record ConversationResponse(
    Guid Id,
    string Title,
    Guid? DatasetId,
    bool IsActive,
    int MessageCount,
    DateTime CreatedAt,
    DateTime? UpdatedAt
);

public record SendMessageRequest(
    [Required] string Content
);

public record ChatMessageResponse(
    Guid Id,
    string Role,
    string Content,
    object? ToolCalls,
    object? ToolResults,
    int? TokensUsed,
    DateTime CreatedAt
);

// ──────────── Agent DTOs ────────────
public record CreateAgentRunRequest(
    [Required] Guid ConversationId,
    [Required] string Query,
    Guid? DatasetId
);

public record AgentRunResponse(
    Guid Id,
    string Status,
    string? UserQuery,
    string? FinalResponse,
    int ToolCallCount,
    int MaxToolCalls,
    DateTime? StartedAt,
    DateTime? CompletedAt,
    string? ErrorMessage,
    DateTime CreatedAt
);

public record ToolExecutionResponse(
    Guid Id,
    string ToolName,
    object? InputParameters,
    object? Output,
    string Status,
    DateTime? StartedAt,
    DateTime? CompletedAt,
    long? DurationMs,
    string? ErrorMessage
);

// ──────────── Direct AI Facade DTOs ────────────
public record AiChatRequest(
    [Required] string Message,
    Guid? DatasetId = null,
    List<AiChatMessageInput>? History = null
);

public record AiChatMessageInput(
    [Required] string Role,
    [Required] string Content
);

public record AiCleaningPlanProposalRequest(
    [Required] Guid DatasetId
);

// ──────────── AutoML Experiment DTOs ────────────
public record CreateExperimentRequest(
    [Required] Guid DatasetId,
    [Required][MaxLength(200)] string Name,
    [Required][MaxLength(4000)] string Objective
);

public record ApproveExperimentRequest(
    bool Approved,
    string? Correction = null,
    List<string>? Answers = null
);

public record ResumeExperimentRequest(
    object? Decision = null,
    bool RetryFailed = false
);

public record ExperimentResponse(
    Guid Id,
    Guid DatasetId,
    string Name,
    string Objective,
    string Status,
    string ThreadId,
    string? CurrentNode,
    string? TaskType,
    string? TargetColumn,
    string? PrimaryMetric,
    string? ErrorMessage,
    DateTime? StartedAt,
    DateTime? CompletedAt,
    DateTime CreatedAt,
    DateTime? UpdatedAt
);

public record ExperimentDetailResponse(
    Guid Id,
    Guid DatasetId,
    string Name,
    string Objective,
    string Status,
    string ThreadId,
    string? PythonExperimentId,
    string? PythonRunId,
    string? CurrentNode,
    string? TaskType,
    string? TargetColumn,
    string? PrimaryMetric,
    object? PendingInterrupt,
    object? Results,
    object? Report,
    string? ErrorMessage,
    DateTime? StartedAt,
    DateTime? CompletedAt,
    DateTime CreatedAt,
    DateTime? UpdatedAt
);

public record ExperimentStatusResponse(
    Guid Id,
    string Status,
    string ThreadId,
    string? CurrentNode,
    object? PendingInterrupt,
    string? ErrorMessage,
    DateTime? StartedAt,
    DateTime? CompletedAt
);

// ──────────── ML Model DTOs ────────────
public record MlModelResponse(
    Guid Id,
    Guid ExperimentId,
    string ModelId,
    string ModelName,
    string Algorithm,
    string? TaskType,
    string? TargetColumn,
    string? PrimaryMetric,
    double? ValidationScore,
    double? TestScore,
    string? CriticVerdict,
    string? CriticWarning,
    bool IsSelected,
    DateTime CreatedAt
);

public record MlModelDetailResponse(
    Guid Id,
    Guid ExperimentId,
    string ModelId,
    string ModelName,
    string Algorithm,
    string? TaskType,
    string? TargetColumn,
    string? PrimaryMetric,
    double? ValidationScore,
    double? TestScore,
    object? Metrics,
    object? Manifest,
    object? Versions,
    string? CriticVerdict,
    string? CriticWarning,
    bool IsSelected,
    DateTime CreatedAt
);
