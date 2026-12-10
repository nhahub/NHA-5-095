using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;

namespace TheAnalyst.API.Services;

public sealed class ModelService : IModelService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly ILogger<ModelService> _log;

    public ModelService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, ILogger<ModelService> log)
    {
        _db = db;
        _ai = ai;
        _storage = storage;
        _log = log;
    }

    public async Task<(List<MlModel> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct)
    {
        var query = _db.MlModels.AsNoTracking().Where(m => m.OwnerId == ownerId);
        var total = await query.CountAsync(ct);
        var items = await query
            .OrderByDescending(m => m.CreatedAt)
            .Skip((page - 1) * pageSize)
            .Take(pageSize)
            .ToListAsync(ct);
        return (items, total);
    }

    public async Task<MlModel?> GetAsync(Guid ownerId, Guid modelId, CancellationToken ct) =>
        await _db.MlModels.AsNoTracking()
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct);

    public async Task<(byte[] Bytes, string ContentType, string FileName)> DownloadAsync(Guid ownerId, Guid modelId, CancellationToken ct)
    {
        var model = await _db.MlModels.AsNoTracking()
            .Include(m => m.Experiment)
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Model not found.");

        if (!model.IsSelected)
            throw new InvalidOperationException("Only the approved final selected model has an exported bundle.");

        var storageKey = model.ArtifactStorageKey ?? model.Experiment.ArtifactStorageKey;
        if (!string.IsNullOrWhiteSpace(storageKey) && await _storage.ExistsAsync(storageKey, ct))
        {
            await using var stream = await _storage.GetFileStreamAsync(storageKey, ct);
            using var ms = new MemoryStream();
            await stream.CopyToAsync(ms, ct);
            var safeFileName = S3FileStorageService.SanitizeFileName(Path.GetFileName(storageKey));
            if (string.IsNullOrWhiteSpace(safeFileName) || safeFileName == "file.bin")
                safeFileName = $"model-{model.Id:N}.zip";
            return (ms.ToArray(), _storage.GetContentType(safeFileName), safeFileName);
        }

        _log.LogDebug("Falling back to live AI service download for Model {ModelId}", modelId);
        return await _ai.DownloadAutoMlArtifactAsync(model.Experiment.ThreadId, "bundle", ct);
    }

    public async Task<object?> GetVersionsAsync(Guid ownerId, Guid modelId, CancellationToken ct)
    {
        var model = await _db.MlModels.AsNoTracking()
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Model not found.");

        if (string.IsNullOrWhiteSpace(model.VersionsJson))
            return new { models = Array.Empty<object>() };

        return JsonSerializer.Deserialize<JsonElement>(model.VersionsJson);
    }

    public async Task<string> PredictAsync(Guid ownerId, Guid modelId, string requestJson, CancellationToken ct)
    {
        var model = await _db.MlModels.AsNoTracking()
            .Include(m => m.Experiment)
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Model not found.");

        if (!model.IsSelected)
            throw new InvalidOperationException("Online predictions are only available for the exported selected model.");

        return await _ai.PredictAutoMlAsync(model.Experiment.ThreadId, requestJson, ct);
    }

    public async Task<string> ValidateAsync(Guid ownerId, Guid modelId, CancellationToken ct)
    {
        var model = await _db.MlModels.AsNoTracking()
            .Include(m => m.Experiment)
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Model not found.");

        if (!model.IsSelected)
            throw new InvalidOperationException("Artifact validation is only available for the exported selected model.");

        return await _ai.ValidateAutoMlArtifactAsync(model.Experiment.ThreadId, ct);
    }

    public async Task<(byte[] Bytes, string ContentType, string FileName)> DownloadReportPdfAsync(Guid ownerId, Guid modelId, CancellationToken ct)
    {
        var model = await _db.MlModels.AsNoTracking()
            .Include(m => m.Experiment)
            .FirstOrDefaultAsync(m => m.Id == modelId && m.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Model not found.");

        var storageKey = model.ReportPdfStorageKey ?? model.Experiment.ReportPdfStorageKey;
        if (!string.IsNullOrWhiteSpace(storageKey) && await _storage.ExistsAsync(storageKey, ct))
        {
            await using var stream = await _storage.GetFileStreamAsync(storageKey, ct);
            using var ms = new MemoryStream();
            await stream.CopyToAsync(ms, ct);
            return (ms.ToArray(), "application/pdf", $"{S3FileStorageService.SanitizeFileName(model.ModelName)}_report.pdf");
        }

        return await _ai.DownloadAutoMlArtifactAsync(model.Experiment.ThreadId, "report_pdf", ct);
    }
}
