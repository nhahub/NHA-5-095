using System.ComponentModel.DataAnnotations;
using Npgsql;

namespace TheAnalyst.API.Configuration;

/// <summary>
/// PostgreSQL connectivity and conservative connection-pooling configuration.
/// Supports either <c>ConnectionStrings:DefaultConnection</c> or flat <c>DB_*</c> variables.
/// </summary>
public sealed class DatabaseOptions
{
    public const string SectionName = "Database";

    public string Backend { get; set; } = "postgresql";
    public string? Host { get; set; }
    public int Port { get; set; } = 5432;
    public string Name { get; set; } = "pipemind";
    public string User { get; set; } = "pipemind_app";
    public string? Password { get; set; }
    public string SslMode { get; set; } = "VerifyFull";
    public string? SslRootCert { get; set; } = "/etc/ssl/rds/global-bundle.pem";

    /// <summary>Conservative per-process pool cap suited to db.t4g.micro.</summary>
    [Range(1, 100)]
    public int PoolSize { get; set; } = 15;

    [Range(1, 120)]
    public int ConnectTimeoutSeconds { get; set; } = 10;

    [Range(1, 600)]
    public int CommandTimeoutSeconds { get; set; } = 30;

    public bool AutoMigrate { get; set; }

    public static string ResolveConnectionString(IConfiguration config)
    {
        var host = FirstNonEmpty(config["DB_HOST"], config["Database:Host"]);
        if (!string.IsNullOrWhiteSpace(host))
        {
            var portStr = FirstNonEmpty(config["DB_PORT"], config["Database:Port"]);
            var port = int.TryParse(portStr, out var parsedPort) && parsedPort > 0 ? parsedPort : 5432;

            var dbName = FirstNonEmpty(config["DB_NAME"], config["Database:Name"]) ?? "pipemind";
            var user = FirstNonEmpty(config["DB_USER"], config["Database:User"]) ?? "pipemind_app";
            var password = FirstNonEmpty(config["DB_PASSWORD"], config["Database:Password"]) ?? string.Empty;
            var sslModeRaw = FirstNonEmpty(config["DB_SSLMODE"], config["Database:SslMode"]) ?? "VerifyFull";
            var rootCert = FirstNonEmpty(config["DB_SSLROOTCERT"], config["Database:SslRootCert"]);

            var poolSize = TryInt(config["DB_POOL_SIZE"], config.GetValue<int?>("Database:PoolSize"), 15);
            var connectTimeout = TryInt(config["DB_CONNECT_TIMEOUT"], config.GetValue<int?>("Database:ConnectTimeoutSeconds"), 10);
            var commandTimeout = TryInt(config["DB_COMMAND_TIMEOUT"], config.GetValue<int?>("Database:CommandTimeoutSeconds"), 30);

            if (!Enum.TryParse<SslMode>(sslModeRaw, ignoreCase: true, out var sslMode))
                throw new InvalidOperationException($"Invalid DB_SSLMODE value '{sslModeRaw}'.");

            var builder = new NpgsqlConnectionStringBuilder
            {
                Host = host.Trim(),
                Port = port,
                Database = dbName.Trim(),
                Username = user.Trim(),
                Password = password,
                SslMode = sslMode,
                MaxPoolSize = Math.Clamp(poolSize, 1, 100),
                MinPoolSize = 1,
                Timeout = Math.Clamp(connectTimeout, 1, 120),
                CommandTimeout = Math.Clamp(commandTimeout, 1, 600),
                Pooling = true
            };

            if (!string.IsNullOrWhiteSpace(rootCert) &&
                sslMode is Npgsql.SslMode.VerifyCA or Npgsql.SslMode.VerifyFull or Npgsql.SslMode.Require)
            {
                builder.RootCertificate = rootCert.Trim();
            }

            return builder.ConnectionString;
        }

        var connStr = config.GetConnectionString("DefaultConnection");
        if (string.IsNullOrWhiteSpace(connStr))
            throw new InvalidOperationException("Database connection string missing. Set ConnectionStrings:DefaultConnection or DB_HOST/DB_NAME/DB_USER/DB_PASSWORD.");

        // Ensure conservative pooling cap if caller omitted Max Pool Size on DefaultConnection.
        var existing = new NpgsqlConnectionStringBuilder(connStr);
        var overridePool = TryInt(config["DB_POOL_SIZE"], config.GetValue<int?>("Database:PoolSize"), 0);
        if (overridePool > 0)
            existing.MaxPoolSize = Math.Clamp(overridePool, 1, 100);
        return existing.ConnectionString;
    }

    private static string? FirstNonEmpty(params string?[] values) =>
        values.FirstOrDefault(v => !string.IsNullOrWhiteSpace(v));

    private static int TryInt(string? raw, int? fallback, int defaultVal)
    {
        if (int.TryParse(raw, out var parsed) && parsed > 0)
            return parsed;
        if (fallback is > 0)
            return fallback.Value;
        return defaultVal;
    }
}

/// <summary>Persistent PostgreSQL-backed background job worker settings.</summary>
public sealed class BackgroundJobsOptions
{
    public const string SectionName = "Jobs";

    public bool Enabled { get; set; } = true;

    [Range(1, 8)]
    public int WorkerCount { get; set; } = 1;

    [Range(1, 60)]
    public int PollIntervalSeconds { get; set; } = 2;

    [Range(0, 10)]
    public int MaxRetries { get; set; } = 2;

    [Range(30, 3600)]
    public int LeaseSeconds { get; set; } = 120;

    [Range(5, 300)]
    public int HeartbeatSeconds { get; set; } = 30;
}

/// <summary>Rate-limiting configuration.</summary>
public sealed class ApiRateLimitingOptions
{
    public const string SectionName = "RateLimiting";

    public bool Enabled { get; set; } = true;

    [Range(1, 10000)]
    public int PermitLimit { get; set; } = 60;

    [Range(1, 3600)]
    public int WindowSeconds { get; set; } = 60;
}
