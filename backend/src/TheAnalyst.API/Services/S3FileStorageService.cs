using System.Net;
using System.Text.RegularExpressions;
using Amazon.S3;
using Amazon.S3.Model;
using Microsoft.Extensions.Options;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Configuration;

namespace TheAnalyst.API.Services;

public sealed partial class S3FileStorageService : IFileStorageService
{
    private readonly IAmazonS3 _s3;
    private readonly StorageOptions _options;

    public S3FileStorageService(IAmazonS3 s3, IOptions<StorageOptions> options)
    {
        _s3 = s3;
        _options = options.Value;
    }

    public Task<string> SaveFileAsync(Guid ownerId, Guid datasetId, Stream fileStream, string fileName, CancellationToken ct)
    {
        var ext = Path.GetExtension(fileName).ToLowerInvariant();
        var objectName = $"{datasetId:N}{ext}";
        return SaveObjectAsync(_options.UploadsPrefix, ownerId, datasetId, objectName, fileStream, ct);
    }

    public async Task<string> SaveObjectAsync(
        string prefix, Guid ownerId, Guid entityId, string fileName, Stream content, CancellationToken ct)
    {
        var normalizedPrefix = NormalizePrefix(prefix);
        var safeName = SanitizeFileName(fileName);
        var key = $"{normalizedPrefix}{ownerId:N}/{entityId:N}/{safeName}";

        var request = new PutObjectRequest
        {
            BucketName = _options.Bucket,
            Key = key,
            InputStream = content,
            ContentType = GetContentType(safeName),
            AutoCloseStream = false
        };

        if (string.Equals(_options.ServerSideEncryption, "AES256", StringComparison.OrdinalIgnoreCase))
            request.ServerSideEncryptionMethod = ServerSideEncryptionMethod.AES256;

        await _s3.PutObjectAsync(request, ct);
        return key;
    }

    public async Task<Stream> GetFileStreamAsync(string storageKey, CancellationToken ct)
    {
        try
        {
            var response = await _s3.GetObjectAsync(new GetObjectRequest
            {
                BucketName = _options.Bucket,
                Key = storageKey
            }, ct);
            return response.ResponseStream;
        }
        catch (AmazonS3Exception ex) when (ex.StatusCode == HttpStatusCode.NotFound)
        {
            throw new FileNotFoundException($"Stored object not found: {storageKey}", storageKey);
        }
    }

    public async Task<bool> ExistsAsync(string storageKey, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(storageKey))
            return false;
        try
        {
            await _s3.GetObjectMetadataAsync(new GetObjectMetadataRequest
            {
                BucketName = _options.Bucket,
                Key = storageKey
            }, ct);
            return true;
        }
        catch (AmazonS3Exception ex) when (ex.StatusCode == HttpStatusCode.NotFound)
        {
            return false;
        }
    }

    public async Task DeleteFileAsync(string storageKey, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(storageKey))
            return;
        await _s3.DeleteObjectAsync(new DeleteObjectRequest
        {
            BucketName = _options.Bucket,
            Key = storageKey
        }, ct);
    }

    public async Task<string?> GetPresignedDownloadUrlAsync(
        string storageKey, string downloadFileName, TimeSpan? expiry, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(storageKey))
            return null;

        var ttl = expiry ?? TimeSpan.FromSeconds(Math.Clamp(_options.PresignedUrlExpirationSeconds, 60, 86400));
        var safeDownload = SanitizeFileName(downloadFileName);
        var url = await _s3.GetPreSignedURLAsync(new GetPreSignedUrlRequest
        {
            BucketName = _options.Bucket,
            Key = storageKey,
            Verb = HttpVerb.GET,
            Expires = DateTime.UtcNow.Add(ttl),
            ResponseHeaderOverrides = new ResponseHeaderOverrides
            {
                ContentDisposition = $"attachment; filename=\"{safeDownload}\""
            }
        });
        return url;
    }

    public string GetContentType(string fileName) => GetMimeType(fileName);

    public static string GetMimeType(string fileName)
    {
        var ext = Path.GetExtension(fileName).ToLowerInvariant();
        return ext switch
        {
            ".csv" => "text/csv",
            ".xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".xls" => "application/vnd.ms-excel",
            ".zip" => "application/zip",
            ".pdf" => "application/pdf",
            ".json" => "application/json",
            _ => "application/octet-stream"
        };
    }

    public static string SanitizeFileName(string fileName)
    {
        var baseName = Path.GetFileName(fileName ?? string.Empty);
        var cleaned = SafeFileNameRegex().Replace(baseName, "_").Trim('.', '_');
        return string.IsNullOrWhiteSpace(cleaned) ? "file.bin" : cleaned;
    }

    private string NormalizePrefix(string prefix)
    {
        var p = (prefix ?? string.Empty).Trim().Replace('\\', '/').Trim('/');
        if (string.IsNullOrEmpty(p) || p.Contains("..", StringComparison.Ordinal))
            p = (_options.UploadsPrefix ?? "uploads/").Trim('/');
        return p + "/";
    }

    [GeneratedRegex("[^A-Za-z0-9._-]+")]
    private static partial Regex SafeFileNameRegex();
}
