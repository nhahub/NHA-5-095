using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class AnalystReport : BaseEntity
{
    public string Title { get; set; } = string.Empty;
    public string? Description { get; set; }
    public ReportStatus Status { get; set; } = ReportStatus.Pending;
    public ReportFormat Format { get; set; } = ReportFormat.Html;
    public string? Content { get; set; }        // HTML or JSON content
    public string? StoragePath { get; set; }    // Path to generated file
    public string? Metrics { get; set; }        // JSON
    public string? Findings { get; set; }       // JSON
    public string? Recommendations { get; set; }// JSON
    public string? AnomalySummary { get; set; } // JSON
    public DateTime? GeneratedAt { get; set; }
    public string? ErrorMessage { get; set; }

    // Foreign keys
    public Guid DatasetId { get; set; }
    public Dataset Dataset { get; set; } = null!;

    public Guid? DatasetVersionId { get; set; }
    public DatasetVersion? DatasetVersion { get; set; }

    public Guid UserId { get; set; }
    public ApplicationUser User { get; set; } = null!;
}
