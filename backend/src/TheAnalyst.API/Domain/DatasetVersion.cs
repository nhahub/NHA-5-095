namespace TheAnalyst.API.Domain;

public class DatasetVersion : BaseEntity
{
    public int VersionNumber { get; set; }
    public string StoragePath { get; set; } = string.Empty;
    public string? ChangeDescription { get; set; }
    public long FileSizeBytes { get; set; }
    public int? RowCount { get; set; }
    public int? ColumnCount { get; set; }
    public string? SchemaJson { get; set; }
    public string? ProfileJson { get; set; }

    // Foreign keys
    public Guid DatasetId { get; set; }
    public Dataset Dataset { get; set; } = null!;

    public Guid? CleaningPlanId { get; set; }
    public CleaningPlan? CleaningPlan { get; set; }

    public Guid? SourceVersionId { get; set; }
    public DatasetVersion? SourceVersion { get; set; }
}
