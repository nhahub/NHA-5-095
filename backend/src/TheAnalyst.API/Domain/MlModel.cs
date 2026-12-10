namespace TheAnalyst.API.Domain;

public class MlModel : BaseEntity
{
    public string ModelId { get; set; } = string.Empty;
    public string ModelName { get; set; } = string.Empty;
    public string Algorithm { get; set; } = string.Empty;
    public string? TaskType { get; set; }
    public string? TargetColumn { get; set; }
    public string? PrimaryMetric { get; set; }
    public double? ValidationScore { get; set; }
    public double? TestScore { get; set; }
    public string? MetricsJson { get; set; }
    public string? ManifestJson { get; set; }
    public string? VersionsJson { get; set; }
    public string? CriticVerdict { get; set; }
    public string? CriticWarning { get; set; }
    public bool IsSelected { get; set; }
    public string? ArtifactStorageKey { get; set; }
    public string? ReportPdfStorageKey { get; set; }

    // Foreign keys
    public Guid ExperimentId { get; set; }
    public Experiment Experiment { get; set; } = null!;

    public Guid OwnerId { get; set; }
    public ApplicationUser Owner { get; set; } = null!;
}
