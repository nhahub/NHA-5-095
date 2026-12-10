using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Common;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/models")]
[Authorize]
public class ModelController : ControllerBase
{
    private readonly IModelService _models;

    public ModelController(IModelService models) => _models = models;

    [HttpGet]
    [ProducesResponseType(typeof(PagedResponse<MlModelResponse>), StatusCodes.Status200OK)]
    public async Task<IActionResult> List([FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var (items, total) = await _models.ListAsync(GetUserId(), paging.Page, paging.PageSize, ct);
        return Ok(new PagedResponse<MlModelResponse>
        {
            Items = items.Select(MapSummary).ToList(),
            Page = paging.Page,
            PageSize = paging.PageSize,
            TotalCount = total
        });
    }

    [HttpGet("{id:guid}")]
    [ProducesResponseType(typeof(MlModelDetailResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> Get(Guid id, CancellationToken ct)
    {
        var model = await _models.GetAsync(GetUserId(), id, ct);
        if (model is null) return NotFound();
        return Ok(MapDetail(model));
    }

    [HttpGet("{id:guid}/metrics")]
    public async Task<IActionResult> Metrics(Guid id, CancellationToken ct)
    {
        var model = await _models.GetAsync(GetUserId(), id, ct);
        if (model is null) return NotFound();
        return Ok(new
        {
            model.Id,
            model.ModelId,
            model.ModelName,
            model.PrimaryMetric,
            model.ValidationScore,
            model.TestScore,
            metrics = ParseJson(model.MetricsJson)
        });
    }

    [HttpGet("{id:guid}/versions")]
    public async Task<IActionResult> Versions(Guid id, CancellationToken ct)
    {
        var versions = await _models.GetVersionsAsync(GetUserId(), id, ct);
        return Ok(versions);
    }

    [HttpGet("{id:guid}/download")]
    public async Task<IActionResult> Download(Guid id, CancellationToken ct)
    {
        var (bytes, contentType, fileName) = await _models.DownloadAsync(GetUserId(), id, ct);
        return File(bytes, contentType, fileName);
    }

    public sealed record ModelPredictRequest(List<Dictionary<string, object?>> Records);

    [HttpPost("{id:guid}/predict")]
    public async Task<IActionResult> Predict(Guid id, [FromBody] ModelPredictRequest request, CancellationToken ct)
    {
        if (request.Records is null || request.Records.Count == 0)
            return BadRequest(new { message = "At least one input record is required." });
        if (request.Records.Count > 1000)
            return BadRequest(new { message = "Batch prediction is limited to 1,000 records per request." });

        var payload = JsonSerializer.Serialize(new { records = request.Records });
        var result = await _models.PredictAsync(GetUserId(), id, payload, ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(result));
    }

    [HttpPost("{id:guid}/validate")]
    public async Task<IActionResult> Validate(Guid id, CancellationToken ct)
    {
        var result = await _models.ValidateAsync(GetUserId(), id, ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(result));
    }

    [HttpGet("{id:guid}/report/pdf")]
    public async Task<IActionResult> DownloadReportPdf(Guid id, CancellationToken ct)
    {
        var (bytes, contentType, fileName) = await _models.DownloadReportPdfAsync(GetUserId(), id, ct);
        return File(bytes, contentType, fileName);
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static object? ParseJson(string? json) =>
        string.IsNullOrWhiteSpace(json) ? null : JsonSerializer.Deserialize<JsonElement>(json);

    private static MlModelResponse MapSummary(MlModel m) =>
        new(m.Id, m.ExperimentId, m.ModelId, m.ModelName, m.Algorithm, m.TaskType,
            m.TargetColumn, m.PrimaryMetric, m.ValidationScore, m.TestScore,
            m.CriticVerdict, m.CriticWarning, m.IsSelected, m.CreatedAt);

    private static MlModelDetailResponse MapDetail(MlModel m) =>
        new(m.Id, m.ExperimentId, m.ModelId, m.ModelName, m.Algorithm, m.TaskType,
            m.TargetColumn, m.PrimaryMetric, m.ValidationScore, m.TestScore,
            ParseJson(m.MetricsJson), ParseJson(m.ManifestJson), ParseJson(m.VersionsJson),
            m.CriticVerdict, m.CriticWarning, m.IsSelected, m.CreatedAt);
}
