using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class CleaningService : ICleaningService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly ILogger<CleaningService> _log;

    public CleaningService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, ILogger<CleaningService> log)
    {
        _db = db; _ai = ai; _storage = storage; _log = log;
    }

    public async Task<CleaningPlan> CreatePlanAsync(Guid ownerId, Guid datasetId, string name, string? description, string operationsJson, CancellationToken ct)
    {
        var dataset = await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        var latestVersion = await _db.DatasetVersions.AsNoTracking()
            .Where(v => v.DatasetId == datasetId && v.StoragePath == dataset.StorageKey)
            .OrderByDescending(v => v.VersionNumber)
            .FirstOrDefaultAsync(ct);

        // Validate operations JSON is a valid array
        try { using var _ = JsonDocument.Parse(operationsJson); }
        catch { throw new ArgumentException("Operations must be valid JSON."); }
        _ = ToPythonRequest(operationsJson); // validates operation types early

        // Generate preview from Python service
        string? previewResult = null;
        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            previewResult = await _ai.CleaningPreviewAsync(stream, dataset.OriginalFileName, ToPythonRequest(operationsJson), ct);
        }
        catch (Exception ex)
        {
            _log.LogWarning(ex, "Cleaning preview failed for dataset {DatasetId}", datasetId);
        }

        var plan = new CleaningPlan
        {
            Name = name,
            Description = description,
            DatasetId = datasetId,
            SourceVersionId = latestVersion?.Id,
            Operations = operationsJson,
            PreviewResult = previewResult,
            Status = CleaningPlanStatus.Proposed
        };

        _db.CleaningPlans.Add(plan);
        await _db.SaveChangesAsync(ct);
        return plan;
    }

    public async Task<List<CleaningPlan>> ListPlansAsync(Guid ownerId, Guid datasetId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        return await _db.CleaningPlans.AsNoTracking()
            .Where(p => p.DatasetId == datasetId)
            .OrderByDescending(p => p.CreatedAt)
            .ToListAsync(ct);
    }

    public async Task<CleaningPlan?> GetPlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        return await _db.CleaningPlans.AsNoTracking()
            .FirstOrDefaultAsync(p => p.Id == planId && p.DatasetId == datasetId, ct);
    }

    public async Task ApprovePlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        var plan = await _db.CleaningPlans.FirstOrDefaultAsync(p => p.Id == planId && p.DatasetId == datasetId, ct)
            ?? throw new KeyNotFoundException("Cleaning plan not found.");

        if (plan.Status != CleaningPlanStatus.Proposed)
            throw new InvalidOperationException($"Cannot approve a plan with status '{plan.Status}'. Only 'Proposed' plans can be approved.");

        plan.Status = CleaningPlanStatus.Approved;
        plan.ApprovedAt = DateTime.UtcNow;
        await _db.SaveChangesAsync(ct);
    }

    public async Task RejectPlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct)
    {
        await GetOwnedDatasetAsync(ownerId, datasetId, ct);
        var plan = await _db.CleaningPlans.FirstOrDefaultAsync(p => p.Id == planId && p.DatasetId == datasetId, ct)
            ?? throw new KeyNotFoundException("Cleaning plan not found.");

        if (plan.Status != CleaningPlanStatus.Proposed)
            throw new InvalidOperationException($"Cannot reject a plan with status '{plan.Status}'. Only 'Proposed' plans can be rejected.");

        plan.Status = CleaningPlanStatus.Rejected;
        plan.RejectedAt = DateTime.UtcNow;
        await _db.SaveChangesAsync(ct);
    }

    public async Task ExecutePlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct)
    {
        var dataset = await _db.Datasets.FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        var plan = await _db.CleaningPlans.FirstOrDefaultAsync(p => p.Id == planId && p.DatasetId == datasetId, ct)
            ?? throw new KeyNotFoundException("Cleaning plan not found.");

        if (plan.Status != CleaningPlanStatus.Approved)
            throw new InvalidOperationException($"Cannot execute a plan with status '{plan.Status}'. Only 'Approved' plans can be executed.");

        plan.Status = CleaningPlanStatus.Executing;
        dataset.Status = DatasetStatus.Cleaning;
        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.Cleaning,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow,
            Parameters = plan.Operations
        };
        _db.ProcessingJobs.Add(job);
        await _db.SaveChangesAsync(ct);

        try
        {
            await using var stream = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
            var (fileBytes, resultJson) = await _ai.CleaningExecuteAsync(stream, dataset.OriginalFileName, ToPythonRequest(plan.Operations), ct);

            // Get next version number
            var maxVersion = await _db.DatasetVersions
                .Where(v => v.DatasetId == datasetId)
                .MaxAsync(v => (int?)v.VersionNumber, ct) ?? 0;

            var newVersionId = Guid.NewGuid();
            // Save cleaned file
            using var cleanedStream = new MemoryStream(fileBytes);
            var cleanedFileName = $"cleaned_{Path.GetFileNameWithoutExtension(dataset.OriginalFileName)}.csv";
            var cleanedPath = await _storage.SaveFileAsync(ownerId, newVersionId, cleanedStream, cleanedFileName, ct);

            // Parse result to get counts
            int? affectedRows = null;
            using var resultDoc = JsonDocument.Parse(resultJson);
            if (resultDoc.RootElement.TryGetProperty("affected_rows", out var ar))
                affectedRows = ar.GetInt32();

            var newVersion = new DatasetVersion
            {
                Id = newVersionId,
                DatasetId = datasetId,
                VersionNumber = maxVersion + 1,
                StoragePath = cleanedPath,
                ChangeDescription = $"Cleaned by plan: {plan.Name}",
                FileSizeBytes = fileBytes.Length,
                CleaningPlanId = planId,
                SourceVersionId = plan.SourceVersionId
            };

            _db.DatasetVersions.Add(newVersion);

            plan.Status = CleaningPlanStatus.Completed;
            plan.ExecutedAt = DateTime.UtcNow;
            plan.ExecutionResult = resultJson;
            plan.AffectedRowCount = affectedRows;
            plan.ResultVersionId = newVersionId;

            dataset.StorageKey = cleanedPath;
            dataset.OriginalFileName = cleanedFileName;
            dataset.FileFormat = "csv";
            dataset.ContentType = "text/csv";
            dataset.FileSizeBytes = fileBytes.Length;
            dataset.Status = DatasetStatus.Ready;
            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
            job.Result = resultJson;

            // Re-profile and re-assess quality on the cleaned active version
            try
            {
                await using var profileStream = await _storage.GetFileStreamAsync(cleanedPath, ct);
                var profileJson = await _ai.ProfileAsync(profileStream, cleanedFileName, ct);
                using var profileDoc = JsonDocument.Parse(profileJson);
                var pRoot = profileDoc.RootElement;
                newVersion.RowCount = pRoot.TryGetProperty("row_count", out var r) ? r.GetInt32() : null;
                newVersion.ColumnCount = pRoot.TryGetProperty("column_count", out var c) ? c.GetInt32() : null;
                newVersion.ProfileJson = profileJson;
                if (ProfileSchema.ReadTypes(pRoot) is { } types)
                    newVersion.SchemaJson = JsonSerializer.Serialize(types);

                dataset.RowCount = newVersion.RowCount ?? dataset.RowCount;
                dataset.ColumnCount = newVersion.ColumnCount ?? dataset.ColumnCount;
                dataset.ProfileJson = profileJson;
                dataset.SchemaJson = newVersion.SchemaJson ?? dataset.SchemaJson;

                try
                {
                    await using var qualityStream = await _storage.GetFileStreamAsync(cleanedPath, ct);
                    dataset.QualityJson = await _ai.QualityAsync(qualityStream, cleanedFileName, ct);
                }
                catch (Exception qex)
                {
                    _log.LogWarning(qex, "Post-cleaning quality check failed for dataset {DatasetId}", datasetId);
                }

                if (affectedRows is null && newVersion.RowCount is int cleanedRows)
                {
                    var prevRows = resultDoc.RootElement.TryGetProperty("rows_before", out var rb) && rb.ValueKind == JsonValueKind.Number
                        ? rb.GetInt32()
                        : cleanedRows;
                    plan.AffectedRowCount = Math.Max(0, prevRows - cleanedRows);
                    plan.ExecutionResult = JsonSerializer.Serialize(new { rows_removed = plan.AffectedRowCount, final_rows = cleanedRows });
                    job.Result = plan.ExecutionResult;
                }
            }
            catch (Exception ex)
            {
                _log.LogWarning(ex, "Post-cleaning profiling failed for version {VersionId}", newVersionId);
            }
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Cleaning execution failed for plan {PlanId}", planId);
            plan.Status = CleaningPlanStatus.Failed;
            dataset.Status = DatasetStatus.Ready;
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
        }

        await _db.SaveChangesAsync(ct);
    }

    private static string ToPythonRequest(string operationsJson)
    {
        using var doc = JsonDocument.Parse(operationsJson);
        var root = doc.RootElement;
        if (root.ValueKind == JsonValueKind.Object && root.TryGetProperty("operations", out _))
            return operationsJson; // already in the ai-service format
        if (root.ValueKind != JsonValueKind.Array)
            throw new ArgumentException("Operations must be a JSON array.");

        static string? Str(JsonElement e, string name) =>
            e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;

        var ops = new List<object>();
        foreach (var op in root.EnumerateArray())
        {
            var type = (Str(op, "type") ?? Str(op, "operation") ?? "").Trim().ToLowerInvariant();
            var column = Str(op, "column");
            switch (type)
            {
                case "remove_duplicates":
                {
                    var subset = new List<string>();
                    if (op.TryGetProperty("subsetColumns", out var sc) && sc.ValueKind == JsonValueKind.Array)
                        foreach (var item in sc.EnumerateArray())
                            if (item.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(item.GetString()))
                                subset.Add(item.GetString()!);
                    ops.Add(new
                    {
                        operation = "remove_duplicates",
                        @params = new Dictionary<string, object?> { ["subset_columns"] = subset.Count > 0 ? subset : null }
                    });
                    break;
                }
                case "handle_missing_values":
                case "fill_missing":
                case "drop_missing":
                {
                    var strategy = (Str(op, "strategy") ?? (type == "drop_missing" ? "drop" : "")).Trim().ToLowerInvariant();
                    var mapped = strategy switch
                    {
                        "drop" => "drop",
                        "mean" or "fill_mean" => "fill_mean",
                        "median" or "fill_median" => "fill_median",
                        "mode" or "fill_mode" => "fill_mode",
                        "value" or "fill_value" => "fill_value",
                        _ => throw new ArgumentException($"Unsupported missing-value strategy '{strategy}'. Use drop, fill_mean, fill_median, fill_mode, or fill_value.")
                    };
                    var p = new Dictionary<string, object?> { ["strategy"] = mapped };
                    if (column is not null) p["columns"] = new[] { column };
                    if (mapped == "fill_value")
                    {
                        var val = Str(op, "value") ?? "";
                        p["value"] = val;
                    }
                    ops.Add(new { operation = "handle_missing_values", @params = p });
                    break;
                }
                case "normalize_whitespace":
                {
                    var p = new Dictionary<string, object?>();
                    if (column is not null) p["columns"] = new[] { column };
                    ops.Add(new { operation = "normalize_whitespace", @params = p });
                    break;
                }
                case "convert_types":
                {
                    var targetType = (Str(op, "targetType") ?? Str(op, "target_type") ?? "").Trim().ToLowerInvariant();
                    if (string.IsNullOrWhiteSpace(column) || string.IsNullOrWhiteSpace(targetType))
                        throw new ArgumentException("convert_types requires both 'column' and 'targetType'.");
                    ops.Add(new
                    {
                        operation = "convert_types",
                        @params = new Dictionary<string, object?> { ["column"] = column, ["target_type"] = targetType }
                    });
                    break;
                }
                default:
                    throw new ArgumentException($"Unsupported operation type '{type}'. Supported: remove_duplicates, handle_missing_values, normalize_whitespace, convert_types.");
            }
        }
        return JsonSerializer.Serialize(new { operations = ops });
    }

    private async Task<Dataset> GetOwnedDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct) =>
        await _db.Datasets.AsNoTracking().FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
        ?? throw new KeyNotFoundException("Dataset not found.");
}
