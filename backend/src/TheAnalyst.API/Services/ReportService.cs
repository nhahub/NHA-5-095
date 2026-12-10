using System.Text;
using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class ReportService : IReportService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly IFileStorageService _storage;
    private readonly ILogger<ReportService> _log;
    private readonly string _legacyReportsRoot;

    public ReportService(AppDbContext db, IAiServiceClient ai, IFileStorageService storage, ILogger<ReportService> log, IConfiguration config)
    {
        _db = db; _ai = ai; _storage = storage; _log = log;
        _legacyReportsRoot = config["Storage:RootPath"] ?? "uploads";
    }

    public async Task<AnalystReport> CreateReportAsync(Guid userId, Guid datasetId, string title, string? description,
        string format, string? metricsFilter, bool includeAnomalies, bool includeAiInsights, CancellationToken ct)
    {
        var dataset = await _db.Datasets.AsNoTracking()
            .FirstOrDefaultAsync(d => d.Id == datasetId && d.OwnerId == userId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        if (!Enum.TryParse<ReportFormat>(format, true, out var reportFormat))
            reportFormat = ReportFormat.Html;

        var latestVersion = await _db.DatasetVersions.AsNoTracking()
            .Where(v => v.DatasetId == datasetId && v.StoragePath == dataset.StorageKey)
            .OrderByDescending(v => v.VersionNumber)
            .FirstOrDefaultAsync(ct);

        var report = new AnalystReport
        {
            Title = title,
            Description = description,
            DatasetId = datasetId,
            DatasetVersionId = latestVersion?.Id,
            UserId = userId,
            Format = reportFormat,
            Status = ReportStatus.Generating,
            Metrics = FilterMetrics(dataset.MetricsJson, metricsFilter),
            Findings = dataset.ProfileJson,
            AnomalySummary = includeAnomalies ? dataset.AnomaliesJson : null
        };

        var job = new ProcessingJob
        {
            DatasetId = datasetId,
            JobType = ProcessingJobType.ReportGeneration,
            Status = ProcessingJobStatus.Running,
            StartedAt = DateTime.UtcNow
        };

        _db.AnalystReports.Add(report);
        _db.ProcessingJobs.Add(job);
        await _db.SaveChangesAsync(ct);

        try
        {
            if (report.Metrics is null && dataset.ProfileJson is not null)
            {
                using var profile = JsonDocument.Parse(dataset.ProfileJson);
                if (profile.RootElement.TryGetProperty("columns", out var columns) &&
                    columns.ValueKind == JsonValueKind.Object)
                {
                    var numeric = columns.EnumerateObject()
                        .Where(column => column.Value.TryGetProperty("type", out var type) &&
                            type.ValueKind == JsonValueKind.String && type.GetString() == "numeric")
                        .Select(column => column.Name)
                        .ToArray();
                    if (numeric.Length > 0)
                    {
                        await using var file = await _storage.GetFileStreamAsync(dataset.StorageKey, ct);
                        var metrics = await _ai.MetricsAsync(file, dataset.OriginalFileName, JsonSerializer.Serialize(new
                        {
                            metric_types = new[] { "numeric_summary" },
                            value_columns = numeric
                        }), ct);
                        report.Metrics = FilterMetrics(metrics, metricsFilter);
                    }
                }
            }

            // Generate AI insights if requested and available
            string? aiInsights = null;
            if (includeAiInsights && dataset.ProfileJson is not null)
            {
                try
                {
                    var context = new
                    {
                        question = "Generate a comprehensive analytical report covering: executive summary, key findings, data quality issues, notable patterns, anomalies, and actionable recommendations.",
                        profile_data = dataset.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson) : (JsonElement?)null,
                        metrics_results = report.Metrics is not null ? JsonSerializer.Deserialize<JsonElement>(report.Metrics) : (JsonElement?)null,
                        quality_data = dataset.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson) : (JsonElement?)null,
                        anomalies = includeAnomalies && dataset.AnomaliesJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson) : (JsonElement?)null,
                        dataset_name = dataset.Name,
                        row_count = dataset.RowCount,
                        column_count = dataset.ColumnCount
                    };
                    var response = await _ai.AnalyzeAsync(JsonSerializer.Serialize(context), ct);
                    using var result = JsonDocument.Parse(response);
                    if (result.RootElement.TryGetProperty("answer", out var ans) && ans.ValueKind == JsonValueKind.String)
                        aiInsights = ans.GetString();
                    else if (result.RootElement.TryGetProperty("response", out var resp) && resp.ValueKind == JsonValueKind.String)
                        aiInsights = resp.GetString();
                }
                catch (Exception ex)
                {
                    _log.LogWarning(ex, "AI insights generation failed for report {ReportId}", report.Id);
                    aiInsights = "AI insights were unavailable during report generation.";
                }
            }

            report.Recommendations = aiInsights;
            report.GeneratedAt = DateTime.UtcNow;

            string contentToStore;
            string ext;
            if (reportFormat == ReportFormat.Json)
            {
                ext = "json";
                contentToStore = JsonSerializer.Serialize(new
                {
                    id = report.Id,
                    title = report.Title,
                    description = report.Description,
                    generatedAt = report.GeneratedAt,
                    dataset = new
                    {
                        dataset.Id,
                        dataset.Name,
                        dataset.OriginalFileName,
                        dataset.FileFormat,
                        dataset.FileSizeBytes,
                        dataset.RowCount,
                        dataset.ColumnCount
                    },
                    metrics = report.Metrics is not null ? JsonSerializer.Deserialize<JsonElement>(report.Metrics) : (JsonElement?)null,
                    anomalies = report.AnomalySummary is not null ? JsonSerializer.Deserialize<JsonElement>(report.AnomalySummary) : (JsonElement?)null,
                    aiInsights
                }, new JsonSerializerOptions { WriteIndented = true });
            }
            else
            {
                ext = "html";
                contentToStore = BuildHtmlReport(report, dataset, aiInsights);
            }

            report.Content = contentToStore;
            await using var reportStream = new MemoryStream(Encoding.UTF8.GetBytes(contentToStore));
            report.StoragePath = await _storage.SaveObjectAsync("reports/", userId, report.Id, $"{report.Id:N}.{ext}", reportStream, ct);

            report.Status = ReportStatus.Completed;
            job.Status = ProcessingJobStatus.Completed;
            job.CompletedAt = DateTime.UtcNow;
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogError(ex, "Report generation failed for {ReportId}", report.Id);
            report.Status = ReportStatus.Failed;
            report.ErrorMessage = "Report generation failed.";
            job.Status = ProcessingJobStatus.Failed;
            job.CompletedAt = DateTime.UtcNow;
            job.ErrorMessage = ex.Message;
        }

        await _db.SaveChangesAsync(ct);
        return report;
    }

    public async Task<List<AnalystReport>> ListAllReportsAsync(Guid userId, CancellationToken ct) =>
        await _db.AnalystReports.AsNoTracking()
            .Where(r => r.UserId == userId)
            .OrderByDescending(r => r.CreatedAt)
            .ToListAsync(ct);

    public async Task<List<AnalystReport>> ListReportsAsync(Guid userId, Guid datasetId, CancellationToken ct) =>
        await _db.AnalystReports.AsNoTracking()
            .Where(r => r.UserId == userId && r.DatasetId == datasetId)
            .OrderByDescending(r => r.CreatedAt)
            .ToListAsync(ct);

    public async Task<AnalystReport?> GetReportAsync(Guid userId, Guid reportId, CancellationToken ct) =>
        await _db.AnalystReports.AsNoTracking()
            .FirstOrDefaultAsync(r => r.Id == reportId && r.UserId == userId, ct);

    public async Task<(Stream Content, string ContentType, string FileName)> DownloadReportAsync(Guid userId, Guid reportId, CancellationToken ct)
    {
        var report = await _db.AnalystReports.AsNoTracking()
            .FirstOrDefaultAsync(r => r.Id == reportId && r.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Report not found.");

        if (report.Status != ReportStatus.Completed)
            throw new InvalidOperationException("Report is not ready for download.");

        var isJson = report.Format == ReportFormat.Json;
        var contentType = isJson ? "application/json" : "text/html";
        var ext = isJson ? "json" : "html";
        var fileName = $"{S3FileStorageService.SanitizeFileName(report.Title)}.{ext}";

        if (!string.IsNullOrWhiteSpace(report.StoragePath))
        {
            if (await _storage.ExistsAsync(report.StoragePath, ct))
            {
                var stream = await _storage.GetFileStreamAsync(report.StoragePath, ct);
                return (stream, contentType, fileName);
            }
            if (File.Exists(report.StoragePath))
            {
                return (File.OpenRead(report.StoragePath), contentType, fileName);
            }
        }

        // Fallback: return content directly
        if (report.Content is not null)
        {
            var stream = new MemoryStream(Encoding.UTF8.GetBytes(report.Content));
            return (stream, contentType, fileName);
        }

        throw new InvalidOperationException("Report content not available.");
    }

    public async Task DeleteReportAsync(Guid userId, Guid reportId, CancellationToken ct)
    {
        var report = await _db.AnalystReports.FirstOrDefaultAsync(r => r.Id == reportId && r.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Report not found.");

        if (!string.IsNullOrWhiteSpace(report.StoragePath))
        {
            if (await _storage.ExistsAsync(report.StoragePath, ct))
                await _storage.DeleteFileAsync(report.StoragePath, ct);
            else if (File.Exists(report.StoragePath))
                File.Delete(report.StoragePath);
        }

        _db.AnalystReports.Remove(report);
        await _db.SaveChangesAsync(ct);
    }

    private static string? FilterMetrics(string? metrics, string? filter)
    {
        if (metrics is null || string.IsNullOrWhiteSpace(filter)) return metrics;
        var selected = filter.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
        using var document = JsonDocument.Parse(metrics);
        return JsonSerializer.Serialize(document.RootElement.EnumerateObject()
            .Where(property => selected.Contains(property.Name))
            .ToDictionary(property => property.Name, property => property.Value));
    }

    internal static string BuildHtmlReport(AnalystReport report, Dataset dataset, string? aiInsights)
    {
        var sb = new StringBuilder();
        sb.AppendLine("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"UTF-8\">");
        sb.AppendLine($"<title>{System.Net.WebUtility.HtmlEncode(report.Title)}</title>");
        sb.AppendLine("<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:40px auto;padding:0 20px;color:#333}");
        sb.AppendLine("h1{color:#1a1a2e}h2{color:#16213e;border-bottom:2px solid #e2e8f0;padding-bottom:8px}");
        sb.AppendLine("table{width:100%;border-collapse:collapse;margin:16px 0}th,td{border:1px solid #e2e8f0;padding:8px 12px;text-align:left}");
        sb.AppendLine("th{background:#f8fafc}.meta{color:#64748b;font-size:0.9em}.section{margin:24px 0}");
        sb.AppendLine(".badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:0.85em;background:#e0f2fe;color:#0369a1}</style></head><body>");
        sb.AppendLine($"<h1>{System.Net.WebUtility.HtmlEncode(report.Title)}</h1>");
        sb.AppendLine($"<p class=\"meta\">Generated: {report.GeneratedAt:yyyy-MM-dd HH:mm:ss} UTC | Dataset: {System.Net.WebUtility.HtmlEncode(dataset.Name)} | Rows: {dataset.RowCount} | Columns: {dataset.ColumnCount}</p>");

        if (report.Description is not null)
            sb.AppendLine($"<p>{System.Net.WebUtility.HtmlEncode(report.Description)}</p>");

        sb.AppendLine("<div class=\"section\"><h2>Dataset Overview</h2>");
        sb.AppendLine($"<table><tr><th>Property</th><th>Value</th></tr>");
        sb.AppendLine($"<tr><td>File</td><td>{System.Net.WebUtility.HtmlEncode(dataset.OriginalFileName)}</td></tr>");
        sb.AppendLine($"<tr><td>Format</td><td>{dataset.FileFormat.ToUpperInvariant()}</td></tr>");
        sb.AppendLine($"<tr><td>Size</td><td>{dataset.FileSizeBytes / 1024.0:F1} KB</td></tr>");
        sb.AppendLine($"<tr><td>Rows</td><td>{dataset.RowCount}</td></tr>");
        sb.AppendLine($"<tr><td>Columns</td><td>{dataset.ColumnCount}</td></tr></table></div>");

        AppendJsonSection(sb, "Metrics", report.Metrics);
        AppendJsonSection(sb, "Anomaly summary", report.AnomalySummary);

        if (aiInsights is not null)
        {
            sb.AppendLine("<div class=\"section\"><h2>AI Analysis</h2>");
            sb.AppendLine($"<div>{RenderMarkdownToSafeHtml(aiInsights)}</div></div>");
        }

        sb.AppendLine("<hr><p class=\"meta\">Report generated by PipeMind</p></body></html>");
        return sb.ToString();
    }

    internal static string RenderMarkdownToSafeHtml(string markdown)
    {
        var lines = markdown.Replace("\r\n", "\n").Split('\n');
        var sb = new StringBuilder();
        var inList = false;
        var inCode = false;
        foreach (var raw in lines)
        {
            var line = raw.TrimEnd();
            if (line.TrimStart().StartsWith("```", StringComparison.Ordinal))
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                if (!inCode) { sb.Append("<pre><code>"); inCode = true; }
                else { sb.AppendLine("</code></pre>"); inCode = false; }
                continue;
            }
            if (inCode)
            {
                sb.AppendLine(System.Net.WebUtility.HtmlEncode(raw));
                continue;
            }
            if (string.IsNullOrWhiteSpace(line))
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                continue;
            }
            if (line.StartsWith("### ", StringComparison.Ordinal))
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                sb.AppendLine($"<h4>{FormatInlineMarkdown(line[4..])}</h4>");
            }
            else if (line.StartsWith("## ", StringComparison.Ordinal))
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                sb.AppendLine($"<h3>{FormatInlineMarkdown(line[3..])}</h3>");
            }
            else if (line.StartsWith("# ", StringComparison.Ordinal))
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                sb.AppendLine($"<h3>{FormatInlineMarkdown(line[2..])}</h3>");
            }
            else if (line.TrimStart().StartsWith("- ", StringComparison.Ordinal) || line.TrimStart().StartsWith("* ", StringComparison.Ordinal))
            {
                if (!inList) { sb.AppendLine("<ul>"); inList = true; }
                var item = line.TrimStart()[2..];
                sb.AppendLine($"<li>{FormatInlineMarkdown(item)}</li>");
            }
            else
            {
                if (inList) { sb.AppendLine("</ul>"); inList = false; }
                sb.AppendLine($"<p>{FormatInlineMarkdown(line)}</p>");
            }
        }
        if (inList) sb.AppendLine("</ul>");
        if (inCode) sb.AppendLine("</code></pre>");
        return sb.ToString();
    }

    private static string FormatInlineMarkdown(string text)
    {
        var encoded = System.Net.WebUtility.HtmlEncode(text);
        encoded = System.Text.RegularExpressions.Regex.Replace(encoded, @"\*\*(.+?)\*\*", "<strong>$1</strong>");
        encoded = System.Text.RegularExpressions.Regex.Replace(encoded, @"`([^`]+)`", "<code>$1</code>");
        encoded = System.Text.RegularExpressions.Regex.Replace(encoded, @"\*(.+?)\*", "<em>$1</em>");
        return encoded;
    }

    private static void AppendJsonSection(StringBuilder sb, string title, string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return;
        using var document = JsonDocument.Parse(json);
        var formatted = JsonSerializer.Serialize(document.RootElement, new JsonSerializerOptions { WriteIndented = true });
        sb.AppendLine($"<div class=\"section\"><h2>{title}</h2><pre>{System.Net.WebUtility.HtmlEncode(formatted)}</pre></div>");
    }
}
