namespace TheAnalyst.API.Domain;

public class ChatConversation : BaseEntity
{
    public string Title { get; set; } = string.Empty;
    public string? Context { get; set; } // JSON - dataset context
    public bool IsActive { get; set; } = true;

    // Foreign keys
    public Guid UserId { get; set; }
    public ApplicationUser User { get; set; } = null!;

    public Guid? DatasetId { get; set; }
    public Dataset? Dataset { get; set; }

    // Navigation
    public ICollection<ChatMessage> Messages { get; set; } = new List<ChatMessage>();
    public ICollection<AgentRun> AgentRuns { get; set; } = new List<AgentRun>();
}
