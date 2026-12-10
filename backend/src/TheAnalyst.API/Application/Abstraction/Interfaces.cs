using TheAnalyst.API.Domain;

namespace TheAnalyst.API.Application.Abstraction;

public interface IFileStorageService
{
    Task<string> SaveFileAsync(Guid ownerId, Guid datasetId, Stream fileStream, string fileName, CancellationToken ct);
    Task<string> SaveObjectAsync(string prefix, Guid ownerId, Guid entityId, string fileName, Stream content, CancellationToken ct);
    Task<Stream> GetFileStreamAsync(string storageKey, CancellationToken ct);
    Task<bool> ExistsAsync(string storageKey, CancellationToken ct);
    Task DeleteFileAsync(string storageKey, CancellationToken ct);
    Task<string?> GetPresignedDownloadUrlAsync(string storageKey, string downloadFileName, TimeSpan? expiry, CancellationToken ct);
    string GetContentType(string fileName);
}

public interface ITokenService
{
    (string Token, DateTime ExpiresAt) CreateToken(ApplicationUser user);
    (string RawToken, string TokenHash, DateTime ExpiresAt) CreateRefreshToken();
    string HashRefreshToken(string rawToken);
}

public interface IAiServiceClient
{
    Task<bool> IsReadyAsync(CancellationToken ct);
    Task<string> GetCapabilitiesAsync(CancellationToken ct);
    Task<string> ProfileAsync(Stream file, string fileName, CancellationToken ct);
    Task<string> QualityAsync(Stream file, string fileName, CancellationToken ct);
    Task<string> PreviewAsync(Stream file, string fileName, int page, int pageSize, CancellationToken ct);
    Task<string> MetricsAsync(Stream file, string fileName, string requestJson, CancellationToken ct);
    Task<string> DistributionsAsync(Stream file, string fileName, string requestJson, CancellationToken ct);
    Task<string> RecommendationsAsync(Stream file, string fileName, CancellationToken ct);
    Task<string> AnomaliesAsync(Stream file, string fileName, string requestJson, CancellationToken ct);
    Task<string> ForecastAsync(Stream file, string fileName, string requestJson, CancellationToken ct);
    Task<string> CleaningPreviewAsync(Stream file, string fileName, string operationsJson, CancellationToken ct);
    Task<(byte[] FileBytes, string ResultJson)> CleaningExecuteAsync(Stream file, string fileName, string operationsJson, CancellationToken ct);
    Task<string> AnalyzeAsync(string contextJson, CancellationToken ct);
    Task<string> ChatAsync(string messagesJson, CancellationToken ct);
    Task<HttpResponseMessage> StreamChatAsync(string messagesJson, CancellationToken ct);
    Task<byte[]> RenderReportPdfAsync(string html, CancellationToken ct);
    Task<string> StartAutoMlAsync(Stream file, string fileName, string experimentId, string threadId, string objective, CancellationToken ct);
    Task<string> ResumeAutoMlAsync(string threadId, string requestJson, CancellationToken ct);
    Task<string> GetAutoMlStatusAsync(string threadId, CancellationToken ct);
    Task<string> GetAutoMlLogsAsync(string threadId, CancellationToken ct);
    Task<(byte[] Bytes, string ContentType, string FileName)> DownloadAutoMlArtifactAsync(string threadId, string artifactKind, CancellationToken ct);
    Task<string> PredictAutoMlAsync(string threadId, string requestJson, CancellationToken ct);
    Task<string> ValidateAutoMlArtifactAsync(string threadId, CancellationToken ct);
}

public interface IDatasetService
{
    Task<Dataset> UploadAsync(Guid ownerId, IFormFile file, string name, string? description, CancellationToken ct);
    Task<(List<Dataset> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct);
    Task<Dataset?> GetAsync(Guid ownerId, Guid id, CancellationToken ct);
    Task<Stream> DownloadAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<object?> GetPreviewAsync(Guid ownerId, Guid datasetId, int page, int pageSize, CancellationToken ct);
    Task<object?> GetSchemaAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<List<DatasetVersion>> GetVersionsAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<DatasetVersion?> GetVersionAsync(Guid ownerId, Guid datasetId, Guid versionId, CancellationToken ct);
    Task<List<ProcessingJob>> GetJobsAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<string> GetDistributionsAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct);
    Task<string> GetRecommendationsAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task SoftDeleteAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task ReprocessAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
}

public interface IProfilingService
{
    Task ProfileDatasetAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<object?> GetProfileAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<object?> GetQualityAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
}

public interface ICleaningService
{
    Task<CleaningPlan> CreatePlanAsync(Guid ownerId, Guid datasetId, string name, string? description, string operationsJson, CancellationToken ct);
    Task<List<CleaningPlan>> ListPlansAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<CleaningPlan?> GetPlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct);
    Task ApprovePlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct);
    Task RejectPlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct);
    Task ExecutePlanAsync(Guid ownerId, Guid datasetId, Guid planId, CancellationToken ct);
}

public interface IMetricsService
{
    Task<string> CalculateMetricsAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct, bool persist = true);
    Task<object?> GetMetricsAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<string> DetectAnomaliesAsync(Guid ownerId, Guid datasetId, string requestJson, CancellationToken ct);
    Task<object?> GetAnomaliesAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
    Task<string> AnalyzeAsync(Guid ownerId, Guid datasetId, string question, CancellationToken ct);
    Task<object?> GetInsightsAsync(Guid ownerId, Guid datasetId, CancellationToken ct);
}

public interface IReportService
{
    Task<AnalystReport> CreateReportAsync(Guid userId, Guid datasetId, string title, string? description, string format, string? metricsFilter, bool includeAnomalies, bool includeAiInsights, CancellationToken ct);
    Task<List<AnalystReport>> ListAllReportsAsync(Guid userId, CancellationToken ct);
    Task<List<AnalystReport>> ListReportsAsync(Guid userId, Guid datasetId, CancellationToken ct);
    Task<AnalystReport?> GetReportAsync(Guid userId, Guid reportId, CancellationToken ct);
    Task<(Stream Content, string ContentType, string FileName)> DownloadReportAsync(Guid userId, Guid reportId, CancellationToken ct);
    Task DeleteReportAsync(Guid userId, Guid reportId, CancellationToken ct);
}

public interface IConversationService
{
    Task<ChatConversation> CreateAsync(Guid userId, string title, Guid? datasetId, CancellationToken ct);
    Task<(List<ChatConversation> Items, int TotalCount)> ListAsync(Guid userId, int page, int pageSize, CancellationToken ct);
    Task<Dictionary<Guid, int>> GetMessageCountsAsync(IEnumerable<Guid> conversationIds, CancellationToken ct);
    Task<ChatConversation?> GetAsync(Guid userId, Guid conversationId, CancellationToken ct);
    Task UpdateAsync(Guid userId, Guid conversationId, string? title, CancellationToken ct);
    Task DeleteAsync(Guid userId, Guid conversationId, CancellationToken ct);
    Task<List<ChatMessage>> GetMessagesAsync(Guid userId, Guid conversationId, int page, int pageSize, CancellationToken ct);
    Task<ChatMessage> SendMessageAsync(Guid userId, Guid conversationId, string content, CancellationToken ct);
    Task<ChatMessage> StreamMessageAsync(Guid userId, Guid conversationId, string content, Func<string, Task> onSseEvent, CancellationToken ct);
}

public interface IAgentService
{
    Task<AgentRun> CreateRunAsync(Guid userId, Guid conversationId, string query, Guid? datasetId, CancellationToken ct);
    Task<AgentRun?> GetRunAsync(Guid userId, Guid runId, CancellationToken ct);
    Task<List<ToolExecution>> GetToolExecutionsAsync(Guid userId, Guid runId, CancellationToken ct);
}

public interface IExperimentService
{
    Task<Experiment> CreateAndEnqueueAsync(Guid ownerId, Guid datasetId, string name, string objective, CancellationToken ct);
    Task<(List<Experiment> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct);
    Task<Experiment?> GetAsync(Guid ownerId, Guid experimentId, CancellationToken ct);
    Task<Experiment> SubmitApprovalAsync(Guid ownerId, Guid experimentId, bool approved, string? correction, List<string>? answers, CancellationToken ct);
    Task<Experiment> EnqueueResumeAsync(Guid ownerId, Guid experimentId, object? decision, bool retryFailed, CancellationToken ct);
    Task<Experiment> CancelAsync(Guid ownerId, Guid experimentId, CancellationToken ct);
    Task<object?> GetLogsAsync(Guid ownerId, Guid experimentId, CancellationToken ct);
    Task<(byte[] Bytes, string ContentType, string FileName)> DownloadReportAsync(Guid ownerId, Guid experimentId, string artifactKind, CancellationToken ct);
}

public interface IModelService
{
    Task<(List<MlModel> Items, int TotalCount)> ListAsync(Guid ownerId, int page, int pageSize, CancellationToken ct);
    Task<MlModel?> GetAsync(Guid ownerId, Guid modelId, CancellationToken ct);
    Task<(byte[] Bytes, string ContentType, string FileName)> DownloadAsync(Guid ownerId, Guid modelId, CancellationToken ct);
    Task<object?> GetVersionsAsync(Guid ownerId, Guid modelId, CancellationToken ct);
    Task<string> PredictAsync(Guid ownerId, Guid modelId, string requestJson, CancellationToken ct);
    Task<string> ValidateAsync(Guid ownerId, Guid modelId, CancellationToken ct);
    Task<(byte[] Bytes, string ContentType, string FileName)> DownloadReportPdfAsync(Guid ownerId, Guid modelId, CancellationToken ct);
}
