using System.Security.Claims;
using System.Text;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1")]
[Authorize]
public class ReportController : ControllerBase
{
    private readonly IReportService _reports;
    public ReportController(IReportService reports) => _reports = reports;

    /// <summary>Create a report for a dataset.</summary>
    [HttpPost("datasets/{datasetId:guid}/reports")]
    [ProducesResponseType(typeof(ReportResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> Create(Guid datasetId, [FromBody] CreateReportRequest request, CancellationToken ct)
    {
        var metricsFilter = request.IncludeMetrics is not null
            ? string.Join(",", request.IncludeMetrics) : null;
        var report = await _reports.CreateReportAsync(
            GetUserId(), datasetId, request.Title, request.Description,
            request.Format, metricsFilter, request.IncludeAnomalies, request.IncludeAiInsights, ct);
        return Created($"/api/v1/reports/{report.Id}", MapReport(report));
    }

    /// <summary>List all reports for the current user.</summary>
    [HttpGet("reports")]
    public async Task<IActionResult> ListAll(CancellationToken ct)
    {
        var reports = await _reports.ListAllReportsAsync(GetUserId(), ct);
        return Ok(reports.Select(MapReport));
    }

    /// <summary>List reports for a dataset.</summary>
    [HttpGet("datasets/{datasetId:guid}/reports")]
    public async Task<IActionResult> List(Guid datasetId, CancellationToken ct)
    {
        var reports = await _reports.ListReportsAsync(GetUserId(), datasetId, ct);
        return Ok(reports.Select(MapReport));
    }

    /// <summary>Get a report.</summary>
    [HttpGet("reports/{reportId:guid}")]
    public async Task<IActionResult> Get(Guid reportId, CancellationToken ct)
    {
        var report = await _reports.GetReportAsync(GetUserId(), reportId, ct);
        if (report is null) return NotFound();
        return Ok(MapReport(report));
    }

    /// <summary>Download a report.</summary>
    [HttpGet("reports/{reportId:guid}/download")]
    public async Task<IActionResult> Download(Guid reportId, CancellationToken ct)
    {
        var (content, contentType, fileName) = await _reports.DownloadReportAsync(GetUserId(), reportId, ct);
        return File(content, contentType, fileName);
    }

    [HttpGet("reports/{reportId:guid}/pdf")]
    public async Task<IActionResult> DownloadPdf(Guid reportId, [FromServices] IAiServiceClient ai, CancellationToken ct)
    {
        const int maxHtmlLength = 250_000;
        var (stream, _, fileName) = await _reports.DownloadReportAsync(GetUserId(), reportId, ct);
        await using var content = stream;
        using var reader = new StreamReader(content, Encoding.UTF8, leaveOpen: true);
        var buffer = new char[maxHtmlLength + 1];
        var length = await reader.ReadBlockAsync(buffer.AsMemory(), ct);
        if (length > maxHtmlLength)
            return StatusCode(StatusCodes.Status413PayloadTooLarge, new { message = "The saved report is too large to export as PDF." });
        var pdf = await ai.RenderReportPdfAsync(new string(buffer, 0, length), ct);
        return File(pdf, "application/pdf", Path.ChangeExtension(fileName, ".pdf"));
    }

    /// <summary>Delete a report.</summary>
    [HttpDelete("reports/{reportId:guid}")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Delete(Guid reportId, CancellationToken ct)
    {
        await _reports.DeleteReportAsync(GetUserId(), reportId, ct);
        return NoContent();
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static ReportResponse MapReport(Domain.AnalystReport r) =>
        new(r.Id, r.Title, r.Description, r.Status.ToString(), r.Format.ToString(),
            r.GeneratedAt, r.ErrorMessage, r.DatasetId, r.CreatedAt);
}
