namespace TheAnalyst.API.Application.Abstraction;

/// <summary>
/// Orchestrates a multi-step agent run: receives a user request,
/// coordinates tool calls, and returns a final response.
/// </summary>
public interface IAgentOrchestrator
{
    Task<AgentResponse> ExecuteAsync(
        AgentRequest request,
        CancellationToken cancellationToken);
}

/// <summary>Payload sent to the orchestrator to start an agent run.</summary>
public record AgentRequest(
    Guid UserId,
    Guid ConversationId,
    string Query,
    Guid? DatasetId
);

/// <summary>Result returned by the orchestrator after an agent run completes.</summary>
public record AgentResponse(
    Guid AgentRunId,
    string Answer,
    bool IsPartial,
    List<string>? Citations
);