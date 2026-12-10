using System.Net;
using System.Text;
using System.Threading.RateLimiting;
using Amazon.S3;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.EntityFrameworkCore;
using Microsoft.IdentityModel.Tokens;
using Microsoft.OpenApi;                              // CHANGED (.NET 10): was Microsoft.OpenApi.Models
using Scalar.AspNetCore;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Common;
using TheAnalyst.API.Configuration;
using TheAnalyst.API.Data;
using TheAnalyst.API.Domain;
using TheAnalyst.API.Services;

var builder = WebApplication.CreateBuilder(args);

// ── Forwarded headers (app runs behind Nginx reverse proxy) ──
builder.Services.Configure<ForwardedHeadersOptions>(options =>
{
    options.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto | ForwardedHeaders.XForwardedHost;
    var proxy = builder.Configuration["ReverseProxy:TrustedIp"];
    if (!string.IsNullOrWhiteSpace(proxy))
    {
        options.KnownProxies.Add(IPAddress.Parse(proxy));
    }
    else if (builder.Configuration.GetValue<bool>("ReverseProxy:TrustDockerNetwork", true))
    {
        options.KnownIPNetworks.Clear();
        options.KnownProxies.Clear();
    }
});

// ── Database ──
builder.Services.AddOptions<DatabaseOptions>()
    .Bind(builder.Configuration.GetSection(DatabaseOptions.SectionName))
    .ValidateDataAnnotations()
    .ValidateOnStart();
builder.Services.AddOptions<BackgroundJobsOptions>()
    .Bind(builder.Configuration.GetSection(BackgroundJobsOptions.SectionName))
    .ValidateDataAnnotations()
    .ValidateOnStart();
builder.Services.AddOptions<ApiRateLimitingOptions>()
    .Bind(builder.Configuration.GetSection(ApiRateLimitingOptions.SectionName))
    .ValidateDataAnnotations()
    .ValidateOnStart();

var dbConnectionString = DatabaseOptions.ResolveConnectionString(builder.Configuration);
builder.Services.AddDbContext<AppDbContext>(options =>
    options.UseNpgsql(dbConnectionString, npgsql =>
        npgsql.EnableRetryOnFailure(
            maxRetryCount: 3,
            maxRetryDelay: TimeSpan.FromSeconds(10),
            errorCodesToAdd: null)));

// ── Identity ──
builder.Services.AddIdentity<ApplicationUser, IdentityRole<Guid>>(options =>
{
    options.Password.RequireDigit = true;
    options.Password.RequiredLength = 8;
    options.Password.RequireNonAlphanumeric = false;
    options.Password.RequireUppercase = true;
    options.Password.RequireLowercase = true;
    options.Lockout.MaxFailedAccessAttempts = 5;
    options.Lockout.DefaultLockoutTimeSpan = TimeSpan.FromMinutes(15);
})
.AddEntityFrameworkStores<AppDbContext>()
.AddDefaultTokenProviders();

// ── JWT Authentication ──
var jwtKey = !string.IsNullOrWhiteSpace(builder.Configuration["Jwt:SigningKey"])
    ? builder.Configuration["Jwt:SigningKey"]!
    : builder.Configuration["Jwt:Key"]
        ?? throw new InvalidOperationException("Jwt:SigningKey or Jwt:Key must be configured.");
var key = Encoding.UTF8.GetBytes(jwtKey);
if (key.Length < 32)
    throw new InvalidOperationException("Jwt signing key must contain at least 32 UTF-8 bytes.");

builder.Services.AddAuthentication(options =>
{
    options.DefaultAuthenticateScheme = JwtBearerDefaults.AuthenticationScheme;
    options.DefaultChallengeScheme = JwtBearerDefaults.AuthenticationScheme;
})
.AddJwtBearer(options =>
{
    options.TokenValidationParameters = new TokenValidationParameters
    {
        ValidateIssuer = true,
        ValidateAudience = true,
        ValidateLifetime = true,
        ValidateIssuerSigningKey = true,
        ValidIssuer = builder.Configuration["Jwt:Issuer"],
        ValidAudience = builder.Configuration["Jwt:Audience"],
        IssuerSigningKey = new SymmetricSecurityKey(key),
        ClockSkew = TimeSpan.FromMinutes(1)
    };
});

// ── CORS ──
builder.Services.AddCors(options =>
{
    options.AddDefaultPolicy(policy =>
    {
        var origins = builder.Configuration.GetSection("Cors:AllowedOrigins").Get<string[]>()
            ?? (builder.Environment.IsDevelopment()
                ? new[] { "http://localhost:3000", "http://localhost:5173" }
                : []);
        policy.WithOrigins(origins)
              .AllowAnyHeader()
              .AllowAnyMethod()
              .WithExposedHeaders("Content-Disposition");
    });
});

// ── Request size limits (from Storage:MaxUploadBytes, allows .csv and .xlsx) ──
var maxUploadBytes = builder.Configuration.GetValue<long>("Storage:MaxUploadBytes", 52_428_800);
builder.WebHost.ConfigureKestrel(options =>
{
    options.Limits.MaxRequestBodySize = maxUploadBytes + 64 * 1024;
});
builder.Services.Configure<Microsoft.AspNetCore.Http.Features.FormOptions>(options =>
{
    options.MultipartBodyLengthLimit = maxUploadBytes;
});

// ── Controllers & OpenAPI ──
builder.Services.AddControllers()
    .AddJsonOptions(o =>
    {
        o.JsonSerializerOptions.DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull;
        o.JsonSerializerOptions.PropertyNamingPolicy = System.Text.Json.JsonNamingPolicy.CamelCase;
    });

// CHANGED (.NET 10): Bearer (JWT) scheme so Scalar shows an Authentication panel
builder.Services.AddOpenApi(options =>
{
    options.AddDocumentTransformer((document, context, ct) =>
    {
        document.Components ??= new OpenApiComponents();
        document.Components.SecuritySchemes ??= new Dictionary<string, IOpenApiSecurityScheme>();
        document.Components.SecuritySchemes["Bearer"] = new OpenApiSecurityScheme
        {
            Type = SecuritySchemeType.Http,
            Scheme = "bearer",
            BearerFormat = "JWT",
            Description = "Paste the token from POST /api/v1/auth/login"
        };

        document.Security ??= new List<OpenApiSecurityRequirement>();
        document.Security.Add(new OpenApiSecurityRequirement
        {
            [new OpenApiSecuritySchemeReference("Bearer", document)] = new List<string>()
        });

        return Task.CompletedTask;
    });
});

// ── Storage (AWS S3 in production / MinIO or local fallback in dev) ──
var storageSection = builder.Configuration.GetSection(StorageOptions.SectionName);
var storageOptions = storageSection.Get<StorageOptions>() ?? new StorageOptions();
var storageBackend = (builder.Configuration["STORAGE_BACKEND"] ?? storageOptions.Backend ?? "s3").Trim().ToLowerInvariant();
if (builder.Environment.IsProduction() && storageBackend == "s3" && string.IsNullOrWhiteSpace(storageOptions.Bucket))
    throw new InvalidOperationException("Storage:Bucket (S3_BUCKET_NAME) must be configured in Production when STORAGE_BACKEND=s3.");

builder.Services.AddOptions<StorageOptions>()
    .Bind(storageSection)
    .PostConfigure(o => o.Backend = storageBackend)
    .ValidateDataAnnotations()
    .ValidateOnStart();

var serviceUrl = storageSection.GetValue<string>("ServiceUrl");
if (!string.IsNullOrEmpty(serviceUrl))
{
    // Local MinIO for development
    var s3Config = new AmazonS3Config
    {
        ServiceURL = serviceUrl,
        ForcePathStyle = true,
        Timeout = TimeSpan.FromSeconds(Math.Clamp(storageOptions.ConnectTimeoutSeconds, 2, 120)),
        MaxErrorRetry = Math.Clamp(storageOptions.MaxRetries, 0, 10)
    };
    var accessKey = storageSection.GetValue<string>("AccessKey") ?? "minioadmin";
    var secretKey = storageSection.GetValue<string>("SecretKey") ?? "minioadmin";
    builder.Services.AddSingleton<IAmazonS3>(new AmazonS3Client(accessKey, secretKey, s3Config));
}
else
{
    // AWS S3 — credentials come from the EC2 instance role (IMDSv2 / default chain)
    builder.Services.AddDefaultAWSOptions(builder.Configuration.GetAWSOptions());
    builder.Services.AddAWSService<IAmazonS3>();
}

// ── Application Services ──
builder.Services.AddScoped<ITokenService, TokenService>();
if (storageBackend == "s3" && !string.IsNullOrWhiteSpace(storageOptions.Bucket))
    builder.Services.AddScoped<IFileStorageService, S3FileStorageService>();
else
    builder.Services.AddScoped<IFileStorageService, LocalFileStorageService>();

builder.Services.AddScoped<IDatasetService, DatasetService>();
builder.Services.AddScoped<IProfilingService, ProfilingService>();
builder.Services.AddScoped<ICleaningService, CleaningService>();
builder.Services.AddScoped<IMetricsService, MetricsService>();
builder.Services.AddScoped<IReportService, ReportService>();
builder.Services.AddScoped<IConversationService, ConversationService>();
builder.Services.AddScoped<IAgentService, AgentService>();
builder.Services.AddScoped<IExperimentService, ExperimentService>();
builder.Services.AddScoped<IModelService, ModelService>();

builder.Services.AddSingleton<ExperimentBackgroundService>();
builder.Services.AddSingleton<IExperimentQueue>(sp => sp.GetRequiredService<ExperimentBackgroundService>());
builder.Services.AddHostedService(sp => sp.GetRequiredService<ExperimentBackgroundService>());

builder.Services.AddTransient<CorrelationIdDelegatingHandler>();

// ── Rate Limiting ──
var rateLimitSection = builder.Configuration.GetSection(ApiRateLimitingOptions.SectionName);
var rateLimitEnabled = rateLimitSection.GetValue<bool?>("Enabled") ?? true;
var ratePermitLimit = Math.Clamp(rateLimitSection.GetValue<int?>("PermitLimit") ?? 60, 5, 10000);
var rateWindowSeconds = Math.Clamp(rateLimitSection.GetValue<int?>("WindowSeconds") ?? 60, 1, 3600);
builder.Services.AddRateLimiter(options =>
{
    options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    options.AddPolicy("auth", httpContext =>
    {
        if (!rateLimitEnabled)
            return RateLimitPartition.GetNoLimiter("disabled");
        var clientIp = httpContext.Connection.RemoteIpAddress?.ToString() ?? "unknown";
        return RateLimitPartition.GetFixedWindowLimiter(clientIp, _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = ratePermitLimit,
            Window = TimeSpan.FromSeconds(rateWindowSeconds),
            QueueLimit = 0
        });
    });
});

// ── AI Service HTTP Client ──
var aiBaseUrl = builder.Configuration["AiService:BaseUrl"] ?? (builder.Environment.IsDevelopment() ? "http://localhost:8001" : "http://ai-service:8000");
var aiApiKey = !string.IsNullOrWhiteSpace(builder.Configuration["AiService:ApiKey"])
    ? builder.Configuration["AiService:ApiKey"]
    : builder.Configuration["INTERNAL_AI_SERVICE_KEY"];
if (builder.Environment.IsProduction() && string.IsNullOrWhiteSpace(aiApiKey))
    throw new InvalidOperationException("AiService:ApiKey (INTERNAL_AI_SERVICE_KEY) must be configured in Production.");

builder.Services.AddHttpClient<IAiServiceClient, AiServiceClient>(client =>
{
    client.BaseAddress = new Uri(aiBaseUrl);
    client.Timeout = TimeSpan.FromSeconds(
        builder.Configuration.GetValue<int>("AiService:TimeoutSeconds", 120));
    if (!string.IsNullOrEmpty(aiApiKey))
        client.DefaultRequestHeaders.Add("X-Internal-Key", aiApiKey);
}).AddHttpMessageHandler<CorrelationIdDelegatingHandler>();

// ── Health Checks ──
builder.Services.AddHealthChecks()
    .AddNpgSql(dbConnectionString,
        name: "postgresql", tags: new[] { "db", "ready" })
    .AddCheck<S3HealthCheck>("s3", tags: new[] { "storage", "ready" })
    .AddCheck<AiHealthCheck>("ai", tags: new[] { "ready" }, timeout: TimeSpan.FromSeconds(3));

var app = builder.Build();

// ── Auto-migrate in Development or when Database:AutoMigrate=true ──
if (app.Environment.IsDevelopment() ||
    app.Configuration.GetValue<bool>("Database:AutoMigrate"))
{
    var db = scope.ServiceProvider
        .GetRequiredService<AppDbContext>();

    db.Database.Migrate();
}
// ── Middleware Pipeline ──
app.UseForwardedHeaders();
app.UseMiddleware<CorrelationIdMiddleware>();
app.UseMiddleware<GlobalExceptionMiddleware>();

// API docs in Development, or in any environment when EnableApiDocs=true
if (app.Environment.IsDevelopment() || app.Configuration.GetValue<bool>("EnableApiDocs"))
{
    app.MapOpenApi();
    app.MapScalarApiReference();
    app.MapScalarApiReference("/swagger");
}

app.UseCors();
app.UseRateLimiter();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();

// ── Health endpoints ──
app.MapHealthChecks("/health", new Microsoft.AspNetCore.Diagnostics.HealthChecks.HealthCheckOptions
{
    Predicate = _ => false // liveness = always OK if process is up
});
app.MapHealthChecks("/health/live", new Microsoft.AspNetCore.Diagnostics.HealthChecks.HealthCheckOptions
{
    Predicate = _ => false
});
app.MapHealthChecks("/health/ready", new Microsoft.AspNetCore.Diagnostics.HealthChecks.HealthCheckOptions
{
    Predicate = check => check.Tags.Contains("ready")
});

app.Run();

// Make Program accessible for integration tests
public partial class Program { }
