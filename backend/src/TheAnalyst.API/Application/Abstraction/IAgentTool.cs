namespace TheAnalyst.API.Application.Abstraction;

/// <summary>
/// Represents a single tool that the agent can invoke during a run
/// (e.g. GetDatasetProfile, DetectAnomalies, CalculateMetric).
/// </summary>
public interface IAgentTool
{
    string Name { get; }

    Task<ToolResult> ExecuteAsync(
        ToolInput input,
        CancellationToken cancellationToken);
}

/// <summary>Input passed to a tool by the orchestrator.</summary>
public record ToolInput(
    Guid AgentRunId,
    Guid? DatasetId,
    string ParametersJson
);

/// <summary>Output returned by a tool after execution.</summary>
public record ToolResult(
    bool Success,
    string? OutputJson,
    string? ErrorMessage
);