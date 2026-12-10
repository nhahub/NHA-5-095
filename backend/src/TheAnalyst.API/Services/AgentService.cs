using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class AgentService : IAgentService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly ILogger<AgentService> _log;

    public AgentService(AppDbContext db, IAiServiceClient ai, ILogger<AgentService> log)
    {
        _db = db;
        _ai = ai;
        _log = log;
    }

    public async Task<AgentRun> CreateRunAsync(Guid userId, Guid conversationId, string query, Guid? datasetId, CancellationToken ct)
    {
        var conversation = await _db.ChatConversations
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Conversation not found.");

        // Resolve dataset
        var effectiveDatasetId = datasetId ?? conversation.DatasetId;
        Dataset? dataset = null;
        if (effectiveDatasetId.HasValue)
        {
            dataset = await _db.Datasets.AsNoTracking()
                .FirstOrDefaultAsync(d => d.Id == effectiveDatasetId.Value && d.OwnerId == userId, ct)
                ?? throw new KeyNotFoundException("Dataset not found.");
        }

        var run = new AgentRun
        {
            ConversationId = conversationId,
            UserQuery = query,
            Status = AgentRunStatus.Running,
            StartedAt = DateTime.UtcNow
        };
        _db.AgentRuns.Add(run);

        // Save user message
        _db.ChatMessages.Add(new ChatMessage
        {
            ConversationId = conversationId,
            AgentRunId = run.Id,
            Role = MessageRole.User,
            Content = query
        });
        await _db.SaveChangesAsync(ct);

        var startedAt = DateTime.UtcNow;
        try
        {
            var context = BuildContext(dataset);

            var history = await _db.ChatMessages.AsNoTracking()
                .Where(m => m.ConversationId == conversationId)
                .OrderByDescending(m => m.CreatedAt)
                .ThenByDescending(m => m.Id)
                .Take(10)
                .Select(m => new { role = m.Role.ToString().ToLowerInvariant(), content = m.Content })
                .ToListAsync(ct);

            var chatPayload = JsonSerializer.Serialize(new
            {
                messages = history.AsEnumerable().Reverse(),
                dataset_context = context is null ? (object)new { } : JsonSerializer.Deserialize<JsonElement>(context)
            });

            var aiResponse = await _ai.ChatAsync(chatPayload, ct);

            var responseContent = AiServiceClient.ReadAnswer(aiResponse);
            var completedAt = DateTime.UtcNow;

            run.FinalResponse = responseContent;
            run.Status = AgentRunStatus.Completed;
            run.CompletedAt = completedAt;
            run.ToolCallCount = dataset is not null ? 1 : 0;

            if (dataset is not null)
            {
                _db.ToolExecutions.Add(new ToolExecution
                {
                    AgentRunId = run.Id,
                    ToolName = "dataset_evidence_lookup",
                    InputParameters = JsonSerializer.Serialize(new { datasetId = dataset.Id, datasetName = dataset.Name }),
                    Output = JsonSerializer.Serialize(new { hasProfile = dataset.ProfileJson is not null, hasQuality = dataset.QualityJson is not null, hasMetrics = dataset.MetricsJson is not null, hasAnomalies = dataset.AnomaliesJson is not null }),
                    Status = ToolExecutionStatus.Completed,
                    StartedAt = startedAt,
                    CompletedAt = completedAt,
                    DurationMs = (long)(completedAt - startedAt).TotalMilliseconds
                });
            }

            _db.ChatMessages.Add(new ChatMessage
            {
                ConversationId = conversationId,
                AgentRunId = run.Id,
                Role = MessageRole.Assistant,
                Content = responseContent
            });
        }
        catch (Exception ex)
        {
            _log.LogError(ex, "Agent run {RunId} failed", run.Id);
            run.Status = AgentRunStatus.Failed;
            run.CompletedAt = DateTime.UtcNow;
            run.ErrorMessage = ex.Message;

            _db.ChatMessages.Add(new ChatMessage
            {
                ConversationId = conversationId,
                AgentRunId = run.Id,
                Role = MessageRole.Assistant,
                Content = "I encountered an error while processing your request. Please try again."
            });
        }

        await _db.SaveChangesAsync(ct);
        return run;
    }

    public Task<AgentRun?> GetRunAsync(Guid userId, Guid runId, CancellationToken ct) =>
        _db.AgentRuns.AsNoTracking()
            .Include(ar => ar.Conversation)
            .Where(ar => ar.Id == runId && ar.Conversation.UserId == userId)
            .FirstOrDefaultAsync(ct);

    public async Task<List<ToolExecution>> GetToolExecutionsAsync(Guid userId, Guid runId, CancellationToken ct)
    {
        var run = await _db.AgentRuns.AsNoTracking()
            .Include(ar => ar.Conversation)
            .Where(ar => ar.Id == runId && ar.Conversation.UserId == userId)
            .FirstOrDefaultAsync(ct)
            ?? throw new KeyNotFoundException("Agent run not found.");

        return await _db.ToolExecutions.AsNoTracking()
            .Where(te => te.AgentRunId == runId)
            .OrderBy(te => te.CreatedAt)
            .ToListAsync(ct);
    }

    private static string? BuildContext(Dataset? dataset)
    {
        if (dataset is null) return null;
        return JsonSerializer.Serialize(new
        {
            dataset_name = dataset.Name,
            row_count = dataset.RowCount,
            column_count = dataset.ColumnCount,
            status = dataset.Status.ToString(),
            profile = dataset.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson) : (JsonElement?)null,
            quality = dataset.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson) : (JsonElement?)null,
            metrics = dataset.MetricsJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.MetricsJson) : (JsonElement?)null,
            anomalies = dataset.AnomaliesJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson) : (JsonElement?)null
        });
    }
}
