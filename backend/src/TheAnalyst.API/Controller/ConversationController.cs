using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Common;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/conversations")]
[Authorize]
public class ConversationController : ControllerBase
{
    private readonly IConversationService _conversations;
    public ConversationController(IConversationService conversations) => _conversations = conversations;

    /// <summary>Create a new conversation.</summary>
    [HttpPost]
    [ProducesResponseType(typeof(ConversationResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> Create([FromBody] CreateConversationRequest request, CancellationToken ct)
    {
        var conversation = await _conversations.CreateAsync(GetUserId(), request.Title, request.DatasetId, ct);
        return Created($"/api/v1/conversations/{conversation.Id}",
            new ConversationResponse(conversation.Id, conversation.Title, conversation.DatasetId, conversation.IsActive, 0, conversation.CreatedAt, null));
    }

    /// <summary>List conversations.</summary>
    [HttpGet]
    public async Task<IActionResult> List([FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var (items, total) = await _conversations.ListAsync(GetUserId(), paging.Page, paging.PageSize, ct);
        var counts = await _conversations.GetMessageCountsAsync(items.Select(c => c.Id), ct);
        return Ok(new PagedResponse<ConversationResponse>
        {
            Items = items.Select(c => new ConversationResponse(
                c.Id, c.Title, c.DatasetId, c.IsActive, counts.GetValueOrDefault(c.Id, 0), c.CreatedAt, c.UpdatedAt)).ToList(),
            Page = paging.Page, PageSize = paging.PageSize, TotalCount = total
        });
    }

    /// <summary>Get a conversation.</summary>
    [HttpGet("{conversationId:guid}")]
    public async Task<IActionResult> Get(Guid conversationId, CancellationToken ct)
    {
        var c = await _conversations.GetAsync(GetUserId(), conversationId, ct);
        if (c is null) return NotFound();
        var counts = await _conversations.GetMessageCountsAsync(new[] { c.Id }, ct);
        return Ok(new ConversationResponse(c.Id, c.Title, c.DatasetId, c.IsActive, counts.GetValueOrDefault(c.Id, 0), c.CreatedAt, c.UpdatedAt));
    }

    /// <summary>Update conversation metadata.</summary>
    [HttpPatch("{conversationId:guid}")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Update(Guid conversationId, [FromBody] UpdateConversationRequest request, CancellationToken ct)
    {
        await _conversations.UpdateAsync(GetUserId(), conversationId, request.Title, ct);
        return NoContent();
    }

    /// <summary>Delete (deactivate) a conversation.</summary>
    [HttpDelete("{conversationId:guid}")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    public async Task<IActionResult> Delete(Guid conversationId, CancellationToken ct)
    {
        await _conversations.DeleteAsync(GetUserId(), conversationId, ct);
        return NoContent();
    }

    /// <summary>Get messages in a conversation.</summary>
    [HttpGet("{conversationId:guid}/messages")]
    public async Task<IActionResult> Messages(Guid conversationId, [FromQuery] PaginationParams paging, CancellationToken ct)
    {
        var messages = await _conversations.GetMessagesAsync(GetUserId(), conversationId, paging.Page, paging.PageSize, ct);
        return Ok(messages.Select(m => new ChatMessageResponse(
            m.Id, m.Role.ToString(), m.Content,
            m.ToolCalls is not null ? JsonSerializer.Deserialize<JsonElement>(m.ToolCalls) : null,
            m.ToolResults is not null ? JsonSerializer.Deserialize<JsonElement>(m.ToolResults) : null,
            m.TokensUsed, m.CreatedAt)));
    }

    /// <summary>Send a message to a conversation.</summary>
    [HttpPost("{conversationId:guid}/messages")]
    [ProducesResponseType(typeof(ChatMessageResponse), StatusCodes.Status201Created)]
    public async Task<IActionResult> SendMessage(Guid conversationId, [FromBody] SendMessageRequest request, CancellationToken ct)
    {
        var message = await _conversations.SendMessageAsync(GetUserId(), conversationId, request.Content, ct);
        return Created("", new ChatMessageResponse(message.Id, message.Role.ToString(), message.Content, null, null, message.TokensUsed, message.CreatedAt));
    }

    /// <summary>Stream an assistant reply over Server-Sent Events (SSE).</summary>
    [HttpPost("{conversationId:guid}/messages/stream")]
    public async Task StreamMessage(Guid conversationId, [FromBody] SendMessageRequest request, CancellationToken ct)
    {
        Response.StatusCode = StatusCodes.Status200OK;
        Response.Headers.ContentType = "text/event-stream; charset=utf-8";
        Response.Headers.CacheControl = "no-cache";
        Response.Headers["X-Accel-Buffering"] = "no";

        await _conversations.StreamMessageAsync(
            GetUserId(),
            conversationId,
            request.Content,
            async dataJson =>
            {
                await Response.WriteAsync($"data: {dataJson}\n\n", ct);
                await Response.Body.FlushAsync(ct);
            },
            ct);
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);
}
