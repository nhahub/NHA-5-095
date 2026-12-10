using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Dtos;
using TheAnalyst.API.Services;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/ai")]
[Authorize]
public class AiController : ControllerBase
{
    private readonly IAiServiceClient _ai;
    private readonly IDatasetService _datasets;
    private readonly IMetricsService _metrics;
    private readonly ICleaningService _cleaning;

    public AiController(
        IAiServiceClient ai,
        IDatasetService datasets,
        IMetricsService metrics,
        ICleaningService cleaning)
    {
        _ai = ai;
        _datasets = datasets;
        _metrics = metrics;
        _cleaning = cleaning;
    }

    [HttpPost("chat")]
    public async Task<IActionResult> Chat([FromBody] AiChatRequest request, CancellationToken ct)
    {
        var userId = GetUserId();
        object datasetContext = new { };
        if (request.DatasetId.HasValue)
        {
            var ds = await _datasets.GetAsync(userId, request.DatasetId.Value, ct)
                ?? throw new KeyNotFoundException("Dataset not found.");
            datasetContext = new
            {
                dataset_name = ds.Name,
                row_count = ds.RowCount,
                column_count = ds.ColumnCount,
                profile_data = ds.ProfileJson is null ? (JsonElement?)null : JsonSerializer.Deserialize<JsonElement>(ds.ProfileJson),
                quality_data = ds.QualityJson is null ? (JsonElement?)null : JsonSerializer.Deserialize<JsonElement>(ds.QualityJson),
                metrics_results = ds.MetricsJson is null ? (JsonElement?)null : JsonSerializer.Deserialize<JsonElement>(ds.MetricsJson)
            };
        }

        var msgs = (request.History ?? new List<AiChatMessageInput>())
            .Select(m => new { role = m.Role.ToLowerInvariant(), content = m.Content })
            .Append(new { role = "user", content = request.Message })
            .ToArray();

        var raw = await _ai.ChatAsync(JsonSerializer.Serialize(new { messages = msgs, dataset_context = datasetContext }), ct);
        return Ok(new { response = AiServiceClient.ReadAnswer(raw) });
    }

    [HttpPost("analyze")]
    public async Task<IActionResult> Analyze([FromBody] AnalyzeRequest request, CancellationToken ct)
    {
        if (!request.DatasetId.HasValue)
            return BadRequest(new { message = "DatasetId is required." });

        var json = await _metrics.AnalyzeAsync(GetUserId(), request.DatasetId.Value, request.Question, ct);
        return Ok(JsonSerializer.Deserialize<JsonElement>(json));
    }

    [HttpPost("insights")]
    public async Task<IActionResult> Insights([FromBody] AiCleaningPlanProposalRequest request, CancellationToken ct)
    {
        var insights = await _metrics.GetInsightsAsync(GetUserId(), request.DatasetId, ct);
        return Ok(insights);
    }

    [HttpPost("cleaning-plan")]
    public async Task<IActionResult> ProposeCleaningPlan([FromBody] AiCleaningPlanProposalRequest request, CancellationToken ct)
    {
        var userId = GetUserId();
        var ds = await _datasets.GetAsync(userId, request.DatasetId, ct)
            ?? throw new KeyNotFoundException("Dataset not found.");

        var ops = new List<object>();
        if (!string.IsNullOrWhiteSpace(ds.ProfileJson))
        {
            using var pdoc = JsonDocument.Parse(ds.ProfileJson);
            if (pdoc.RootElement.TryGetProperty("duplicate_rows", out var dups) && dups.ValueKind == JsonValueKind.Number && dups.GetInt32() > 0)
            {
                ops.Add(new { type = "remove_duplicates" });
            }
            if (pdoc.RootElement.TryGetProperty("columns", out var cols) && cols.ValueKind == JsonValueKind.Object)
            {
                foreach (var c in cols.EnumerateObject())
                {
                    var miss = c.Value.TryGetProperty("missing_count", out var mc) && mc.ValueKind == JsonValueKind.Number ? mc.GetInt32() : 0;
                    var ctype = c.Value.TryGetProperty("type", out var ctEl) ? ctEl.GetString() : "categorical";
                    if (miss > 0)
                    {
                        ops.Add(new
                        {
                            type = "handle_missing_values",
                            column = c.Name,
                            strategy = string.Equals(ctype, "numeric", StringComparison.OrdinalIgnoreCase) ? "fill_median" : "drop"
                        });
                    }
                }
            }
        }

        if (ops.Count == 0)
            ops.Add(new { type = "remove_duplicates" });

        var plan = await _cleaning.CreatePlanAsync(
            userId,
            request.DatasetId,
            $"AI Proposed Cleaning Plan ({DateTime.UtcNow:yyyy-MM-dd HH:mm})",
            "Generated from stored dataset quality and profile diagnostics.",
            JsonSerializer.Serialize(ops),
            ct);

        return Created($"/api/v1/datasets/{request.DatasetId}/cleaning-plans/{plan.Id}", new
        {
            plan.Id,
            plan.Name,
            plan.Description,
            Status = plan.Status.ToString(),
            Operations = JsonSerializer.Deserialize<JsonElement>(plan.Operations),
            PreviewResult = string.IsNullOrWhiteSpace(plan.PreviewResult) ? (JsonElement?)null : JsonSerializer.Deserialize<JsonElement>(plan.PreviewResult),
            plan.CreatedAt
        });
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);
}
