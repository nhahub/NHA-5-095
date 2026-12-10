using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class AgentRun : BaseEntity
{
    public AgentRunStatus Status { get; set; } = AgentRunStatus.Pending;
    public string? UserQuery { get; set; }
    public string? FinalResponse { get; set; }
    public int ToolCallCount { get; set; }
    public int MaxToolCalls { get; set; } = 10;
    public DateTime? StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public string? ErrorMessage { get; set; }
    public int? TotalTokensUsed { get; set; }

    // Foreign keys
    public Guid ConversationId { get; set; }
    public ChatConversation Conversation { get; set; } = null!;

    // Navigation
    public ICollection<ToolExecution> ToolExecutions { get; set; } = new List<ToolExecution>();
    public ICollection<ChatMessage> Messages { get; set; } = new List<ChatMessage>();
}
