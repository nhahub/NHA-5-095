using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/agent")]
[Authorize]
public class AgentController : ControllerBase
{
    private readonly IAgentService _agent;
    public AgentController(IAgentService agent) => _agent = agent;

    /// <summary>Create an agent run.</summary>
    [HttpPost("runs")]
    [ProducesResponseType(typeof(AgentRunResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> CreateRun([FromBody] CreateAgentRunRequest request, CancellationToken ct)
    {
        var run = await _agent.CreateRunAsync(GetUserId(), request.ConversationId, request.Query, request.DatasetId, ct);
        return Created($"/api/v1/agent/runs/{run.Id}", MapRun(run));
    }

    /// <summary>Get an agent run.</summary>
    [HttpGet("runs/{runId:guid}")]
    public async Task<IActionResult> GetRun(Guid runId, CancellationToken ct)
    {
        var run = await _agent.GetRunAsync(GetUserId(), runId, ct);
        if (run is null) return NotFound();
        return Ok(MapRun(run));
    }

    /// <summary>Get tool executions for a run.</summary>
    [HttpGet("runs/{runId:guid}/tools")]
    public async Task<IActionResult> GetTools(Guid runId, CancellationToken ct)
    {
        var tools = await _agent.GetToolExecutionsAsync(GetUserId(), runId, ct);
        return Ok(tools.Select(t => new ToolExecutionResponse(
            t.Id, t.ToolName,
            t.InputParameters is not null ? JsonSerializer.Deserialize<JsonElement>(t.InputParameters) : null,
            t.Output is not null ? JsonSerializer.Deserialize<JsonElement>(t.Output) : null,
            t.Status.ToString(), t.StartedAt, t.CompletedAt, t.DurationMs, t.ErrorMessage)));
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static AgentRunResponse MapRun(Domain.AgentRun r) =>
        new(r.Id, r.Status.ToString(), r.UserQuery, r.FinalResponse,
            r.ToolCallCount, r.MaxToolCalls, r.StartedAt, r.CompletedAt, r.ErrorMessage, r.CreatedAt);
}
