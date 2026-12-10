using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class Experiment : BaseEntity
{
    public string Name { get; set; } = string.Empty;
    public string Objective { get; set; } = string.Empty;
    public ExperimentStatus Status { get; set; } = ExperimentStatus.Pending;

    /// <summary>Thread identifier used by the Python LangGraph checkpointer.</summary>
    public string ThreadId { get; set; } = string.Empty;
    public string? PythonExperimentId { get; set; }
    public string? PythonRunId { get; set; }
    public string? CurrentNode { get; set; }
    public string? TaskType { get; set; }
    public string? TargetColumn { get; set; }
    public string? PrimaryMetric { get; set; }

    public string? PendingInterruptJson { get; set; }
    public string? ResultsJson { get; set; }
    public string? LogsJson { get; set; }
    public string? ReportJson { get; set; }
    public string? ErrorMessage { get; set; }

    // Durable PostgreSQL job queue & S3 artifact metadata
    public string? PendingKind { get; set; }
    public string? PendingDecisionJson { get; set; }
    public bool PendingRetryFailed { get; set; }
    public string? LeaseOwner { get; set; }
    public DateTime? LeaseExpiresAt { get; set; }
    public DateTime? HeartbeatAt { get; set; }
    public int RetryCount { get; set; }
    public int MaxRetries { get; set; } = 2;
    public string? ArtifactStorageKey { get; set; }
    public string? ReportPdfStorageKey { get; set; }

    public DateTime? StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public DateTime? CanceledAt { get; set; }

    // Foreign keys
    public Guid DatasetId { get; set; }
    public Dataset Dataset { get; set; } = null!;

    public Guid OwnerId { get; set; }
    public ApplicationUser Owner { get; set; } = null!;

    // Navigation
    public ICollection<MlModel> Models { get; set; } = new List<MlModel>();
}
