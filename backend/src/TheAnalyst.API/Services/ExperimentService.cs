using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class ExperimentService : IExperimentService
{
    private readonly AppDbContext _db;
    private readonly IExperimentQueue _queue;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;

    public ExperimentService(AppDbContext db, IExperimentQueue queue, IAiServiceClient ai, IFileStorageService storage)
    {
        _db = db;
        _queue = queue;
        _ai = ai;
        _storage = storage;
    }

    public async Task<Experiment> CreateAndEnqueueAsync(Guid ownerId, Guid datasetId, string name, string objective, CancellationToken ct)
    {
        var dataset = await _db.Datasets.AsNoTracking()
            .FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        if (dataset.Status == DatasetStatus.Failed)
            throw new InvalidOperationException("Dataset failed profiling and cannot run AutoML experiments.");

        var id = Guid.NewGuid();
        var suffix = id.ToString("N")[..12];
        var experiment = new Experiment
        {
            Id = id,
            OwnerId = ownerId,
            DatasetId = datasetId,
            Name = name.Trim(),
            Objective = objective.Trim(),
            Status = ExperimentStatus.Pending,
            PendingKind = "Start",
            MaxRetries = 2,
            ThreadId = $"thr-{suffix}",
            PythonExperimentId = $"exp-{suffix}",
            StartedAt = DateTime.UtcNow
        };

        _db.Experiments.Add(experiment);
        await _db.SaveChangesAsync(ct);

        await _queue.EnqueueAsync(new ExperimentWorkItem(experiment.Id, ownerId, ExperimentWorkKind.Start), ct);
        return experiment;
    }

    public async Task<(List<Experiment> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct)
    {
        var query = _db.Experiments.AsNoTracking().Where(e => e.OwnerId == ownerId);
        var total = await query.CountAsync(ct);
        var items = await query
            .OrderByDescending(e => e.CreatedAt)
            .Skip((page - 1) * pageSize)
            .Take(pageSize)
            .ToListAsync(ct);
        return (items, total);
    }

    public async Task<Experiment?> GetAsync(Guid ownerId, Guid experimentId, CancellationToken ct) =>
        await _db.Experiments.AsNoTracking()
            .FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct);

    public async Task<Experiment> SubmitApprovalAsync(
        Guid ownerId, Guid experimentId, bool approved, string? correction, List<string>? answers, CancellationToken ct)
    {
        var exp = await _db.Experiments.FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Experiment not found.");

        if (exp.Status == ExperimentStatus.Cancelled)
            throw new InvalidOperationException("Cancelled experiments cannot be approved.");
        if (exp.Status == ExperimentStatus.Completed)
            throw new InvalidOperationException("Experiment is already completed.");

        object decision;
        if (answers is { Count: > 0 })
        {
            decision = answers;
        }
        else if (!approved && !string.IsNullOrWhiteSpace(correction))
        {
            decision = new { approved = false, correction = correction.Trim() };
        }
        else
        {
            decision = new { approved };
        }

        var decisionJson = JsonSerializer.Serialize(decision);
        exp.Status = ExperimentStatus.Planning;
        exp.PendingInterruptJson = null;
        exp.PendingKind = "Resume";
        exp.PendingDecisionJson = decisionJson;
        exp.PendingRetryFailed = false;
        exp.LeaseOwner = null;
        exp.LeaseExpiresAt = null;
        exp.RetryCount = 0;
        await _db.SaveChangesAsync(ct);

        await _queue.EnqueueAsync(
            new ExperimentWorkItem(exp.Id, ownerId, ExperimentWorkKind.Resume, decisionJson),
            ct);
        return exp;
    }

    public async Task<Experiment> EnqueueResumeAsync(Guid ownerId, Guid experimentId, object? decision, bool retryFailed, CancellationToken ct)
    {
        var exp = await _db.Experiments.FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Experiment not found.");

        if (exp.Status is ExperimentStatus.Cancelled or ExperimentStatus.Completed)
            throw new InvalidOperationException($"Experiment in state '{exp.Status}' cannot be resumed.");

        var decisionJson = decision is null ? null : JsonSerializer.Serialize(decision);
        exp.Status = ExperimentStatus.Executing;
        exp.ErrorMessage = null;
        exp.PendingKind = "Resume";
        exp.PendingDecisionJson = decisionJson;
        exp.PendingRetryFailed = retryFailed;
        exp.LeaseOwner = null;
        exp.LeaseExpiresAt = null;
        exp.RetryCount = 0;
        await _db.SaveChangesAsync(ct);

        await _queue.EnqueueAsync(new ExperimentWorkItem(exp.Id, ownerId, ExperimentWorkKind.Resume, decisionJson, retryFailed), ct);
        return exp;
    }

    public async Task<Experiment> CancelAsync(Guid ownerId, Guid experimentId, CancellationToken ct)
    {
        var exp = await _db.Experiments.FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Experiment not found.");

        if (exp.Status == ExperimentStatus.Completed)
            throw new InvalidOperationException("Completed experiments cannot be cancelled.");

        exp.Status = ExperimentStatus.Cancelled;
        exp.PendingKind = null;
        exp.LeaseOwner = null;
        exp.LeaseExpiresAt = null;
        exp.CanceledAt = DateTime.UtcNow;
        exp.CompletedAt = DateTime.UtcNow;
        await _db.SaveChangesAsync(ct);
        return exp;
    }

    public async Task<object?> GetLogsAsync(Guid ownerId, Guid experimentId, CancellationToken ct)
    {
        var exp = await _db.Experiments.AsNoTracking()
            .FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Experiment not found.");

        try
        {
            var liveJson = await _ai.GetAutoMlLogsAsync(exp.ThreadId, ct);
            return JsonSerializer.Deserialize<JsonElement>(liveJson);
        }
        catch
        {
            return string.IsNullOrWhiteSpace(exp.LogsJson)
                ? new { thread_id = exp.ThreadId, stage = exp.Status.ToString(), trace = Array.Empty<string>(), errors = Array.Empty<string>() }
                : JsonSerializer.Deserialize<JsonElement>(exp.LogsJson);
        }
    }

    public async Task<(byte[] Bytes, string ContentType, string FileName)> DownloadReportAsync(
        Guid ownerId, Guid experimentId, string artifactKind, CancellationToken ct)
    {
        var exp = await _db.Experiments.AsNoTracking()
            .FirstOrDefaultAsync(e => e.Id == experimentId && e.OwnerId == ownerId, ct)
            ?? throw new KeyNotFoundException("Experiment not found.");

        if (artifactKind == "report_pdf" && !string.IsNullOrWhiteSpace(exp.ReportPdfStorageKey) &&
            await _storage.ExistsAsync(exp.ReportPdfStorageKey, ct))
        {
            await using var stream = await _storage.GetFileStreamAsync(exp.ReportPdfStorageKey, ct);
            using var ms = new MemoryStream();
            await stream.CopyToAsync(ms, ct);
            return (ms.ToArray(), "application/pdf", $"{S3FileStorageService.SanitizeFileName(exp.Name)}_report.pdf");
        }

        return await _ai.DownloadAutoMlArtifactAsync(exp.ThreadId, artifactKind, ct);
    }
}
