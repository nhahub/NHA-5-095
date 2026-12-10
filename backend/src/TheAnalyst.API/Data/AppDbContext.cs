using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Data;

public class AppDbContext : IdentityDbContext<ApplicationUser, IdentityRole<Guid>, Guid>
{
    public AppDbContext(DbContextOptions<AppDbContext> options) : base(options) { }

    public DbSet<Dataset> Datasets => Set<Dataset>();
    public DbSet<DatasetVersion> DatasetVersions => Set<DatasetVersion>();
    public DbSet<ProcessingJob> ProcessingJobs => Set<ProcessingJob>();
    public DbSet<CleaningPlan> CleaningPlans => Set<CleaningPlan>();
    public DbSet<AnalystReport> AnalystReports => Set<AnalystReport>();
    public DbSet<ChatConversation> ChatConversations => Set<ChatConversation>();
    public DbSet<ChatMessage> ChatMessages => Set<ChatMessage>();
    public DbSet<AgentRun> AgentRuns => Set<AgentRun>();
    public DbSet<ToolExecution> ToolExecutions => Set<ToolExecution>();
    public DbSet<RefreshToken> RefreshTokens => Set<RefreshToken>();
    public DbSet<Experiment> Experiments => Set<Experiment>();
    public DbSet<MlModel> MlModels => Set<MlModel>();

    protected override void OnModelCreating(ModelBuilder b)
    {
        base.OnModelCreating(b);

        // ── ApplicationUser ──
        b.Entity<ApplicationUser>(e =>
        {
            e.Property(u => u.DisplayName).HasMaxLength(200);
        });

        // ── Dataset ──
        b.Entity<Dataset>(e =>
        {
            e.HasKey(d => d.Id);
            e.Property(d => d.Name).HasMaxLength(200).IsRequired();
            e.Property(d => d.OriginalFileName).HasMaxLength(260).IsRequired();
            e.Property(d => d.StorageKey).HasMaxLength(500).IsRequired();
            e.Property(d => d.FileFormat).HasMaxLength(10).IsRequired();
            e.Property(d => d.ContentType).HasMaxLength(100);
            e.Property(d => d.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(d => d.ErrorMessage).HasMaxLength(2000);
            e.Property(d => d.RowVersion).IsRowVersion();

            e.HasIndex(d => d.OwnerId);
            e.HasIndex(d => d.Status);
            e.HasIndex(d => d.CreatedAt);
            e.HasIndex(d => new { d.OwnerId, d.IsDeleted });

            e.HasOne(d => d.Owner)
             .WithMany(u => u.Datasets)
             .HasForeignKey(d => d.OwnerId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasQueryFilter(d => !d.IsDeleted);
        });

        // ── DatasetVersion ──
        b.Entity<DatasetVersion>(e =>
        {
            e.HasKey(v => v.Id);
            e.Property(v => v.StoragePath).HasMaxLength(500).IsRequired();
            e.Property(v => v.ChangeDescription).HasMaxLength(1000);

            e.HasIndex(v => new { v.DatasetId, v.VersionNumber }).IsUnique();

            e.HasOne(v => v.Dataset)
             .WithMany(d => d.Versions)
             .HasForeignKey(v => v.DatasetId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(v => v.CleaningPlan)
             .WithOne(cp => cp.ResultVersion)
             .HasForeignKey<DatasetVersion>(v => v.CleaningPlanId)
             .OnDelete(DeleteBehavior.SetNull);

            e.HasOne(v => v.SourceVersion)
             .WithMany()
             .HasForeignKey(v => v.SourceVersionId)
             .OnDelete(DeleteBehavior.SetNull);
        });

        // ── ProcessingJob ──
        b.Entity<ProcessingJob>(e =>
        {
            e.HasKey(j => j.Id);
            e.Property(j => j.JobType).HasConversion<string>().HasMaxLength(30);
            e.Property(j => j.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(j => j.ErrorMessage).HasMaxLength(4000);
            e.Property(j => j.CorrelationId).HasMaxLength(100);

            e.HasIndex(j => j.Status);
            e.HasIndex(j => new { j.DatasetId, j.JobType });

            e.HasOne(j => j.Dataset)
             .WithMany(d => d.ProcessingJobs)
             .HasForeignKey(j => j.DatasetId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(j => j.DatasetVersion)
             .WithMany()
             .HasForeignKey(j => j.DatasetVersionId)
             .OnDelete(DeleteBehavior.SetNull);
        });

        // ── CleaningPlan ──
        b.Entity<CleaningPlan>(e =>
        {
            e.HasKey(cp => cp.Id);
            e.Property(cp => cp.Name).HasMaxLength(200).IsRequired();
            e.Property(cp => cp.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(cp => cp.Description).HasMaxLength(2000);

            e.HasIndex(cp => new { cp.DatasetId, cp.Status });

            e.HasOne(cp => cp.Dataset)
             .WithMany(d => d.CleaningPlans)
             .HasForeignKey(cp => cp.DatasetId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(cp => cp.SourceVersion)
             .WithMany()
             .HasForeignKey(cp => cp.SourceVersionId)
             .OnDelete(DeleteBehavior.SetNull);

            // ResultVersion relationship is configured on DatasetVersion side
        });

        // ── AnalystReport ──
        b.Entity<AnalystReport>(e =>
        {
            e.HasKey(r => r.Id);
            e.Property(r => r.Title).HasMaxLength(300).IsRequired();
            e.Property(r => r.Description).HasMaxLength(2000);
            e.Property(r => r.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(r => r.Format).HasConversion<string>().HasMaxLength(10);
            e.Property(r => r.StoragePath).HasMaxLength(500);
            e.Property(r => r.ErrorMessage).HasMaxLength(2000);

            e.HasIndex(r => r.UserId);
            e.HasIndex(r => r.DatasetId);

            e.HasOne(r => r.Dataset)
             .WithMany(d => d.Reports)
             .HasForeignKey(r => r.DatasetId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(r => r.DatasetVersion)
             .WithMany()
             .HasForeignKey(r => r.DatasetVersionId)
             .OnDelete(DeleteBehavior.SetNull);

            e.HasOne(r => r.User)
             .WithMany(u => u.Reports)
             .HasForeignKey(r => r.UserId)
             .OnDelete(DeleteBehavior.Cascade);
        });

        // ── ChatConversation ──
        b.Entity<ChatConversation>(e =>
        {
            e.HasKey(c => c.Id);
            e.Property(c => c.Title).HasMaxLength(300).IsRequired();

            e.HasIndex(c => c.UserId);

            e.HasOne(c => c.User)
             .WithMany(u => u.Conversations)
             .HasForeignKey(c => c.UserId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(c => c.Dataset)
             .WithMany()
             .HasForeignKey(c => c.DatasetId)
             .OnDelete(DeleteBehavior.SetNull);
        });

        // ── ChatMessage ──
        b.Entity<ChatMessage>(e =>
        {
            e.HasKey(m => m.Id);
            e.Property(m => m.Role).HasConversion<string>().HasMaxLength(20);
            e.Property(m => m.Content).IsRequired();

            e.HasIndex(m => m.ConversationId);
            e.HasIndex(m => m.CreatedAt);

            e.HasOne(m => m.Conversation)
             .WithMany(c => c.Messages)
             .HasForeignKey(m => m.ConversationId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(m => m.AgentRun)
             .WithMany(ar => ar.Messages)
             .HasForeignKey(m => m.AgentRunId)
             .OnDelete(DeleteBehavior.SetNull);
        });

        // ── AgentRun ──
        b.Entity<AgentRun>(e =>
        {
            e.HasKey(ar => ar.Id);
            e.Property(ar => ar.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(ar => ar.ErrorMessage).HasMaxLength(4000);

            e.HasIndex(ar => ar.ConversationId);

            e.HasOne(ar => ar.Conversation)
             .WithMany(c => c.AgentRuns)
             .HasForeignKey(ar => ar.ConversationId)
             .OnDelete(DeleteBehavior.Cascade);
        });

        // ── ToolExecution ──
        b.Entity<ToolExecution>(e =>
        {
            e.HasKey(te => te.Id);
            e.Property(te => te.ToolName).HasMaxLength(100).IsRequired();
            e.Property(te => te.Status).HasConversion<string>().HasMaxLength(20);
            e.Property(te => te.ErrorMessage).HasMaxLength(4000);

            e.HasIndex(te => te.AgentRunId);

            e.HasOne(te => te.AgentRun)
             .WithMany(ar => ar.ToolExecutions)
             .HasForeignKey(te => te.AgentRunId)
             .OnDelete(DeleteBehavior.Cascade);
        });

        // ── RefreshToken ──
        b.Entity<RefreshToken>(e =>
        {
            e.HasKey(rt => rt.Id);
            e.Property(rt => rt.TokenHash).HasMaxLength(128).IsRequired();
            e.Property(rt => rt.ReplacedByTokenHash).HasMaxLength(128);

            e.HasIndex(rt => rt.TokenHash).IsUnique();
            e.HasIndex(rt => rt.UserId);

            e.HasOne(rt => rt.User)
             .WithMany(u => u.RefreshTokens)
             .HasForeignKey(rt => rt.UserId)
             .OnDelete(DeleteBehavior.Cascade);
        });

        // ── Experiment ──
        b.Entity<Experiment>(e =>
        {
            e.HasKey(ex => ex.Id);
            e.Property(ex => ex.Name).HasMaxLength(200).IsRequired();
            e.Property(ex => ex.Objective).HasMaxLength(4000).IsRequired();
            e.Property(ex => ex.Status).HasConversion<string>().HasMaxLength(30);
            e.Property(ex => ex.ThreadId).HasMaxLength(128).IsRequired();
            e.Property(ex => ex.PythonExperimentId).HasMaxLength(128);
            e.Property(ex => ex.PythonRunId).HasMaxLength(128);
            e.Property(ex => ex.CurrentNode).HasMaxLength(100);
            e.Property(ex => ex.TaskType).HasMaxLength(60);
            e.Property(ex => ex.TargetColumn).HasMaxLength(200);
            e.Property(ex => ex.PrimaryMetric).HasMaxLength(100);
            e.Property(ex => ex.ErrorMessage).HasMaxLength(4000);
            e.Property(ex => ex.PendingKind).HasMaxLength(30);
            e.Property(ex => ex.LeaseOwner).HasMaxLength(128);
            e.Property(ex => ex.ArtifactStorageKey).HasMaxLength(500);
            e.Property(ex => ex.ReportPdfStorageKey).HasMaxLength(500);

            e.HasIndex(ex => ex.ThreadId).IsUnique();
            e.HasIndex(ex => ex.OwnerId);
            e.HasIndex(ex => ex.DatasetId);
            e.HasIndex(ex => ex.Status);
            e.HasIndex(ex => new { ex.PendingKind, ex.LeaseExpiresAt });

            e.HasOne(ex => ex.Owner)
             .WithMany(u => u.Experiments)
             .HasForeignKey(ex => ex.OwnerId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(ex => ex.Dataset)
             .WithMany()
             .HasForeignKey(ex => ex.DatasetId)
             .OnDelete(DeleteBehavior.Cascade);
        });

        // ── MlModel ──
        b.Entity<MlModel>(e =>
        {
            e.HasKey(m => m.Id);
            e.Property(m => m.ModelId).HasMaxLength(128).IsRequired();
            e.Property(m => m.ModelName).HasMaxLength(200).IsRequired();
            e.Property(m => m.Algorithm).HasMaxLength(120).IsRequired();
            e.Property(m => m.TaskType).HasMaxLength(60);
            e.Property(m => m.TargetColumn).HasMaxLength(200);
            e.Property(m => m.PrimaryMetric).HasMaxLength(100);
            e.Property(m => m.CriticVerdict).HasMaxLength(60);
            e.Property(m => m.CriticWarning).HasMaxLength(2000);
            e.Property(m => m.ArtifactStorageKey).HasMaxLength(500);
            e.Property(m => m.ReportPdfStorageKey).HasMaxLength(500);

            e.HasIndex(m => m.OwnerId);
            e.HasIndex(m => m.ExperimentId);

            e.HasOne(m => m.Experiment)
             .WithMany(ex => ex.Models)
             .HasForeignKey(m => m.ExperimentId)
             .OnDelete(DeleteBehavior.Cascade);

            e.HasOne(m => m.Owner)
             .WithMany()
             .HasForeignKey(m => m.OwnerId)
             .OnDelete(DeleteBehavior.NoAction);
        });
    }

    public override Task<int> SaveChangesAsync(CancellationToken ct = default)
    {
        var now = DateTime.UtcNow;
        foreach (var entry in ChangeTracker.Entries<BaseEntity>())
        {
            if (entry.State == EntityState.Modified)
                entry.Entity.UpdatedAt = now;
        }
        foreach (var entry in ChangeTracker.Entries<ApplicationUser>())
        {
            if (entry.State == EntityState.Modified)
                entry.Entity.UpdatedAt = now;
        }
        return base.SaveChangesAsync(ct);
    }
}
