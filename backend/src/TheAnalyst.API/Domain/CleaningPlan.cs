using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class CleaningPlan : BaseEntity
{
    public string Name { get; set; } = string.Empty;
    public string? Description { get; set; }
    public CleaningPlanStatus Status { get; set; } = CleaningPlanStatus.Proposed;
    public string Operations { get; set; } = "[]"; // JSON array of cleaning operations
    public string? PreviewResult { get; set; }      // JSON
    public string? ExecutionResult { get; set; }    // JSON
    public int? AffectedRowCount { get; set; }
    public DateTime? ApprovedAt { get; set; }
    public DateTime? ExecutedAt { get; set; }
    public DateTime? RejectedAt { get; set; }

    // Foreign keys
    public Guid DatasetId { get; set; }
    public Dataset Dataset { get; set; } = null!;

    public Guid? SourceVersionId { get; set; }
    public DatasetVersion? SourceVersion { get; set; }

    public Guid? ResultVersionId { get; set; }
    public DatasetVersion? ResultVersion { get; set; }
}
