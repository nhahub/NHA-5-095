using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Dtos;

namespace TheAnalyst.API.Controller;

[ApiController]
[Route("api/v1/users")]
[Authorize]
public class UsersController : ControllerBase
{
    private readonly UserManager<ApplicationUser> _userManager;

    public UsersController(UserManager<ApplicationUser> userManager) => _userManager = userManager;

    [HttpGet("me")]
    [ProducesResponseType(typeof(UserProfileResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> GetProfile()
    {
        var user = await _userManager.FindByIdAsync(GetUserId().ToString());
        if (user is null) return Unauthorized();
        return Ok(MapProfile(user));
    }

    [HttpPut("me")]
    [ProducesResponseType(typeof(UserProfileResponse), StatusCodes.Status200OK)]
    public async Task<IActionResult> UpdateProfile([FromBody] UpdateUserProfileRequest request)
    {
        var user = await _userManager.FindByIdAsync(GetUserId().ToString());
        if (user is null) return Unauthorized();

        user.DisplayName = request.DisplayName.Trim();
        if (request.Preferences is not null)
            user.PreferencesJson = JsonSerializer.Serialize(request.Preferences);
        user.UpdatedAt = DateTime.UtcNow;

        var res = await _userManager.UpdateAsync(user);
        if (!res.Succeeded)
            return BadRequest(new { message = "Failed to update profile.", errors = res.Errors.Select(e => e.Description) });

        return Ok(MapProfile(user));
    }

    [HttpGet("me/preferences")]
    public async Task<IActionResult> GetPreferences()
    {
        var user = await _userManager.FindByIdAsync(GetUserId().ToString());
        if (user is null) return Unauthorized();
        if (string.IsNullOrWhiteSpace(user.PreferencesJson))
            return Ok(new { });
        return Ok(JsonSerializer.Deserialize<JsonElement>(user.PreferencesJson));
    }

    [HttpPut("me/preferences")]
    public async Task<IActionResult> UpdatePreferences([FromBody] JsonElement preferences)
    {
        if (preferences.ValueKind != JsonValueKind.Object)
            return BadRequest(new { message = "Preferences must be a JSON object." });
        var user = await _userManager.FindByIdAsync(GetUserId().ToString());
        if (user is null) return Unauthorized();

        user.PreferencesJson = preferences.GetRawText();
        user.UpdatedAt = DateTime.UtcNow;
        var res = await _userManager.UpdateAsync(user);
        if (!res.Succeeded)
            return BadRequest(new { message = "Failed to save preferences." });

        return Ok(preferences);
    }

    private Guid GetUserId() =>
        Guid.Parse(User.FindFirstValue(ClaimTypes.NameIdentifier) ?? User.FindFirstValue("sub")!);

    private static UserProfileResponse MapProfile(ApplicationUser u) =>
        new(u.Id, u.Email!, u.DisplayName, u.CreatedAt, u.UpdatedAt,
            string.IsNullOrWhiteSpace(u.PreferencesJson) ? null : JsonSerializer.Deserialize<JsonElement>(u.PreferencesJson));
}
