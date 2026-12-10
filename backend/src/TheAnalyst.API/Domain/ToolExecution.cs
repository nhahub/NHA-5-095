using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class ToolExecution : BaseEntity
{
    public string ToolName { get; set; } = string.Empty;
    public string? InputParameters { get; set; } // JSON
    public string? Output { get; set; }           // JSON
    public ToolExecutionStatus Status { get; set; } = ToolExecutionStatus.Pending;
    public DateTime? StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public long? DurationMs { get; set; }
    public string? ErrorMessage { get; set; }

    // Foreign keys
    public Guid AgentRunId { get; set; }
    public AgentRun AgentRun { get; set; } = null!;
}
