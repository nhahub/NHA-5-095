using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Application.Abstraction;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/capabilities")]
[Authorize]
public class CapabilitiesController : ControllerBase
{
    private readonly IAiServiceClient _ai;
    private readonly IConfiguration _config;
    private readonly ILogger<CapabilitiesController> _log;

    public CapabilitiesController(IAiServiceClient ai, IConfiguration config, ILogger<CapabilitiesController> log)
    {
        _ai = ai;
        _config = config;
        _log = log;
    }

    /// <summary>Discover supported PipeMind analytical, ML, and Copilot capabilities.</summary>
    [HttpGet]
    public async Task<IActionResult> Get(CancellationToken ct)
    {
        var maxUploadBytes = _config.GetValue<long>("Storage:MaxUploadBytes", 104_857_600);
        try
        {
            var raw = await _ai.GetCapabilitiesAsync(ct);
            using var doc = JsonDocument.Parse(raw);
            return Ok(new
            {
                gateway_version = "1.0.0",
                max_upload_bytes = maxUploadBytes,
                ai_service_reachable = true,
                service = doc.RootElement.Clone()
            });
        }
        catch (Exception ex)
        {
            _log.LogWarning(ex, "Could not fetch live Python capabilities; returning gateway fallback.");
            return Ok(new
            {
                gateway_version = "1.0.0",
                max_upload_bytes = maxUploadBytes,
                ai_service_reachable = false,
                service = new
                {
                    supported_file_formats = new[] { ".csv", ".xlsx", ".xls" },
                    limits = new { max_file_size_bytes = maxUploadBytes },
                    runtime_availability = new { automl_configured = false, e2b_configured = false, llm_configured = false, streaming_chat = false },
                    capabilities = Array.Empty<object>()
                }
            });
        }
    }
}
