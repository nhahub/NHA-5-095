using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class ProfilingService : IProfilingService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly ILogger<ProfilingService> _log;

    public ProfilingService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, ILogger<ProfilingService> log)
    {
        _db = db;
        _ai = ai;
        _storage = storage;
        _log = log;
    }

    public async Task ProfileDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        dataset.Status = DatasetStatus.Profiling;
        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.Profiling,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow
        };
        _db.ProcessingJobs.Add(job);
        await _db.SaveChangesAsync(ct);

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

            // Also run quality
            try
            {
                await using var qStream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
                dataset.QualityJson = await _ai.QualityAsync(qStream, dataset.OriginalFileName, ct);
            }
            catch (Exception ex)
            {
                _log.LogWarning(ex, "Quality analysis failed for dataset {Id}", datasetId);
            }

            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
            job.Result = profileJson;
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Profiling failed for dataset {Id}", datasetId);
            dataset.Status = DatasetStatus.Failed;
            dataset.ErrorMessage = "Profiling failed.";
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
        }

        await _db.SaveChangesAsync(ct);
    }

    public async Task<object?> GetProfileAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");
        if (dataset.ProfileJson is null) return null;
        return JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson);
    }

    public async Task<object?> GetQualityAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");
        if (dataset.QualityJson is null) return null;
        return JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson);
    }
}
