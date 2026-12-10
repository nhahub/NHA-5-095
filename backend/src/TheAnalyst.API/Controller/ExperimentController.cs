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
[Route("api/v1/experiments")]
[Authorize]
public class ExperimentController : ControllerBase
{
    private readonly IExperimentService _experiments;

    public ExperimentController(IExperimentService experiments) => _experiments = experiments;

    [HttpPost]
    [ProducesResponseType(typeof(ExperimentDetailResponse), StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Create([FromBody] CreateExperimentRequest request, CancellationToken ct)
    {
        var exp = await _experiments.CreateAndEnqueueAsync(GetUserId(), request.DatasetId, request.Name, request.Objective, ct);
        return Accepted($"/api/v1/experiments/{exp.Id}", MapDetail(exp));
    }

    [HttpGet]
    [ProducesResponseType(typeof(PagedResponse<ExperimentResponse>), StatusCodes.Status200OK)]
    public async Task<IActionResult> List([FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var (items, total) = await _experiments.ListAsync(GetUserId(), paging.Page, paging.PageSize, ct);
        return Ok(new PagedResponse<ExperimentResponse>
        {
            Items = items.Select(MapSummary).ToList(),
            Page = paging.Page,
            PageSize = paging.PageSize,
            TotalCount = total
        });
    }

    [HttpGet("{id:guid}")]
    [ProducesResponseType(typeof(ExperimentDetailResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> Get(Guid id, CancellationToken ct)
    {
        var exp = await _experiments.GetAsync(GetUserId(), id, ct);
        if (exp is null) return NotFound();
        return Ok(MapDetail(exp));
    }

    [HttpGet("{id:guid}/status")]
    [ProducesResponseType(typeof(ExperimentStatusResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> Status(Guid id, CancellationToken ct)
    {
        var exp = await _experiments.GetAsync(GetUserId(), id, ct);
        if (exp is null) return NotFound();
        return Ok(new ExperimentStatusResponse(
            exp.Id,
            exp.Status.ToString(),
            exp.ThreadId,
            exp.CurrentNode,
            ParseJsonOrNull(exp.PendingInterruptJson),
            exp.ErrorMessage,
            exp.StartedAt,
            exp.CompletedAt));
    }

    [HttpPost("{id:guid}/approve")]
    [ProducesResponseType(typeof(ExperimentDetailResponse), StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Approve(Guid id, [FromBody] ApproveExperimentRequest request, CancellationToken ct)
    {
        var exp = await _experiments.SubmitApprovalAsync(
            GetUserId(), id, request.Approved, request.Correction, request.Answers, ct);
        return Accepted($"/api/v1/experiments/{exp.Id}", MapDetail(exp));
    }

    [HttpPost("{id:guid}/resume")]
    [ProducesResponseType(typeof(ExperimentDetailResponse), StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Resume(Guid id, [FromBody] ResumeExperimentRequest? request, CancellationToken ct)
    {
        var exp = await _experiments.EnqueueResumeAsync(
            GetUserId(), id, request?.Decision, request?.RetryFailed ?? false, ct);
        return Accepted($"/api/v1/experiments/{exp.Id}", MapDetail(exp));
    }

    [HttpPost("{id:guid}/cancel")]
    [ProducesResponseType(typeof(ExperimentDetailResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> Cancel(Guid id, CancellationToken ct)
    {
        var exp = await _experiments.CancelAsync(GetUserId(), id, ct);
        return Ok(MapDetail(exp));
    }

    [HttpGet("{id:guid}/results")]
    public async Task<IActionResult> Results(Guid id, CancellationToken ct)
    {
        var exp = await _experiments.GetAsync(GetUserId(), id, ct);
        if (exp is null) return NotFound();
        if (string.IsNullOrWhiteSpace(exp.ResultsJson))
            return NotFound(new { message = "Experiment results are not available yet." });
        return Ok(JsonSerializer.Deserialize<JsonElement>(exp.ResultsJson));
    }

    [HttpGet("{id:guid}/logs")]
    public async Task<IActionResult> Logs(Guid id, CancellationToken ct)
    {
        var logs = await _experiments.GetLogsAsync(GetUserId(), id, ct);
        return Ok(logs);
    }

    [HttpGet("{id:guid}/report")]
    public async Task<IActionResult> DownloadMarkdownReport(Guid id, CancellationToken ct)
    {
        var (bytes, contentType, fileName) = await _experiments.DownloadReportAsync(GetUserId(), id, "report_md", ct);
        return File(bytes, contentType, fileName);
    }

    [HttpGet("{id:guid}/report/pdf")]
    public async Task<IActionResult> DownloadPdfReport(Guid id, CancellationToken ct)
    {
        var (bytes, contentType, fileName) = await _experiments.DownloadReportAsync(GetUserId(), id, "report_pdf", ct);
        return File(bytes, contentType, fileName);
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static object? ParseJsonOrNull(string? json) =>
        string.IsNullOrWhiteSpace(json) ? null : JsonSerializer.Deserialize<JsonElement>(json);

    private static ExperimentResponse MapSummary(Experiment e) =>
        new(e.Id, e.DatasetId, e.Name, e.Objective, e.Status.ToString(), e.ThreadId,
            e.CurrentNode, e.TaskType, e.TargetColumn, e.PrimaryMetric, e.ErrorMessage,
            e.StartedAt, e.CompletedAt, e.CreatedAt, e.UpdatedAt);

    private static ExperimentDetailResponse MapDetail(Experiment e) =>
        new(e.Id, e.DatasetId, e.Name, e.Objective, e.Status.ToString(), e.ThreadId,
            e.PythonExperimentId, e.PythonRunId, e.CurrentNode, e.TaskType, e.TargetColumn,
            e.PrimaryMetric, ParseJsonOrNull(e.PendingInterruptJson), ParseJsonOrNull(e.ResultsJson),
            ParseJsonOrNull(e.ReportJson), e.ErrorMessage, e.StartedAt, e.CompletedAt, e.CreatedAt, e.UpdatedAt);
}
