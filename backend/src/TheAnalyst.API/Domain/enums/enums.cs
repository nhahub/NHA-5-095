namespace TheAnalyst.API.Domain.Enums;

public enum DatasetStatus
{
    Uploaded = 0,
    Profiling = 1,
    Ready = 2,
    Cleaning = 3,
    Analyzed = 4,
    Failed = 5,
    Deleted = 6
}

public enum ProcessingJobType
{
    Profiling = 0,
    Cleaning = 1,
    Analysis = 2,
    ReportGeneration = 3,
    AnomalyDetection = 4,
    MetricsCalculation = 5
}

public enum ProcessingJobStatus
{
    Pending = 0,
    Running = 1,
    Completed = 2,
    Failed = 3,
    Cancelled = 4
}

public enum CleaningPlanStatus
{
    Proposed = 0,
    Approved = 1,
    Rejected = 2,
    Executing = 3,
    Completed = 4,
    Failed = 5
}

public enum ReportStatus
{
    Pending = 0,
    Generating = 1,
    Completed = 2,
    Failed = 3
}

public enum ReportFormat
{
    Html = 0,
    Json = 1
}

public enum MessageRole
{
    User = 0,
    Assistant = 1,
    System = 2,
    Tool = 3
}

public enum AgentRunStatus
{
    Pending = 0,
    Running = 1,
    WaitingForTool = 2,
    Completed = 3,
    Failed = 4,
    Cancelled = 5
}

public enum ToolExecutionStatus
{
    Pending = 0,
    Running = 1,
    Completed = 2,
    Failed = 3,
    TimedOut = 4
}

public enum ExperimentStatus
{
    Pending = 0,
    Assessing = 1,
    AwaitingApproval = 2,
    Planning = 3,
    Executing = 4,
    Evaluating = 5,
    Completed = 6,
    Failed = 7,
    Cancelled = 8
}
