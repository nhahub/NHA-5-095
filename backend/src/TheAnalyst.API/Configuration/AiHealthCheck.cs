using Microsoft.Extensions.Diagnostics.HealthChecks;
using TheAnalyst.API.Application.Abstraction;

namespace TheAnalyst.API.Configuration;

public sealed class AiHealthCheck(IAiServiceClient ai) : IHealthCheck
{
    public async Task<HealthCheckResult> CheckHealthAsync(
        HealthCheckContext context, CancellationToken cancellationToken = default)
    {
        return await ai.IsReadyAsync(cancellationToken)
            ? HealthCheckResult.Healthy()
            : HealthCheckResult.Unhealthy("The AI service rejected its readiness check.");
    }
}
