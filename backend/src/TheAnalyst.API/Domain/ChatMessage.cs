using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Domain;

public class ChatMessage : BaseEntity
{
    public MessageRole Role { get; set; }
    public string Content { get; set; } = string.Empty;
    public string? ToolCalls { get; set; }    // JSON
    public string? ToolResults { get; set; }  // JSON
    public int? TokensUsed { get; set; }

    // Foreign keys
    public Guid ConversationId { get; set; }
    public ChatConversation Conversation { get; set; } = null!;

    public Guid? AgentRunId { get; set; }
    public AgentRun? AgentRun { get; set; }
}
