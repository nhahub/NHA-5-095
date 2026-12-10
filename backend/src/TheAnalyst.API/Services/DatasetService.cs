using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class DatasetService : IDatasetService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly IConfiguration _config;
    private readonly ILogger<DatasetService> _log;

    private static readonly HashSet<string> AllowedExtensions =
        new(StringComparer.OrdinalIgnoreCase) { ".csv", ".xlsx", ".xls" };

    public DatasetService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, IConfiguration config, ILogger<DatasetService> log)
    {
        _db = db;
        _ai = ai;
        _storage = storage;
        _config = config;
        _log = log;
    }

    public async Task<Dataset> UploadAsync(Guid ownerId, IFormFile file, string name, string? description, CancellationToken ct)
    {
        if (file is null || file.Length == 0)
            throw new ArgumentException("Please select a non-empty file.");

        var maxBytes = _config.GetValue<long>("Storage:MaxUploadBytes", 104_857_600);
        if (file.Length > maxBytes)
            throw new ArgumentException($"File exceeds the {maxBytes / (1024 * 1024)} MB limit.");

        var ext = Path.GetExtension(file.FileName);
        if (!AllowedExtensions.Contains(ext))
            throw new ArgumentException("Only CSV, XLSX, and XLS files are supported.");

        var datasetId = Guid.NewGuid();
        var safeName = Path.GetFileName(file.FileName); // strip path traversal

        await using var stream = file.OpenReadStream();
        var storageKey = await _storage.SaveFileAsync(ownerId, datasetId, stream, safeName, ct);

        var dataset = new Dataset
        {
            Id = datasetId,
            OwnerId = ownerId,
            Name = name.Length > 200 ? name[..200] : name,
            Description = description,
            OriginalFileName = safeName.Length > 260 ? safeName[..260] : safeName,
            StorageKey = storageKey,
            FileFormat = ext.TrimStart('.').ToLowerInvariant(),
            ContentType = _storage.GetContentType(safeName),
            FileSizeBytes = file.Length,
            Status = DatasetStatus.Profiling
        };

        _db.Datasets.Add(dataset);

        // Create initial version (v1 = original)
        var version = new DatasetVersion
        {
            DatasetId = datasetId,
            VersionNumber = 1,
            StoragePath = storageKey,
            ChangeDescription = "Original upload",
            FileSizeBytes = file.Length
        };
        _db.DatasetVersions.Add(version);
        await _db.SaveChangesAsync(ct);

        // Profile asynchronously (inline for now; would be a background job in production)
        try
        {
            await using var profileStream = await _storage.GetFileStreamAsync(storageKey, ct);
            var profileJson = await _ai.ProfileAsync(profileStream, dataset.OriginalFileName, ct);

            using var doc = JsonDocument.Parse(profileJson);
            var root = doc.RootElement;

            dataset.ProfileJson = profileJson;
            dataset.RowCount = root.TryGetProperty("row_count", out var r) ? r.GetInt32() : null;
            dataset.ColumnCount = root.TryGetProperty("column_count", out var c) ? c.GetInt32() : null;

            // Extract schema info
            if (ProfileSchema.ReadTypes(root) is { } types)
                dataset.SchemaJson = JsonSerializer.Serialize(types);

            dataset.Status = DatasetStatus.Ready;
            version.RowCount = dataset.RowCount;
            version.ColumnCount = dataset.ColumnCount;
            version.SchemaJson = dataset.SchemaJson;
            version.ProfileJson = profileJson;

            // Also run quality
            try
            {
                await using var qualityStream = await _storage.GetFileStreamAsync(storageKey, ct);
                dataset.QualityJson = await _ai.QualityAsync(qualityStream, dataset.OriginalFileName, ct);
            }
            catch (Exception ex)
            {
                _log.LogWarning(ex, "Quality analysis failed for dataset {DatasetId}", datasetId);
            }
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Profiling failed for dataset {DatasetId}", datasetId);
            dataset.Status = DatasetStatus.Failed;
            dataset.ErrorMessage = "Profiling failed. The AI service may be unavailable.";
        }

        // Record processing job
        _db.ProcessingJobs.Add(new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.Profiling,
            Status = dataset.Status == DatasetStatus.Ready ? ProcessingJobStatus.Completed : ProcessingJobStatus.Failed,
            StartedAt = dataset.CreatedAt,
            CompletedAt = DateTime.UtcNow,
            ErrorMessage = dataset.ErrorMessage
        });

        await _db.SaveChangesAsync(ct);
        return dataset;
    }

    public async Task<(List<Dataset> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct)
    {
        var query = _db.Datasets.AsNoTracking().Where(d => d.OwnerId == ownerId);
        var total = await query.CountAsync(ct);
        var items = await query
            .OrderByDescending(d => d.CreatedAt)
            .Skip((page - 1) * pageSize)
            .Take(pageSize)
            .ToListAsync(ct);
        return (items, total);
    }

    public Task<Dataset?> GetAsync(Guid ownerId, Guid id, CancellationToken ct) =>
        _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == id && d.OwnerId == ownerId, ct);

    public async Task<Stream> DownloadAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.AsNoTracking()
            .FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");
        return await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
    }

    public async Task<object?> GetPreviewAsync(Guid ownerId, Guid datasetId, int page, int pageSize, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            var json = await _ai.PreviewAsync(stream, dataset.OriginalFileName, page, pageSize, ct);
            using var previewDoc = JsonDocument.Parse(json);
            var pRoot = previewDoc.RootElement;
            return new
            {
                rows = pRoot.TryGetProperty("total_rows", out var tr) ? tr.GetInt32() : dataset.RowCount,
                columns = pRoot.TryGetProperty("total_columns", out var tc) ? tc.GetInt32() : dataset.ColumnCount,
                columnNames = pRoot.TryGetProperty("column_names", out var pcn) ? JsonSerializer.Deserialize<List<string>>(pcn.GetRawText()) : new List<string>(),
                dtypes = pRoot.TryGetProperty("dtypes", out var pdt) ? JsonSerializer.Deserialize<Dictionary<string, string>>(pdt.GetRawText()) : new Dictionary<string, string>(),
                sampleRows = pRoot.TryGetProperty("rows", out var pr) ? JsonSerializer.Deserialize<JsonElement>(pr.GetRawText()) : (JsonElement?)null,
                hasNext = pRoot.TryGetProperty("has_next", out var hn) && hn.GetBoolean(),
                page,
                pageSize
            };
        }
        catch (Exception ex)
        {
            _log.LogDebug(ex, "Live row preview unavailable for dataset {DatasetId}; falling back to profile metadata.", datasetId);
        }

        if (dataset.ProfileJson is null) return null;

        using var doc = JsonDocument.Parse(dataset.ProfileJson);
        var root = doc.RootElement;

        var types = ProfileSchema.ReadTypes(root);

        return new
        {
            rows = dataset.RowCount,
            columns = dataset.ColumnCount,
            columnNames = root.TryGetProperty("column_names", out var cn)
                ? JsonSerializer.Deserialize<List<string>>(cn.GetRawText()) : types?.Keys.ToList(),
            dtypes = types,
            sampleRows = Array.Empty<object>(),
            hasNext = false,
            page,
            pageSize
        };
    }

    public async Task<List<ProcessingJob>> GetJobsAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        return await _db.ProcessingJobs.AsNoTracking()
            .Where(j => j.DatasetId == datasetId)
            .OrderByDescending(j => j.CreatedAt)
            .Take(50)
            .ToListAsync(ct);
    }

    public async Task<string> GetDistributionsAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        if (dataset.Status == DatasetStatus.Failed)
            throw new InvalidOperationException("Dataset profiling failed. Please reprocess before analyzing distributions.");
        await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
        return await _ai.DistributionsAsync(stream, dataset.OriginalFileName, requestJson, ct);
    }

    public async Task<string> GetRecommendationsAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        if (dataset.Status == DatasetStatus.Failed)
            throw new InvalidOperationException("Dataset profiling failed. Please reprocess first.");
        await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
        return await _ai.RecommendationsAsync(stream, dataset.OriginalFileName, ct);
    }

    public async Task<object?> GetSchemaAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        if (dataset.ProfileJson is null) return null;

        using var doc = JsonDocument.Parse(dataset.ProfileJson);
        var root = doc.RootElement;

        var types = ProfileSchema.ReadTypes(root);

        return new
        {
            columns = root.TryGetProperty("column_names", out var cn)
                ? JsonSerializer.Deserialize<List<string>>(cn.GetRawText()) : types?.Keys.ToList(),
            dtypes = types,
            numericColumns = root.TryGetProperty("numeric_columns", out var nc)
                ? JsonSerializer.Deserialize<List<string>>(nc.GetRawText()) : types?.Where(column => column.Value == "numeric").Select(column => column.Key).ToList(),
            categoricalColumns = root.TryGetProperty("categorical_columns", out var cc)
                ? JsonSerializer.Deserialize<List<string>>(cc.GetRawText()) : types?.Where(column => column.Value == "categorical").Select(column => column.Key).ToList(),
            rowCount = dataset.RowCount,
            columnCount = dataset.ColumnCount
        };
    }

    public async Task<List<DatasetVersion>> GetVersionsAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        return await _db.DatasetVersions.AsNoTracking()
            .Where(v => v.DatasetId == datasetId)
            .OrderByDescending(v => v.VersionNumber)
            .ToListAsync(ct);
    }

    public async Task<DatasetVersion?> GetVersionAsync(Guid ownerId, Guid datasetId, Guid versionId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        return await _db.DatasetVersions.AsNoTracking()
            .FirstOrDefaultAsync(v => v.Id == versionId && v.DatasetId == datasetId, ct);
    }

    public async Task SoftDeleteAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");
        dataset.IsDeleted = true;
        dataset.Status = DatasetStatus.Deleted;
        await _db.SaveChangesAsync(ct);
    }

    public async Task ReprocessAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        dataset.Status = DatasetStatus.Profiling;
        dataset.ErrorMessage = null;

        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.Profiling,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow
        };
        _db.ProcessingJobs.Add(job);

        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            var profileJson = await _ai.ProfileAsync(stream, dataset.OriginalFileName, ct);

            using var doc = JsonDocument.Parse(profileJson);
            var root = doc.RootElement;
            dataset.ProfileJson = profileJson;
            dataset.RowCount = root.TryGetProperty("row_count", out var r) ? r.GetInt32() : null;
            dataset.ColumnCount = root.TryGetProperty("column_count", out var c) ? c.GetInt32() : null;
            if (ProfileSchema.ReadTypes(root) is { } types)
                dataset.SchemaJson = JsonSerializer.Serialize(types);
            dataset.Status = DatasetStatus.Ready;

            await using var qualityStream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            dataset.QualityJson = await _ai.QualityAsync(qualityStream, dataset.OriginalFileName, ct);
            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Reprocessing failed for dataset {DatasetId}", datasetId);
            dataset.Status = DatasetStatus.Failed;
            dataset.ErrorMessage = "Reprocessing failed.";
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
        }

        await _db.SaveChangesAsync(ct);
    }

    private async Task<Dataset> GetOwnedDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct) =>
        await _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
        ?? throw new KeyNotFoundException("Dataset not found.");
}
