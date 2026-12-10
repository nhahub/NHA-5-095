using System.Net;
using System.Text.Json;

namespace TheAnalyst.API.Common;

public class GlobalExceptionMiddleware
{
    private readonly RequestDelegate _next;
    private readonly ILogger<GlobalExceptionMiddleware> _log;

    public GlobalExceptionMiddleware(RequestDelegate next, ILogger<GlobalExceptionMiddleware> log)
    {
        _next = next;
        _log = log;
    }

    public async Task InvokeAsync(HttpContext context)
    {
        try
        {
            await _next(context);
        }
        catch (Exception ex)
        {
            await HandleExceptionAsync(context, ex);
        }
    }

    private async Task HandleExceptionAsync(HttpContext context, Exception ex)
    {
        var (status, message) = ex switch
        {
            ArgumentException ae => (HttpStatusCode.BadRequest, ae.Message),
            KeyNotFoundException => (HttpStatusCode.NotFound, "The requested resource was not found."),
            InvalidOperationException ioe => (HttpStatusCode.Conflict, ioe.Message),
            UnauthorizedAccessException => (HttpStatusCode.Forbidden, "You do not have permission to access this resource."),
            FileNotFoundException => (HttpStatusCode.NotFound, "The requested file was not found."),
            HttpRequestException { StatusCode: HttpStatusCode.BadRequest } => (HttpStatusCode.BadRequest, "The analysis request is invalid."),
            HttpRequestException { StatusCode: HttpStatusCode.RequestEntityTooLarge } => (HttpStatusCode.RequestEntityTooLarge, "The dataset exceeds the processing limit."),
            HttpRequestException { StatusCode: HttpStatusCode.UnprocessableEntity } => (HttpStatusCode.UnprocessableEntity, "The dataset is not ready for the requested analysis. Check date format, monthly continuity, target values and available history."),
            HttpRequestException => (HttpStatusCode.BadGateway, "An upstream service is unavailable."),
            OperationCanceledException => (HttpStatusCode.RequestTimeout, "The request was cancelled."),
            _ => (HttpStatusCode.InternalServerError, "An unexpected error occurred.")
        };

        if (status == HttpStatusCode.InternalServerError)
            _log.LogError(ex, "Unhandled exception on {Method} {Path}", context.Request.Method, context.Request.Path);
        else
            _log.LogWarning("Handled exception ({Status}) on {Method} {Path}: {Message}", (int)status, context.Request.Method, context.Request.Path, ex.Message);

        context.Response.StatusCode = (int)status;
        context.Response.ContentType = "application/problem+json";

        var problem = new
        {
            type = $"https://httpstatuses.com/{(int)status}",
            title = status.ToString(),
            status = (int)status,
            detail = message,
            traceId = context.TraceIdentifier
        };

        await context.Response.WriteAsync(JsonSerializer.Serialize(problem));
    }
}
