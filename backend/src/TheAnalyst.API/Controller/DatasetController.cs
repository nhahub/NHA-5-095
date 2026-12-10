using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Common;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/datasets")]
[Authorize]
public class DatasetController : ControllerBase
{
    private static readonly JsonSerializerOptions AiJsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull
    };

    private readonly IDatasetService _datasets;

    public DatasetController(IDatasetService datasets) => _datasets = datasets;

    /// <summary>Upload a CSV or Excel dataset.</summary>
    [HttpPost]
    [ProducesResponseType(typeof(DatasetDetailResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> Upload(
        [FromForm] DatasetUploadRequest request,
        IFormFile file,
        CancellationToken ct)
    {
        var dataset = await _datasets.UploadAsync(GetUserId(), file, request.Name, request.Description, ct);
        return Created($"/api/v1/datasets/{dataset.Id}", MapDetail(dataset));
    }

    /// <summary>List paginated datasets for the current user.</summary>
    [HttpGet]
    [ProducesResponseType(typeof(PagedResponse<DatasetResponse>), StatusCodes.Status200OK)]
    public async Task<IActionResult> List([FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var (items, total) = await _datasets.ListAsync(GetUserId(), paging.Page, paging.PageSize, ct);
        return Ok(new PagedResponse<DatasetResponse>
        {
            Items = items.Select(MapResponse).ToList(),
            Page = paging.Page,
            PageSize = paging.PageSize,
            TotalCount = total
        });
    }

    /// <summary>Get dataset details.</summary>
    [HttpGet("{datasetId:guid}")]
    [ProducesResponseType(typeof(DatasetDetailResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> Get(Guid datasetId, CancellationToken ct)
    {
        var dataset = await _datasets.GetAsync(GetUserId(), datasetId, ct);
        if (dataset is null) return NotFound();
        return Ok(MapDetail(dataset));
    }

    /// <summary>Get dataset preview.</summary>
    [HttpGet("{datasetId:guid}/preview")]
    public async Task<IActionResult> Preview(Guid datasetId, [FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var preview = await _datasets.GetPreviewAsync(GetUserId(), datasetId, paging.Page, paging.PageSize, ct);
        if (preview is null) return NotFound(new { message = "Profile data not available yet." });
        return Ok(preview);
    }

    /// <summary>Get inferred schema.</summary>
    [HttpGet("{datasetId:guid}/schema")]
    public async Task<IActionResult> Schema(Guid datasetId, CancellationToken ct)
    {
        var schema = await _datasets.GetSchemaAsync(GetUserId(), datasetId, ct);
        if (schema is null) return NotFound(new { message = "Schema not available yet." });
        return Ok(schema);
    }

    /// <summary>Get version history.</summary>
    [HttpGet("{datasetId:guid}/versions")]
    [ProducesResponseType(typeof(List<DatasetVersionResponse>), StatusCodes.Status200OK)]
    public async Task<IActionResult> Versions(Guid datasetId, CancellationToken ct)
    {
        var versions = await _datasets.GetVersionsAsync(GetUserId(), datasetId, ct);
        return Ok(versions.Select(v => new DatasetVersionResponse(
            v.Id, v.VersionNumber, v.ChangeDescription, v.FileSizeBytes, v.RowCount, v.ColumnCount, v.CreatedAt)));
    }

    /// <summary>Get version metadata.</summary>
    [HttpGet("{datasetId:guid}/versions/{versionId:guid}")]
    public async Task<IActionResult> GetVersion(Guid datasetId, Guid versionId, CancellationToken ct)
    {
        var version = await _datasets.GetVersionAsync(GetUserId(), datasetId, versionId, ct);
        if (version is null) return NotFound();
        return Ok(new DatasetVersionResponse(
            version.Id, version.VersionNumber, version.ChangeDescription, version.FileSizeBytes, version.RowCount, version.ColumnCount, version.CreatedAt));
    }

    /// <summary>Get processing jobs history for a dataset.</summary>
    [HttpGet("{datasetId:guid}/jobs")]
    [ProducesResponseType(typeof(List<ProcessingJobResponse>), StatusCodes.Status200OK)]
    public async Task<IActionResult> Jobs(Guid datasetId, CancellationToken ct)
    {
        var jobs = await _datasets.GetJobsAsync(GetUserId(), datasetId, ct);
        return Ok(jobs.Select(j => new ProcessingJobResponse(
            j.Id, j.JobType.ToString(), j.Status.ToString(), j.ErrorMessage,
            j.StartedAt, j.CompletedAt, j.RetryCount, j.CreatedAt)));
    }

    /// <summary>Download dataset file.</summary>
    [HttpGet("{datasetId:guid}/download")]
    public async Task<IActionResult> Download(Guid datasetId, CancellationToken ct)
    {
        var dataset = await _datasets.GetAsync(GetUserId(), datasetId, ct);
        if (dataset is null) return NotFound();
        var stream = await _datasets.DownloadAsync(GetUserId(), datasetId, ct);
        return File(stream, dataset.ContentType ?? "application/octet-stream", dataset.OriginalFileName);
    }

    /// <summary>Soft delete a dataset.</summary>
    [HttpDelete("{datasetId:guid}")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Delete(Guid datasetId, CancellationToken ct)
    {
        await _datasets.SoftDeleteAsync(GetUserId(), datasetId, ct);
        return NoContent();
    }

    /// <summary>Request reprocessing.</summary>
    [HttpPost("{datasetId:guid}/reprocess")]
    [ProducesResponseType(StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Reprocess(Guid datasetId, CancellationToken ct)
    {
        await _datasets.ReprocessAsync(GetUserId(), datasetId, ct);
        return Accepted();
    }

    // ── Profiling & Quality ──

    [HttpPost("{datasetId:guid}/profile")]
    [ProducesResponseType(StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Profile(Guid datasetId, [FromServices] IProfilingService profiling, CancellationToken ct)
    {
        await profiling.ProfileDatasetAsync(GetUserId(), datasetId, ct);
        return Accepted();
    }

    [HttpGet("{datasetId:guid}/profile")]
    public async Task<IActionResult> GetProfile(Guid datasetId, [FromServices] IProfilingService profiling, CancellationToken ct)
    {
        var profile = await profiling.GetProfileAsync(GetUserId(), datasetId, ct);
        if (profile is null) return NotFound(new { message = "Profile not available." });
        return Ok(profile);
    }

    [HttpGet("{datasetId:guid}/quality")]
    public async Task<IActionResult> GetQuality(Guid datasetId, [FromServices] IProfilingService profiling, CancellationToken ct)
    {
        var quality = await profiling.GetQualityAsync(GetUserId(), datasetId, ct);
        if (quality is null) return NotFound(new { message = "Quality report not available." });
        return Ok(quality);
    }

    // ── Metrics & Analytics ──

    [HttpPost("{datasetId:guid}/metrics")]
    public async Task<IActionResult> CalculateMetrics(Guid datasetId, [FromBody] MetricsRequest request, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.CalculateMetricsAsync(GetUserId(), datasetId, JsonSerializer.Serialize(request, AiJsonOptions), ct, request.Persist);
        return Ok(JsonSerializer.Deserialize<JsonElement>(result));
    }

    [HttpGet("{datasetId:guid}/metrics")]
    public async Task<IActionResult> GetMetrics(Guid datasetId, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.GetMetricsAsync(GetUserId(), datasetId, ct);
        if (result is null) return NotFound(new { message = "No metrics calculated yet." });
        return Ok(result);
    }

    [HttpPost("{datasetId:guid}/anomalies")]
    public async Task<IActionResult> DetectAnomalies(Guid datasetId, [FromBody] AnomalyRequest request, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.DetectAnomaliesAsync(GetUserId(), datasetId, JsonSerializer.Serialize(request, AiJsonOptions), ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(result));
    }

    [HttpGet("{datasetId:guid}/anomalies")]
    public async Task<IActionResult> GetAnomalies(Guid datasetId, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.GetAnomaliesAsync(GetUserId(), datasetId, ct);
        if (result is null) return NotFound(new { message = "No anomaly analysis yet." });
        return Ok(result);
    }

    [HttpPost("{datasetId:guid}/analyze")]
    public async Task<IActionResult> Analyze(Guid datasetId, [FromBody] AnalyzeRequest request, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.AnalyzeAsync(GetUserId(), datasetId, request.Question, ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(result));
    }

    [HttpGet("{datasetId:guid}/insights")]
    public async Task<IActionResult> GetInsights(Guid datasetId, [FromServices] IMetricsService metrics, CancellationToken ct)
    {
        var result = await metrics.GetInsightsAsync(GetUserId(), datasetId, ct);
        return Ok(result);
    }

    public sealed record DistributionsRequest(List<string>? Columns = null, int Bins = 10);

    [HttpPost("{datasetId:guid}/distributions")]
    public async Task<IActionResult> Distributions(Guid datasetId, [FromBody] DistributionsRequest? request, CancellationToken ct)
    {
        var json = await _datasets.GetDistributionsAsync(GetUserId(), datasetId, JsonSerializer.Serialize(request ?? new DistributionsRequest(), AiJsonOptions), ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(json));
    }

    [HttpGet("{datasetId:guid}/recommendations")]
    public async Task<IActionResult> Recommendations(Guid datasetId, CancellationToken ct)
    {
        var json = await _datasets.GetRecommendationsAsync(GetUserId(), datasetId, ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(json));
    }

    public sealed record MonthlyForecastRequest(string DateColumn, string TargetColumn, int HorizonMonths, string Aggregation = "sum");

    [HttpPost("{datasetId:guid}/forecast")]
    public async Task<IActionResult> Forecast(
        Guid datasetId, [FromBody] MonthlyForecastRequest request,
        [FromServices] IAiServiceClient ai, [FromServices] IFileStorageService storage, CancellationToken ct)
    {
        var dataset = await _datasets.GetAsync(GetUserId(), datasetId, ct);
        if (dataset is null) return NotFound();
        if (dataset.Status == Domain.Enums.DatasetStatus.Failed)
            return Conflict(new { message = "Dataset profiling failed. Please reprocess before forecasting." });
        await using var file = await storage.GetFileStreamAsync(dataset.StorageKey, ct);
        var json = await ai.ForecastAsync(file, dataset.OriginalFileName, JsonSerializer.Serialize(request, AiJsonOptions), ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(json));
    }

    // ── Helpers ──
    private Guid GetUserId()
    {
        var sub = User.FindFirstValue(ClaimTypes.NameIdentifier)
                  ?? User.FindFirstValue("sub");
        return Guid.Parse(sub!);
    }

    private static DatasetResponse MapResponse(Domain.Dataset d) =>
        new(d.Id, d.Name, d.Description, d.OriginalFileName, d.FileFormat, d.FileSizeBytes,
            d.Status.ToString(), d.RowCount, d.ColumnCount, d.CreatedAt, d.UpdatedAt);

    private static DatasetDetailResponse MapDetail(Domain.Dataset d) =>
        new(d.Id, d.Name, d.Description, d.OriginalFileName, d.FileFormat, d.FileSizeBytes,
            d.Status.ToString(), d.RowCount, d.ColumnCount,
            d.SchemaJson is not null ? JsonSerializer.Deserialize<JsonElement>(d.SchemaJson) : null,
            d.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(d.ProfileJson) : null,
            d.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(d.QualityJson) : null,
            d.ErrorMessage, d.CreatedAt, d.UpdatedAt);
}
