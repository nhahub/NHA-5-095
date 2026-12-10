using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class ProcessingJob : BaseEntity
{
    public ProcessingJobType JobType { get; set; }
    public ProcessingJobStatus Status { get; set; } = ProcessingJobStatus.Pending;
    public string? Parameters { get; set; }   // JSON
    public string? Result { get; set; }        // JSON
    public string? ErrorMessage { get; set; }
    public DateTime? StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public int RetryCount { get; set; }
    public int MaxRetries { get; set; } = 3;
    public string? CorrelationId { get; set; }

    // Foreign keys
    public Guid DatasetId { get; set; }
    public Dataset Dataset { get; set; } = null!;

    public Guid? DatasetVersionId { get; set; }
    public DatasetVersion? DatasetVersion { get; set; }
}
