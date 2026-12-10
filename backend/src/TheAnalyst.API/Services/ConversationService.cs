using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Domain.Enums;

namespace TheAnalyst.API.Services;

public sealed class ConversationService : IConversationService
{
    private readonly AppDbContext _db;
    private readonly IAiServiceClient _ai;
    private readonly ILogger<ConversationService> _log;

    public ConversationService(AppDbContext db, IAiServiceClient ai, ILogger<ConversationService> log)
    {
        _db = db; _ai = ai; _log = log;
    }

    public async Task<ChatConversation> CreateAsync(Guid userId, string title, Guid? datasetId, CancellationToken ct)
    {
        // Validate dataset ownership if provided
        if (datasetId.HasValue)
        {
            var dataset = await _db.Datasets.AsNoTracking()
                .FirstOrDefaultAsync(d => d.Id == datasetId.Value && d.OwnerId == userId, ct)
                ?? throw new KeyNotFoundException("Dataset not found.");
        }

        var conversation = new ChatConversation
        {
            Title = title,
            UserId = userId,
            DatasetId = datasetId
        };

        _db.ChatConversations.Add(conversation);
        await _db.SaveChangesAsync(ct);
        return conversation;
    }

    public async Task<(List<ChatConversation> Items, int TotalCount)> ListAsync(Guid userId, int page, int pageSize, CancellationToken ct)
    {
        var query = _db.ChatConversations.AsNoTracking()
            .Where(c => c.UserId == userId && c.IsActive);
        var total = await query.CountAsync(ct);
        var items = await query
            .OrderByDescending(c => c.UpdatedAt ?? c.CreatedAt)
            .Skip((page - 1) * pageSize)
            .Take(pageSize)
            .ToListAsync(ct);
        return (items, total);
    }

    public async Task<Dictionary<Guid, int>> GetMessageCountsAsync(IEnumerable<Guid> conversationIds, CancellationToken ct)
    {
        var ids = conversationIds.Distinct().ToList();
        if (ids.Count == 0) return new Dictionary<Guid, int>();
        return await _db.ChatMessages.AsNoTracking()
            .Where(m => ids.Contains(m.ConversationId))
            .GroupBy(m => m.ConversationId)
            .Select(g => new { g.Key, Count = g.Count() })
            .ToDictionaryAsync(x => x.Key, x => x.Count, ct);
    }

    public Task<ChatConversation?> GetAsync(Guid userId, Guid conversationId, CancellationToken ct) =>
        _db.ChatConversations.AsNoTracking()
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct);

    public async Task UpdateAsync(Guid userId, Guid conversationId, string? title, CancellationToken ct)
    {
        var conversation = await _db.ChatConversations
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Conversation not found.");

        if (title is not null)
            conversation.Title = title;

        await _db.SaveChangesAsync(ct);
    }

    public async Task DeleteAsync(Guid userId, Guid conversationId, CancellationToken ct)
    {
        var conversation = await _db.ChatConversations
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Conversation not found.");

        conversation.IsActive = false;
        await _db.SaveChangesAsync(ct);
    }

    public async Task<List<ChatMessage>> GetMessagesAsync(Guid userId, Guid conversationId, int page, int pageSize, CancellationToken ct)
    {
        var conversation = await _db.ChatConversations.AsNoTracking()
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Conversation not found.");

        return await _db.ChatMessages.AsNoTracking()
            .Where(m => m.ConversationId == conversationId)
            .OrderBy(m => m.CreatedAt)
            .ThenBy(m => m.Id)
            .Skip((page - 1) * pageSize)
            .Take(pageSize)
            .ToListAsync(ct);
    }

    public async Task<ChatMessage> SendMessageAsync(Guid userId, Guid conversationId, string content, CancellationToken ct)
    {
        var (conversation, userMessage, chatPayload) = await PrepareUserTurnAsync(userId, conversationId, content, ct);

        // Call AI
        ChatMessage assistantMessage;
        try
        {
            var aiResponse = await _ai.ChatAsync(chatPayload, ct);
            var responseContent = AiServiceClient.ReadAnswer(aiResponse);

            assistantMessage = new ChatMessage
            {
                ConversationId = conversationId,
                Role = MessageRole.Assistant,
                Content = responseContent
            };
        }
        catch (Exception ex)
        {
            _log.LogWarning(ex, "AI chat failed for conversation {ConversationId}", conversationId);
            assistantMessage = new ChatMessage
            {
                ConversationId = conversationId,
                Role = MessageRole.Assistant,
                Content = "I'm sorry, the AI service is currently unavailable. Please try again later."
            };
        }

        conversation.UpdatedAt = DateTime.UtcNow;
        _db.ChatMessages.Add(assistantMessage);
        await _db.SaveChangesAsync(ct);
        return assistantMessage;
    }

    public async Task<ChatMessage> StreamMessageAsync(
        Guid userId,
        Guid conversationId,
        string content,
        Func<string, Task> onSseEvent,
        CancellationToken ct)
    {
        var (conversation, _, chatPayload) = await PrepareUserTurnAsync(userId, conversationId, content, ct);

        var sb = new System.Text.StringBuilder();
        string? finalContent = null;

        try
        {
            using var aiResp = await _ai.StreamChatAsync(chatPayload, ct);
            await using var stream = await aiResp.Content.ReadAsStreamAsync(ct);
            using var reader = new StreamReader(stream);

            while (!ct.IsCancellationRequested)
            {
                var line = await reader.ReadLineAsync(ct);
                if (line is null) break;
                if (!line.StartsWith("data: ", StringComparison.Ordinal)) continue;

                var json = line[6..].Trim();
                if (string.IsNullOrEmpty(json)) continue;

                using var doc = JsonDocument.Parse(json);
                if (doc.RootElement.TryGetProperty("delta", out var deltaEl) && deltaEl.ValueKind == JsonValueKind.String)
                {
                    var delta = deltaEl.GetString() ?? "";
                    sb.Append(delta);
                    await onSseEvent(JsonSerializer.Serialize(new { delta }));
                }
                else if (doc.RootElement.TryGetProperty("done", out var doneEl) && doneEl.ValueKind == JsonValueKind.True)
                {
                    if (doc.RootElement.TryGetProperty("response", out var respEl) && respEl.ValueKind == JsonValueKind.String)
                        finalContent = respEl.GetString();
                }
            }
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _log.LogWarning(ex, "AI streaming chat failed for conversation {ConversationId}", conversationId);
            if (sb.Length == 0)
            {
                const string fallback = "I'm sorry, the AI service is currently unavailable. Please try again later.";
                sb.Append(fallback);
                await onSseEvent(JsonSerializer.Serialize(new { delta = fallback }));
            }
        }

        var responseText = !string.IsNullOrWhiteSpace(finalContent)
            ? finalContent!
            : (sb.Length > 0 ? sb.ToString() : "I'm sorry, the AI service returned an empty response.");

        var assistantMessage = new ChatMessage
        {
            ConversationId = conversationId,
            Role = MessageRole.Assistant,
            Content = responseText
        };
        conversation.UpdatedAt = DateTime.UtcNow;
        _db.ChatMessages.Add(assistantMessage);
        await _db.SaveChangesAsync(ct);

        await onSseEvent(JsonSerializer.Serialize(new
        {
            done = true,
            message = new
            {
                id = assistantMessage.Id,
                role = assistantMessage.Role.ToString(),
                content = assistantMessage.Content,
                tokensUsed = assistantMessage.TokensUsed,
                createdAt = assistantMessage.CreatedAt
            }
        }));

        return assistantMessage;
    }

    private async Task<(ChatConversation Conversation, ChatMessage UserMessage, string Payload)> PrepareUserTurnAsync(
        Guid userId, Guid conversationId, string content, CancellationToken ct)
    {
        var conversation = await _db.ChatConversations
            .FirstOrDefaultAsync(c => c.Id == conversationId && c.UserId == userId, ct)
            ?? throw new KeyNotFoundException("Conversation not found.");

        var userMessage = new ChatMessage
        {
            ConversationId = conversationId,
            Role = MessageRole.User,
            Content = content
        };
        _db.ChatMessages.Add(userMessage);
        await _db.SaveChangesAsync(ct);

        var history = await _db.ChatMessages.AsNoTracking()
            .Where(m => m.ConversationId == conversationId)
            .OrderByDescending(m => m.CreatedAt)
            .ThenByDescending(m => m.Id)
            .Take(12)
            .Select(m => new { role = m.Role.ToString().ToLowerInvariant(), content = m.Content })
            .ToListAsync(ct);

        string? datasetContext = null;
        if (conversation.DatasetId.HasValue)
        {
            var dataset = await _db.Datasets.AsNoTracking()
                .FirstOrDefaultAsync(d => d.Id == conversation.DatasetId.Value && d.OwnerId == userId, ct);
            if (dataset is not null)
            {
                datasetContext = JsonSerializer.Serialize(new
                {
                    dataset_name = dataset.Name,
                    row_count = dataset.RowCount,
                    column_count = dataset.ColumnCount,
                    profile = dataset.ProfileJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.ProfileJson) : (JsonElement?)null,
                    quality = dataset.QualityJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.QualityJson) : (JsonElement?)null,
                    metrics = dataset.MetricsJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.MetricsJson) : (JsonElement?)null,
                    anomalies = dataset.AnomaliesJson is not null ? JsonSerializer.Deserialize<JsonElement>(dataset.AnomaliesJson) : (JsonElement?)null
                });
            }
        }

        var chatPayload = JsonSerializer.Serialize(new
        {
            messages = history.AsEnumerable().Reverse(),
            dataset_context = datasetContext is null ? (object)new { } : JsonSerializer.Deserialize<JsonElement>(datasetContext),
            question = content
        });

        return (conversation, userMessage, chatPayload);
    }
}
