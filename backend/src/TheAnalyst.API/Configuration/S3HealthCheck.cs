using Amazon.S3;
using Amazon.S3.Model;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Microsoft.Extensions.Options;

namespace TheAnalyst.API.Configuration;

/// <summary>
/// Health check that verifies the configured S3 bucket is accessible when S3 storage is active.
/// </summary>
public sealed class S3HealthCheck : IHealthCheck
{
    private readonly IServiceProvider _services;
    private readonly StorageOptions _options;

    public S3HealthCheck(IServiceProvider services, IOptions<StorageOptions> options)
    {
        _services = services;
        _options = options.Value;
    }

    public async Task<HealthCheckResult> CheckHealthAsync(
        HealthCheckContext context, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(_options.Bucket) ||
            string.Equals(_options.Backend, "local", StringComparison.OrdinalIgnoreCase))
        {
            return HealthCheckResult.Healthy("Local filesystem storage active.");
        }

        var s3 = _services.GetService<IAmazonS3>();
        if (s3 is null)
            return HealthCheckResult.Unhealthy("S3 client is not registered.");

        try
        {
            await s3.ListObjectsV2Async(new ListObjectsV2Request
            {
                BucketName = _options.Bucket,
                MaxKeys = 1
            }, ct);
            return HealthCheckResult.Healthy("S3 bucket is accessible.");
        }
        catch (Exception ex)
        {
            return HealthCheckResult.Unhealthy("S3 bucket is not accessible.", ex);
        }
    }
}
