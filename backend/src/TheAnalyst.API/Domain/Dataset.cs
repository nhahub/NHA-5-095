using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class Dataset : BaseEntity
{
    public string Name { get; set; } = string.Empty;
    public string? Description { get; set; }
    public string OriginalFileName { get; set; } = string.Empty;
    public string StorageKey { get; set; } = string.Empty;
    public string FileFormat { get; set; } = string.Empty; // csv, xlsx, xls
    public string? ContentType { get; set; }
    public long FileSizeBytes { get; set; }
    public DatasetStatus Status { get; set; } = DatasetStatus.Uploaded;
    public string? ProfileJson { get; set; }    // Serialized profiling results
    public string? SchemaJson { get; set; }     // Serialized inferred schema
    public string? QualityJson { get; set; }    // Serialized quality report
    public string? MetricsJson { get; set; }    // Serialized latest metrics
    public string? AnomaliesJson { get; set; }  // Serialized anomaly results
    public int? RowCount { get; set; }
    public int? ColumnCount { get; set; }
    public string? ErrorMessage { get; set; }
    public bool IsDeleted { get; set; }

    // Foreign keys
    public Guid OwnerId { get; set; }
    public ApplicationUser Owner { get; set; } = null!;

    // Navigation
    public ICollection<DatasetVersion> Versions { get; set; } = new List<DatasetVersion>();
    public ICollection<ProcessingJob> ProcessingJobs { get; set; } = new List<ProcessingJob>();
    public ICollection<CleaningPlan> CleaningPlans { get; set; } = new List<CleaningPlan>();
    public ICollection<AnalystReport> Reports { get; set; } = new List<AnalystReport>();
}
