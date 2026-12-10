using System.Text.Json;

namespace TheAnalyst.API.Services;

internal static class ProfileSchema
{
    internal static Dictionary<string, string>? ReadTypes(JsonElement profile)
    {
        if (profile.TryGetProperty("columns", out var columns) && columns.ValueKind == JsonValueKind.Object)
        {
            return columns.EnumerateObject().ToDictionary(
                column => column.Name,
                column => column.Value.TryGetProperty("type", out var type) ? type.GetString() ?? "unknown" : "unknown");
        }

        return profile.TryGetProperty("dtypes", out var types)
            ? types.Deserialize<Dictionary<string, string>>()
            : null;
    }
}
