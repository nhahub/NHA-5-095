using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/datasets/{datasetId:guid}/cleaning-plans")]
[Authorize]
public class CleaningController : ControllerBase
{
    private readonly ICleaningService _cleaning;
    public CleaningController(ICleaningService cleaning) => _cleaning = cleaning;

    /// <summary>Generate a proposed cleaning plan.</summary>
    [HttpPost]
    [ProducesResponseType(typeof(CleaningPlanResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> Create(Guid datasetId, [FromBody] CreateCleaningPlanRequest request, CancellationToken ct)
    {
        var operationsJson = JsonSerializer.Serialize(request.Operations);
        var plan = await _cleaning.CreatePlanAsync(GetUserId(), datasetId, request.Name, request.Description, operationsJson, ct);
        return Created($"/api/v1/datasets/{datasetId}/cleaning-plans/{plan.Id}", MapPlan(plan));
    }

    /// <summary>List cleaning plans for a dataset.</summary>
    [HttpGet]
    public async Task<IActionResult> List(Guid datasetId, CancellationToken ct)
    {
        var plans = await _cleaning.ListPlansAsync(GetUserId(), datasetId, ct);
        return Ok(plans.Select(MapPlan));
    }

    /// <summary>Get a cleaning plan.</summary>
    [HttpGet("{planId:guid}")]
    public async Task<IActionResult> Get(Guid datasetId, Guid planId, CancellationToken ct)
    {
        var plan = await _cleaning.GetPlanAsync(GetUserId(), datasetId, planId, ct);
        if (plan is null) return NotFound();
        return Ok(MapPlan(plan));
    }

    /// <summary>Approve a proposed cleaning plan.</summary>
    [HttpPost("{planId:guid}/approve")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Approve(Guid datasetId, Guid planId, CancellationToken ct)
    {
        await _cleaning.ApprovePlanAsync(GetUserId(), datasetId, planId, ct);
        return NoContent();
    }

    /// <summary>Reject a proposed cleaning plan.</summary>
    [HttpPost("{planId:guid}/reject")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Reject(Guid datasetId, Guid planId, CancellationToken ct)
    {
        await _cleaning.RejectPlanAsync(GetUserId(), datasetId, planId, ct);
        return NoContent();
    }

    /// <summary>Execute an approved cleaning plan.</summary>
    [HttpPost("{planId:guid}/execute")]
    [ProducesResponseType(StatusCodes.Status202Accepted)]
    public async Task<IActionResult> Execute(Guid datasetId, Guid planId, CancellationToken ct)
    {
        await _cleaning.ExecutePlanAsync(GetUserId(), datasetId, planId, ct);
        return Accepted();
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static CleaningPlanResponse MapPlan(Domain.CleaningPlan p) =>
        new(p.Id, p.Name, p.Description, p.Status.ToString(),
            JsonSerializer.Deserialize<List<CleaningOperation>>(p.Operations) ?? new(),
            p.PreviewResult is not null ? JsonSerializer.Deserialize<JsonElement>(p.PreviewResult) : null,
            p.ExecutionResult is not null ? JsonSerializer.Deserialize<JsonElement>(p.ExecutionResult) : null,
            p.AffectedRowCount, p.ApprovedAt, p.ExecutedAt, p.RejectedAt, p.CreatedAt);
}
