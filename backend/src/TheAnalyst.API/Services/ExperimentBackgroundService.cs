using System.Text.Json;
using System.Threading.Channels;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Configuration;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public enum ExperimentWorkKind
{
    Start,
    Resume
}

public sealed record ExperimentWorkItem(
    Guid ExperimentId,
    Guid OwnerId,
    ExperimentWorkKind Kind,
    string? DecisionJson = null,
    bool RetryFailed = false
);

public interface IExperimentQueue
{
    ValueTask EnqueueAsync(ExperimentWorkItem item, CancellationToken ct = default);
}

public sealed class ExperimentBackgroundService : BackgroundService, IExperimentQueue
{
    private readonly Channel<ExperimentWorkItem> _channel = Channel.CreateUnbounded<ExperimentWorkItem>();
    private readonly IServiceScopeFactory _scopes;
    private readonly BackgroundJobsOptions _jobsOptions;
    private readonly StorageOptions _storageOptions;
    private readonly ILogger<ExperimentBackgroundService> _log;
    private readonly string _workerId = $"{Environment.MachineName}-{Guid.NewGuid().ToString("N")[..8]}";

    public ExperimentBackgroundService(
        IServiceScopeFactory scopes,
        IOptions<BackgroundJobsOptions> jobsOptions,
        IOptions<StorageOptions> storageOptions,
        ILogger<ExperimentBackgroundService> log)
    {
        _scopes = scopes;
        _jobsOptions = jobsOptions.Value;
        _storageOptions = storageOptions.Value;
        _log = log;
    }

    public ValueTask EnqueueAsync(ExperimentWorkItem item, CancellationToken ct = default) =>
        _channel.Writer.WriteAsync(item, ct);

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        if (!_jobsOptions.Enabled)
        {
            _log.LogInformation("Background job worker disabled via Jobs:Enabled=false.");
            return;
        }

        var pollDelay = TimeSpan.FromSeconds(Math.Clamp(_jobsOptions.PollIntervalSeconds, 1, 60));

        // On startup and periodically thereafter, poll PostgreSQL for pending or stale-lease work.
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                bool didWork;
                do
                {
                    didWork = await ClaimAndProcessNextAsync(stoppingToken);
                } while (didWork && !stoppingToken.IsCancellationRequested);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                _log.LogError(ex, "Unhandled error in PostgreSQL AutoML worker loop");
            }

            // Wait for either an immediate signal on the in-memory channel or the next poll interval.
            using var delayCts = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
            delayCts.CancelAfter(pollDelay);
            try
            {
                if (await _channel.Reader.WaitToReadAsync(delayCts.Token))
                {
                    while (_channel.Reader.TryRead(out _)) { }
                }
            }
            catch (OperationCanceledException) when (!stoppingToken.IsCancellationRequested)
            {
                // Poll timer elapsed — loop and query PostgreSQL.
            }
        }
    }

    internal async Task<bool> ClaimAndProcessNextAsync(CancellationToken ct)
    {
        using var scope = _scopes.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
        var ai = scope.ServiceProvider.GetRequiredService<IAiServiceClient>();
        var storage = scope.ServiceProvider.GetRequiredService<IFileStorageService>();

        var now = DateTime.UtcNow;
        var leaseDuration = TimeSpan.FromSeconds(Math.Clamp(_jobsOptions.LeaseSeconds, 30, 3600));

        var candidate = await db.Experiments
            .AsNoTracking()
            .Where(e =>
                e.PendingKind != null &&
                e.Status != ExperimentStatus.Cancelled &&
                e.Status != ExperimentStatus.Completed &&
                e.Status != ExperimentStatus.Failed &&
                (e.LeaseOwner == null || e.LeaseExpiresAt < now))
            .OrderBy(e => e.CreatedAt)
            .Select(e => new { e.Id })
            .FirstOrDefaultAsync(ct);

        if (candidate is null)
            return false;

        if (db.Database.IsRelational())
        {
            var claimed = await db.Experiments
                .Where(e =>
                    e.Id == candidate.Id &&
                    e.PendingKind != null &&
                    (e.LeaseOwner == null || e.LeaseExpiresAt < now))
                .ExecuteUpdateAsync(s => s
                    .SetProperty(e => e.LeaseOwner, _workerId)
                    .SetProperty(e => e.LeaseExpiresAt, now.Add(leaseDuration))
                    .SetProperty(e => e.HeartbeatAt, now), ct);

            if (claimed == 0)
                return false;
        }
        else
        {
            var tracked = await db.Experiments.FirstOrDefaultAsync(e => e.Id == candidate.Id, ct);
            if (tracked is null || (tracked.LeaseOwner != null && tracked.LeaseExpiresAt >= now))
                return false;
            tracked.LeaseOwner = _workerId;
            tracked.LeaseExpiresAt = now.Add(leaseDuration);
            tracked.HeartbeatAt = now;
            await db.SaveChangesAsync(ct);
        }

        var exp = await db.Experiments
            .IgnoreQueryFilters()
            .Include(e => e.Dataset)
            .FirstOrDefaultAsync(e => e.Id == candidate.Id, ct);

        if (exp is null || exp.Status == ExperimentStatus.Cancelled)
            return false;

        using var heartbeatCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var heartbeatTask = RunHeartbeatLoopAsync(exp.Id, leaseDuration, heartbeatCts.Token);

        try
        {
            await ExecuteClaimedExperimentAsync(db, ai, storage, exp, ct);
        }
        finally
        {
            heartbeatCts.Cancel();
            try { await heartbeatTask; } catch (OperationCanceledException) { }
        }

        return true;
    }

    private async Task RunHeartbeatLoopAsync(Guid experimentId, TimeSpan leaseDuration, CancellationToken ct)
    {
        var interval = TimeSpan.FromSeconds(Math.Clamp(_jobsOptions.HeartbeatSeconds, 5, 300));
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await Task.Delay(interval, ct);
                using var scope = _scopes.CreateScope();
                var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
                var now = DateTime.UtcNow;
                if (db.Database.IsRelational())
                {
                    await db.Experiments
                        .Where(e => e.Id == experimentId && e.LeaseOwner == _workerId)
                        .ExecuteUpdateAsync(s => s
                            .SetProperty(e => e.HeartbeatAt, now)
                            .SetProperty(e => e.LeaseExpiresAt, now.Add(leaseDuration)), ct);
                }
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch (Exception ex)
            {
                _log.LogWarning(ex, "Failed to extend lease heartbeat for Experiment {ExperimentId}", experimentId);
            }
        }
    }

    private async Task ExecuteClaimedExperimentAsync(
        AppDbContext db,
        IAiServiceClient ai,
        IFileStorageService storage,
        Experiment exp,
        CancellationToken ct)
    {
        var kind = string.Equals(exp.PendingKind, "Resume", StringComparison.OrdinalIgnoreCase)
            ? ExperimentWorkKind.Resume
            : ExperimentWorkKind.Start;

        try
        {
            string snapshotJson;
            if (kind == ExperimentWorkKind.Start)
            {
                if (exp.Dataset is null || exp.Dataset.IsDeleted)
                    throw new InvalidOperationException("Associated dataset was deleted before the experiment could start.");

                exp.Status = ExperimentStatus.Assessing;
                exp.StartedAt ??= DateTime.UtcNow;
                exp.ErrorMessage = null;
                await db.SaveChangesAsync(ct);

                await using var fileStream = await storage.GetFileStreamAsync(exp.Dataset.StorageKey, ct);
                snapshotJson = await ai.StartAutoMlAsync(
                    fileStream,
                    exp.Dataset.OriginalFileName,
                    exp.PythonExperimentId ?? $"exp_{exp.Id:N}"[..16],
                    exp.ThreadId,
                    exp.Objective,
                    ct);
            }
            else
            {
                exp.Status = ExperimentStatus.Executing;
                exp.ErrorMessage = null;
                await db.SaveChangesAsync(ct);

                var payload = exp.PendingDecisionJson is null
                    ? JsonSerializer.Serialize(new { do_retry = exp.PendingRetryFailed })
                    : JsonSerializer.Serialize(new
                    {
                        decision = JsonSerializer.Deserialize<JsonElement>(exp.PendingDecisionJson),
                        do_retry = exp.PendingRetryFailed
                    });
                snapshotJson = await ai.ResumeAutoMlAsync(exp.ThreadId, payload, ct);
            }

            // Refresh entity in case it was cancelled mid-run
            await db.Entry(exp).ReloadAsync(ct);
            if (exp.Status == ExperimentStatus.Cancelled)
                return;

            exp.PendingKind = null;
            exp.PendingDecisionJson = null;
            exp.PendingRetryFailed = false;
            exp.LeaseOwner = null;
            exp.LeaseExpiresAt = null;
            exp.RetryCount = 0;

            await ApplySnapshotAsync(db, exp, snapshotJson, ct);

            if (exp.Status == ExperimentStatus.Completed)
            {
                await PersistCompletedArtifactsToStorageAsync(db, ai, storage, exp, ct);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            _log.LogError(ex, "Experiment {ExperimentId} execution failed (attempt {RetryCount}/{MaxRetries})",
                exp.Id, exp.RetryCount + 1, exp.MaxRetries + 1);

            exp.RetryCount++;
            exp.LeaseOwner = null;
            exp.LeaseExpiresAt = null;

            var maxRetries = Math.Max(0, exp.MaxRetries);
            if (exp.RetryCount <= maxRetries)
            {
                // Leave PendingKind intact so it can be retried after transient failure recovery
                exp.ErrorMessage = $"Retry {exp.RetryCount}/{maxRetries} scheduled after error: " +
                    (ex.Message.Length > 3400 ? ex.Message[..3400] : ex.Message);
            }
            else
            {
                exp.PendingKind = null;
                exp.Status = ExperimentStatus.Failed;
                exp.ErrorMessage = ex.Message.Length > 3500 ? ex.Message[..3500] : ex.Message;
                exp.CompletedAt = DateTime.UtcNow;
            }
            await db.SaveChangesAsync(ct);
        }
    }

    private async Task PersistCompletedArtifactsToStorageAsync(
        AppDbContext db,
        IAiServiceClient ai,
        IFileStorageService storage,
        Experiment exp,
        CancellationToken ct)
    {
        try
        {
            var (bundleBytes, _, bundleName) = await ai.DownloadAutoMlArtifactAsync(exp.ThreadId, "bundle", ct);
            await using var bundleMs = new MemoryStream(bundleBytes);
            var artifactKey = await storage.SaveObjectAsync(
                _storageOptions.ArtifactsPrefix, exp.OwnerId, exp.Id, bundleName, bundleMs, ct);
            exp.ArtifactStorageKey = artifactKey;

            foreach (var model in await db.MlModels.Where(m => m.ExperimentId == exp.Id && m.IsSelected).ToListAsync(ct))
            {
                model.ArtifactStorageKey = artifactKey;
            }
        }
        catch (Exception ex)
        {
            _log.LogWarning(ex, "Could not persist AutoML bundle to object storage for Experiment {ExperimentId}", exp.Id);
        }

        try
        {
            var (pdfBytes, _, pdfName) = await ai.DownloadAutoMlArtifactAsync(exp.ThreadId, "report_pdf", ct);
            await using var pdfMs = new MemoryStream(pdfBytes);
            var reportKey = await storage.SaveObjectAsync(
                _storageOptions.ReportsPrefix, exp.OwnerId, exp.Id, pdfName, pdfMs, ct);
            exp.ReportPdfStorageKey = reportKey;

            foreach (var model in await db.MlModels.Where(m => m.ExperimentId == exp.Id && m.IsSelected).ToListAsync(ct))
            {
                model.ReportPdfStorageKey = reportKey;
            }
        }
        catch (Exception ex)
        {
            _log.LogDebug(ex, "Optional PDF report not persisted to object storage for Experiment {ExperimentId}", exp.Id);
        }

        await db.SaveChangesAsync(ct);
    }

    internal static async Task ApplySnapshotAsync(AppDbContext db, Experiment exp, string snapshotJson, CancellationToken ct)
    {
        using var doc = JsonDocument.Parse(snapshotJson);
        var root = doc.RootElement;

        if (root.TryGetProperty("experiment_id", out var eid) && eid.ValueKind == JsonValueKind.String)
            exp.PythonExperimentId = eid.GetString();
        if (root.TryGetProperty("run_id", out var rid) && rid.ValueKind == JsonValueKind.String)
            exp.PythonRunId = rid.GetString();
        if (root.TryGetProperty("current_node", out var cn) && cn.ValueKind == JsonValueKind.String)
            exp.CurrentNode = cn.GetString();
        if (root.TryGetProperty("task_type", out var tt) && tt.ValueKind == JsonValueKind.String)
            exp.TaskType = tt.GetString();
        if (root.TryGetProperty("target_column", out var tc) && tc.ValueKind == JsonValueKind.String)
            exp.TargetColumn = tc.GetString();

        var stage = root.TryGetProperty("stage", out var st) && st.ValueKind == JsonValueKind.String
            ? st.GetString()
            : "Pending";
        exp.Status = Enum.TryParse<ExperimentStatus>(stage, true, out var parsed)
            ? parsed
            : ExperimentStatus.Pending;

        exp.PendingInterruptJson = root.TryGetProperty("pending_interrupt", out var pi) && pi.ValueKind != JsonValueKind.Null
            ? pi.GetRawText()
            : null;

        if (root.TryGetProperty("final_result", out var fr) && fr.ValueKind == JsonValueKind.Object)
        {
            exp.ResultsJson = fr.GetRawText();
            if (fr.TryGetProperty("primary_metric", out var pm) && pm.ValueKind == JsonValueKind.String)
                exp.PrimaryMetric = pm.GetString();
        }

        if (root.TryGetProperty("report", out var rep) && rep.ValueKind == JsonValueKind.Object)
            exp.ReportJson = rep.GetRawText();

        if (root.TryGetProperty("trace", out var tr) && tr.ValueKind == JsonValueKind.Array)
            exp.LogsJson = JsonSerializer.Serialize(new
            {
                trace = tr,
                errors = root.TryGetProperty("errors", out var errs) ? errs : (JsonElement?)null,
                workflow_error = root.TryGetProperty("workflow_error", out var werr) ? werr : (JsonElement?)null
            });

        if (exp.Status is ExperimentStatus.Completed or ExperimentStatus.Failed or ExperimentStatus.Cancelled)
        {
            exp.CompletedAt ??= DateTime.UtcNow;
            if (exp.Status == ExperimentStatus.Failed && root.TryGetProperty("workflow_error", out var we) && we.ValueKind == JsonValueKind.Object)
            {
                exp.ErrorMessage = we.TryGetProperty("message", out var msg) ? msg.GetString() : "Experiment failed.";
            }
        }

        await UpsertModelsAsync(db, exp, root, ct);
        await db.SaveChangesAsync(ct);
    }

    private static async Task UpsertModelsAsync(AppDbContext db, Experiment exp, JsonElement root, CancellationToken ct)
    {
        if (!root.TryGetProperty("final_result", out var fr) || fr.ValueKind != JsonValueKind.Object)
            return;
        if (!fr.TryGetProperty("models", out var models) || models.ValueKind != JsonValueKind.Array)
            return;

        var bestId = fr.TryGetProperty("best_model_id", out var bmi) ? bmi.GetString() : null;
        var primaryMetric = fr.TryGetProperty("primary_metric", out var pm) ? pm.GetString() : null;
        var criticVerdict = fr.TryGetProperty("critic_verdict", out var cv) ? cv.GetString() : null;
        var criticWarning = fr.TryGetProperty("critic_warning", out var cw) ? cw.GetString() : null;
        double? bestValScore = fr.TryGetProperty("best_metric_value", out var bmv) && bmv.ValueKind == JsonValueKind.Number
            ? bmv.GetDouble() : null;
        double? bestTestScore = fr.TryGetProperty("best_test_metric_value", out var btv) && btv.ValueKind == JsonValueKind.Number
            ? btv.GetDouble() : null;

        var manifestRaw = root.TryGetProperty("manifest", out var man) && man.ValueKind == JsonValueKind.Object
            ? man.GetRawText() : null;

        var versionsRaw = fr.GetRawText();

        foreach (var item in models.EnumerateArray())
        {
            var modelId = item.TryGetProperty("model_id", out var mid) ? mid.GetString() ?? Guid.NewGuid().ToString("N")[..8] : Guid.NewGuid().ToString("N")[..8];
            var modelName = item.TryGetProperty("model_name", out var mn) ? mn.GetString() ?? modelId : modelId;
            var algorithm = item.TryGetProperty("algorithm", out var alg) ? alg.GetString() ?? modelName : modelName;
            var isSelected = bestId is not null && string.Equals(modelId, bestId, StringComparison.OrdinalIgnoreCase);

            var metricsRaw = item.TryGetProperty("metrics", out var met) ? met.GetRawText() : "{}";
            double? valScore = isSelected ? bestValScore : null;
            if (valScore is null && primaryMetric is not null && met.ValueKind == JsonValueKind.Object &&
                met.TryGetProperty(primaryMetric, out var mv) && mv.ValueKind == JsonValueKind.Number)
            {
                valScore = mv.GetDouble();
            }

            var existing = await db.MlModels.FirstOrDefaultAsync(m => m.ExperimentId == exp.Id && m.ModelId == modelId, ct);
            if (existing is null)
            {
                existing = new MlModel
                {
                    ExperimentId = exp.Id,
                    OwnerId = exp.OwnerId,
                    ModelId = modelId
                };
                db.MlModels.Add(existing);
            }

            existing.ModelName = modelName;
            existing.Algorithm = algorithm;
            existing.TaskType = exp.TaskType;
            existing.TargetColumn = exp.TargetColumn;
            existing.PrimaryMetric = primaryMetric;
            existing.ValidationScore = valScore;
            existing.TestScore = isSelected ? bestTestScore : null;
            existing.MetricsJson = metricsRaw;
            existing.ManifestJson = isSelected ? manifestRaw : null;
            existing.VersionsJson = versionsRaw;
            existing.CriticVerdict = criticVerdict;
            existing.CriticWarning = criticWarning;
            existing.IsSelected = isSelected;
        }
    }
}
