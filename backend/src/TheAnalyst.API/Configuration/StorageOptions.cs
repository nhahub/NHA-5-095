using System.ComponentModel.DataAnnotations;

namespace TheAnalyst.API.Configuration;

public sealed class StorageOptions
{
    public const string SectionName = "Storage";

    /// <summary>Storage backend mode: "s3" or "local".</summary>
    public string Backend { get; set; } = "s3";

    /// <summary>S3 bucket name (required when Backend=s3).</summary>
    public string Bucket { get; set; } = string.Empty;

    /// <summary>AWS Region for S3 operations.</summary>
    public string Region { get; set; } = "eu-north-1";

    /// <summary>Maximum upload size in bytes (default 100 MB).</summary>
    [Range(1, 500 * 1024 * 1024)]
    public long MaxUploadBytes { get; set; } = 104_857_600;

    public string UploadsPrefix { get; set; } = "uploads/";
    public string ProcessedPrefix { get; set; } = "processed/";
    public string ArtifactsPrefix { get; set; } = "artifacts/";
    public string ReportsPrefix { get; set; } = "reports/";
    public string TrackingPrefix { get; set; } = "tracking/";

    [Range(60, 86400)]
    public int PresignedUrlExpirationSeconds { get; set; } = 900;

    public string ServerSideEncryption { get; set; } = "AES256";

    [Range(1, 120)]
    public int ConnectTimeoutSeconds { get; set; } = 10;

    [Range(1, 600)]
    public int ReadTimeoutSeconds { get; set; } = 60;

    [Range(0, 10)]
    public int MaxRetries { get; set; } = 3;

    public string? ServiceUrl { get; set; }
    public string? AccessKey { get; set; }
    public string? SecretKey { get; set; }
}
