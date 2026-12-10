using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class MetricsService : IMetricsService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly ILogger<MetricsService> _log;

    public MetricsService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, ILogger<MetricsService> log)
    {
        _db = db; _ai = ai; _storage = storage; _log = log;
    }

    public async Task<string> CalculateMetricsAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct, bool persist = true)
    {
        var dataset = await GetReadyDatasetAsync(ownerId, datasetId, ct);
        if (!persist)
        {
            await using var file = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            return await _ai.MetricsAsync(file, dataset.OriginalFileName, requestJson, ct);
        }

        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.MetricsCalculation,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow,
            Parameters = requestJson
        };
        _db.ProcessingJobs.Add(job);
        await _db.SaveChangesAsync(ct);

        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            var metricsJson = await _ai.MetricsAsync(stream, dataset.OriginalFileName, requestJson, ct);

            dataset.MetricsJson = metricsJson;
            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
            job.Result = metricsJson;
            await _db.SaveChangesAsync(ct);
            return metricsJson;
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Metrics calculation failed for dataset {DatasetId}", datasetId);
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
            await _db.SaveChangesAsync(ct);
            throw;
        }
    }

    public async Task<object?> GetMetricsAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        if (dataset.MetricsJson is null) return null;
        return JsonSerializer.Deserialize<JsonElement>(dataset.MetricsJson);
    }

    public async Task<string> DetectAnomaliesAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct)
    {
        var dataset = await GetReadyDatasetAsync(ownerId, datasetId, ct);

        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.AnomalyDetection,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow,
            Parameters = requestJson
        };
        _db.ProcessingJobs.Add(job);
        await _db.SaveChangesAsync(ct);

        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            var anomaliesJson = await _ai.AnomaliesAsync(stream, dataset.OriginalFileName, requestJson, ct);

            dataset.AnomaliesJson = anomaliesJson;
            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
            job.Result = anomaliesJson;
            await _db.SaveChangesAsync(ct);
            return anomaliesJson;
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Anomaly detection failed for dataset {DatasetId}", datasetId);
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
            await _db.SaveChangesAsync(ct);
            throw;
        }
    }

    public async Task<object?> GetAnomaliesAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        if (dataset.AnomaliesJson is null) return null;
        return JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson);
    }

    public async Task<string> AnalyzeAsync(Guid ownerId, Guid datasetId, string question, CancellationToken ct)
    {
        var dataset = await GetReadyDatasetAsync(ownerId, datasetId, ct);

        // Build context from persisted profile/metrics/anomalies
        var context = new
        {
            question,
            profile_data = dataset.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson) : (JsonElement?)null,
            metrics_results = dataset.MetricsJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.MetricsJson) : (JsonElement?)null,
            anomalies = dataset.AnomaliesJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson) : (JsonElement?)null,
            quality_data = dataset.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson) : (JsonElement?)null,
            dataset_name = dataset.Name,
            row_count = dataset.RowCount,
            column_count = dataset.ColumnCount
        };

        var contextJson = JsonSerializer.Serialize(context);
        return await _ai.AnalyzeAsync(contextJson, ct);
    }

    public async Task<object?> GetInsightsAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        // Return combined profile + metrics + anomalies as insights
        return new
        {
            profile = dataset.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson) : (JsonElement?)null,
            metrics = dataset.MetricsJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.MetricsJson) : (JsonElement?)null,
            anomalies = dataset.AnomaliesJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson) : (JsonElement?)null,
            quality = dataset.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson) : (JsonElement?)null
        };
    }

    private async Task<Dataset> GetReadyDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");
        if (dataset.Status == DatasetStatus.Failed)
            throw new InvalidOperationException("Dataset profiling failed. Please reprocess before requesting metrics.");
        if (dataset.Status == DatasetStatus.Profiling)
            throw new InvalidOperationException("Dataset is still being profiled. Please wait.");
        return dataset;
    }

    private async Task<Dataset> GetOwnedDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct) =>
        await _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
        ?? throw new KeyNotFoundException("Dataset not found.");
}
