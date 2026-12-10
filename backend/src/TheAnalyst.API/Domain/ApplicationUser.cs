using Microsoft.AspNetCore.Identity;

namespace TheAnalyst.API.Domain;

public class ApplicationUser : IdentityUser<Guid>
{
    public string DisplayName { get; set; } = string.Empty;
    public string? PreferencesJson { get; set; }
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    public DateTime? UpdatedAt { get; set; }

    // Navigation properties
    public ICollection<Dataset> Datasets { get; set; } = new List<Dataset>();
    public ICollection<ChatConversation> Conversations { get; set; } = new List<ChatConversation>();
    public ICollection<AnalystReport> Reports { get; set; } = new List<AnalystReport>();
    public ICollection<RefreshToken> RefreshTokens { get; set; } = new List<RefreshToken>();
    public ICollection<Experiment> Experiments { get; set; } = new List<Experiment>();
}
