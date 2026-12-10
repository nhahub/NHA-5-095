using TheAnalyst.API.Application.Abstraction;

namespace TheAnalyst.API.Services;

public sealed class LocalFileStorageService : IFileStorageService
{
    private readonly string _rootPath;

    public LocalFileStorageService(IConfiguration config, IWebHostEnvironment env)
    {
        var root = config["Storage:RootPath"] ?? config["DATA_DIR"] ?? "uploads";
        _rootPath = Path.IsPathRooted(root) ? root : Path.Combine(env.ContentRootPath, root);
    }

    public Task<string> SaveFileAsync(Guid ownerId, Guid datasetId, Stream fileStream, string fileName, CancellationToken ct)
    {
        var ext = Path.GetExtension(fileName).ToLowerInvariant();
        return SaveObjectAsync("uploads/", ownerId, datasetId, $"{datasetId:N}{ext}", fileStream, ct);
    }

    public async Task<string> SaveObjectAsync(
        string prefix, Guid ownerId, Guid entityId, string fileName, Stream content, CancellationToken ct)
    {
        var cleanPrefix = (prefix ?? "uploads/").Trim().Replace('\\', '/').Trim('/');
        if (string.IsNullOrEmpty(cleanPrefix) || cleanPrefix.Contains("..", StringComparison.Ordinal))
            cleanPrefix = "uploads";
        var safeName = S3FileStorageService.SanitizeFileName(fileName);
        var folder = Path.Combine(_rootPath, cleanPrefix, ownerId.ToString("N"), entityId.ToString("N"));
        Directory.CreateDirectory(folder);

        var storagePath = Path.Combine(folder, safeName);
        var fullRoot = Path.GetFullPath(_rootPath);
        var fullTarget = Path.GetFullPath(storagePath);
        if (!fullTarget.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Resolved storage path escapes storage root.");

        await using var output = new FileStream(fullTarget, FileMode.Create, FileAccess.Write, FileShare.None);
        await content.CopyToAsync(output, ct);
        return fullTarget;
    }

    public Task<Stream> GetFileStreamAsync(string storageKey, CancellationToken ct)
    {
        if (!File.Exists(storageKey))
            throw new FileNotFoundException("Stored file not found.", storageKey);
        return Task.FromResult<Stream>(File.OpenRead(storageKey));
    }

    public Task<bool> ExistsAsync(string storageKey, CancellationToken ct) =>
        Task.FromResult(!string.IsNullOrWhiteSpace(storageKey) && File.Exists(storageKey));

    public Task DeleteFileAsync(string storageKey, CancellationToken ct)
    {
        if (!string.IsNullOrWhiteSpace(storageKey) && File.Exists(storageKey))
            File.Delete(storageKey);
        return Task.CompletedTask;
    }

    public Task<string?> GetPresignedDownloadUrlAsync(
        string storageKey, string downloadFileName, TimeSpan? expiry, CancellationToken ct) =>
        Task.FromResult<string?>(null);

    public string GetContentType(string fileName) => S3FileStorageService.GetMimeType(fileName);
}
