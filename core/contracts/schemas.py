
from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal
import math

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        use_enum_values=True,
    )



class TaskType(str, Enum):
    CLASSIFICATION = "classification"
    REGRESSION = "regression"
    CLUSTERING = "clustering"


class WorkflowStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_FOR_USER = "waiting_for_user"
    COMPLETED = "completed"
    FAILED = "failed"


class TargetSource(str, Enum):
    FROM_PROMPT = "from_prompt"
    ASSESSMENT_SUGGESTED = "assessment_suggested"



class ExcludedColumn(StrictModel):
    column: str
    reason: str


class AssessmentResult(StrictModel):
    objective: str
    task_type: TaskType
    target_column: str | None = None
    # Use a nullable enum type instead of anyOf($ref, null). Some OpenAI-compatible
    # providers reject that anyOf shape for response_format JSON schemas.
    target_source: Annotated[
        Literal["from_prompt", "assessment_suggested"] | None,
        WithJsonSchema({
            "type": ["string", "null"],
            "enum": ["from_prompt", "assessment_suggested", None],
        }),
    ] = None

    dataset_description_summary: str | None = None
    excluded_columns: list[ExcludedColumn] = Field(default_factory=list)

    clarification_needed: bool = False
    questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_assessment(self):
        if self.clarification_needed and not self.questions:
            raise ValueError(
                "Clarification requires at least one question."
            )

        if not self.clarification_needed and self.questions:
            raise ValueError(
                "Questions must be empty when clarification is not needed."
            )

        if self.task_type == TaskType.CLUSTERING:
            if self.target_column is not None or self.target_source is not None:
                raise ValueError(
                    "Clustering does not use a target column or target source."
                )

        elif not self.clarification_needed:
            if not self.target_column or not self.target_source:
                raise ValueError(
                    "Supervised assessment requires target_column and target_source."
                )

        if self.target_column is None and self.target_source is not None:
            raise ValueError(
                "target_source cannot be provided without target_column."
            )

        return self


class NumericalSummary(StrictModel):
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    min: float | None = None
    max: float | None = None
    q25: float | None = None
    q50: float | None = None
    q75: float | None = None


class CategoricalSummary(StrictModel):
    most_frequent: str | None = None
    frequency: int | None = None
    top_values: dict[str, int] = Field(default_factory=dict)


class ColumnProfile(StrictModel):
    name: str
    dtype: str

    semantic_type: Literal[
        "numerical",
        "categorical",
        "datetime",
        "text",
        "boolean",
        "other",
    ]

    missing_count: int = Field(default=0, ge=0)
    missing_percentage: float = Field(default=0, ge=0, le=100)

    unique_count: int = Field(default=0, ge=0)
    unique_percentage: float = Field(default=0, ge=0, le=100)

    numerical_summary: NumericalSummary | None = None
    categorical_summary: CategoricalSummary | None = None


class DatasetProfile(StrictModel):
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)

    memory_usage: int = Field(ge=0)
    file_format: str = "csv"
    # duplicate_rows_count is retained for backward compatibility and means
    # the number removed during initial cleaning.
    duplicate_rows_count: int = Field(default=0, ge=0)
    duplicate_rows_removed_count: int = Field(default=0, ge=0)
    remaining_duplicate_rows_count: int = Field(default=0, ge=0)
    all_null_rows_count: int = Field(default=0, ge=0)

    columns: list[ColumnProfile]


class TargetProfile(StrictModel):
    target_column: str
    task_type: TaskType

    missing_count: int = Field(default=0, ge=0)

    # Classification
    class_distribution: dict[str, int] | None = None
    class_imbalance_ratio: float | None = None

    # Regression
    skewness: float | None = None



class Clarification(StrictModel):
    question: str
    answer: str


class ClarificationHistory(StrictModel):
    assessment: list[Clarification] = Field(default_factory=list)
    planning: list[Clarification] = Field(default_factory=list)


class ApprovalRecord(StrictModel):
    item: str
    approved: bool
    value: Any = None
    feedback: str | None = None


class HumanInteractionState(StrictModel):
    target_confirmed: bool = False

    clarification_history: ClarificationHistory = Field(
        default_factory=ClarificationHistory
    )

    user_approvals: list[ApprovalRecord] = Field(default_factory=list)



class PreprocessingStep(StrictModel):
    operation: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ModelPlanningRationale(StrictModel):
    model_selection: str
    feature_selection: str
    preprocessing: str

    # Used when Planning changes hyperparameters during a revision.
    hyperparameter_selection: str | None = None


class ModelPlanning(StrictModel):
    model_id: str
    algorithm: str

    selected_features: list[str]

    # None means use Model Catalog defaults.
    # A dictionary means Planning explicitly selected hyperparameters.
    hyperparameters: dict[str, Any] | None = None

    # Each column has its own preprocessing operations.
    preprocessing: dict[str, list[PreprocessingStep]] = Field(
        default_factory=dict
    )

    planning_rationale: ModelPlanningRationale



class Phase1Output(StrictModel):
    models: list[ModelPlanning] = Field(default_factory=list)

    clarification_needed: bool = False
    questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_phase1_output(self):
        if self.clarification_needed and not self.questions:
            raise ValueError(
                "Planning clarification requires at least one question."
            )

        if not self.clarification_needed and self.questions:
            raise ValueError(
                "Questions must be empty when clarification is not needed."
            )

        if not self.clarification_needed and not self.models:
            raise ValueError(
                "At least one model is required when clarification is not needed."
            )

        return self

class DataSplitProposal(StrictModel):
    strategy: Literal[
        "stratified",
        "random",
        "kfold",
        "full_dataset",
    ]

    test_size: float | None = Field(
        default=None,
        gt=0,
        lt=1,
    )

    n_splits: int | None = Field(
        default=None,
        ge=2,
    )

    @model_validator(mode="after")
    def validate_split_parameters(self):
        if self.strategy in ("stratified", "random"):
            if self.test_size is None:
                raise ValueError(
                    f"{self.strategy} requires test_size."
                )
            if self.n_splits is not None:
                raise ValueError(
                    f"{self.strategy} does not use n_splits."
                )

        elif self.strategy == "kfold":
            if self.n_splits is None:
                raise ValueError("kfold requires n_splits.")
            if self.test_size is not None:
                raise ValueError("kfold does not use test_size.")

        elif self.strategy == "full_dataset":
            if self.test_size is not None or self.n_splits is not None:
                raise ValueError(
                    "full_dataset does not use test_size or n_splits."
                )

        return self


class DataSplitConfiguration(StrictModel):
    strategy: Literal[
        "stratified",
        "random",
        "kfold",
        "full_dataset",
    ]

    test_size: float | None = Field(
        default=None,
        gt=0,
        lt=1,
    )

    n_splits: int | None = Field(
        default=None,
        ge=2,
    )

    # Added by Python, not selected by the LLM.
    random_state: int | None = None

    @model_validator(mode="after")
    def validate_split_parameters(self):
        if self.strategy in ("stratified", "random"):
            if self.test_size is None:
                raise ValueError(
                    f"{self.strategy} requires test_size."
                )
            if self.n_splits is not None:
                raise ValueError(
                    f"{self.strategy} does not use n_splits."
                )
            if self.random_state is None:
                raise ValueError(
                    f"{self.strategy} requires random_state."
                )

        elif self.strategy == "kfold":
            if self.n_splits is None:
                raise ValueError("kfold requires n_splits.")
            if self.test_size is not None:
                raise ValueError("kfold does not use test_size.")
            if self.random_state is None:
                raise ValueError("kfold requires random_state.")

        elif self.strategy == "full_dataset":
            if (
                self.test_size is not None
                or self.n_splits is not None
                or self.random_state is not None
            ):
                raise ValueError(
                    "full_dataset does not use split parameters."
                )

        return self


class EvaluationConfiguration(StrictModel):
    primary_metric: str
    secondary_metrics: list[str] = Field(default_factory=list)


class Phase2SharedConfiguration(StrictModel):
    data_split: DataSplitProposal
    evaluation: EvaluationConfiguration


class SharedConfiguration(StrictModel):
    data_split: DataSplitConfiguration
    evaluation: EvaluationConfiguration


class SharedPlanningRationale(StrictModel):
    metric_selection: str
    data_split_selection: str


class Phase2Output(StrictModel):
    shared_configuration: Phase2SharedConfiguration
    planning_rationale: SharedPlanningRationale


class TaskContext(StrictModel):
    objective: str
    task_type: TaskType
    target_column: str | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.task_type == TaskType.CLUSTERING and self.target_column is not None:
            raise ValueError(
                "Clustering task context must not contain a target column."
            )

        if self.task_type != TaskType.CLUSTERING and not self.target_column:
            raise ValueError(
                "Classification and regression require a target column."
            )

        return self


class ModelPlan(StrictModel):
    model_id: str
    algorithm: str

    # Generated by Python, not selected by the Planning LLM.
    model_name: str

    selected_features: list[str]

    # Fully resolved hyperparameters, including Model Catalog defaults.
    hyperparameters: dict[str, Any] = Field(default_factory=dict)

    preprocessing: dict[str, list[PreprocessingStep]] = Field(
        default_factory=dict
    )

    planning_rationale: ModelPlanningRationale


class ExecutionPlan(StrictModel):
    experiment_id: str
    plan_version: int = Field(ge=1)

    dataset_hash: str

    task_context: TaskContext
    shared_configuration: SharedConfiguration

    shared_planning_rationale: SharedPlanningRationale

    models: list[ModelPlan] = Field(min_length=1)

class ModelResult(StrictModel):
    model_id: str
    algorithm: str
    model_name: str

    # Held-out test metrics: empty during development, populated only by final evaluation.
    metrics: dict[str, float]
    metric_std: dict[str, float] = Field(default_factory=dict)
    train_metrics: dict[str, float] = Field(default_factory=dict)
    validation_metrics: dict[str, float] = Field(default_factory=dict)
    diagnostics: dict[str, Any] = Field(default_factory=dict)

    # Pipeline fit time: preprocessing + estimator fitting only.
    training_time: float | None = Field(default=None, ge=0)
    test_index_hash: str | None = None
    validation_index_hash: str | None = None

    @model_validator(mode="after")
    def validate_metric_values(self):
        for field_name, values in (("metrics", self.metrics), ("metric_std", self.metric_std),
                                   ("train_metrics", self.train_metrics), ("validation_metrics", self.validation_metrics)):
            for name, value in values.items():
                if not math.isfinite(value):
                    raise ValueError(f"{field_name}.{name} must be finite.")
                if field_name == "metric_std" and value < 0:
                    raise ValueError(f"metric_std.{name} cannot be negative.")
        return self


class FailedModel(StrictModel):
    model_id: str
    algorithm: str
    model_name: str
    attempts: int = Field(default=1, ge=1)
    failure_stage: Literal[
        "pipeline_building",
        "code_generation",
        "code_validation",
        "sandbox_execution",
        "training",
        "evaluation",
        "artifact_collection",
        "infrastructure",
    ]
    error: str


class Artifact(StrictModel):
    name: str
    path: str
    artifact_type: Literal[
        "train_script",
        "trained_model",
        "model_config",
        "preprocessing_config",
        "model_results",
        "experiment_plan",
        "dataset_profile",
        "execution_result",
        "split_indices",
    ]

    # None for experiment-level artifacts.
    model_id: str | None = None
    model_name: str | None = None

    @model_validator(mode="after")
    def validate_artifact(self):
        from pathlib import PurePosixPath, PureWindowsPath
        if not self.name.strip() or not self.path.strip():
            raise ValueError("Artifact name and path must not be empty.")
        if PurePosixPath(self.path).is_absolute() or PureWindowsPath(self.path).is_absolute():
            raise ValueError("Artifact path must be relative to the experiment directory.")
        if ".." in PurePosixPath(self.path).parts or ".." in PureWindowsPath(self.path).parts:
            raise ValueError("Artifact path cannot escape the experiment directory.")
        if (self.model_id is None) != (self.model_name is None):
            raise ValueError("model_id and model_name must either both be set or both be None.")
        return self


class ExecutionResult(StrictModel):
    experiment_id: str
    plan_version: int = Field(ge=1)

    # Exact plan that was executed.
    execution_plan: ExecutionPlan

    execution_status: Literal[
        "completed",
        "partial",
        "failed",
    ]

    model_results: list[ModelResult] = Field(default_factory=list)
    failed_models: list[FailedModel] = Field(default_factory=list)

    artifacts: list[Artifact] = Field(default_factory=list)

    execution_error: str | None = None

    @model_validator(mode="after")
    def validate_execution_result(self):
        if self.experiment_id != self.execution_plan.experiment_id:
            raise ValueError("ExecutionResult experiment_id must match its execution_plan.")
        if self.plan_version != self.execution_plan.plan_version:
            raise ValueError("ExecutionResult plan_version must match its execution_plan.")

        planned = {model.model_id: model for model in self.execution_plan.models}
        successful_ids = [item.model_id for item in self.model_results]
        failed_ids = [item.model_id for item in self.failed_models]
        if len(successful_ids) != len(set(successful_ids)):
            raise ValueError("model_results contains duplicate model_id values.")
        if len(failed_ids) != len(set(failed_ids)):
            raise ValueError("failed_models contains duplicate model_id values.")
        if set(successful_ids) & set(failed_ids):
            raise ValueError("A model cannot appear in both model_results and failed_models.")

        recorded_ids = set(successful_ids) | set(failed_ids)
        unknown_ids = recorded_ids - set(planned)
        if unknown_ids:
            raise ValueError(f"Execution results contain model IDs absent from the plan: {sorted(unknown_ids)}")
        missing_ids = set(planned) - recorded_ids
        if missing_ids and not (self.execution_status == "failed" and self.execution_error):
            raise ValueError(f"Every planned model must have a final result; missing: {sorted(missing_ids)}")

        expected_metrics = {
            self.execution_plan.shared_configuration.evaluation.primary_metric,
            *self.execution_plan.shared_configuration.evaluation.secondary_metrics,
        }
        for result in self.model_results:
            if result.algorithm != planned[result.model_id].algorithm or result.model_name != planned[result.model_id].model_name:
                raise ValueError(f"Model identity mismatch for successful model '{result.model_id}'.")
            if result.metrics and set(result.metrics) != expected_metrics:
                raise ValueError(f"Held-out metrics for '{result.model_id}' must be empty before final evaluation or exactly match configured metrics: {sorted(expected_metrics)}.")
            if result.metric_std and set(result.metric_std) != expected_metrics:
                raise ValueError(f"metric_std for '{result.model_id}' must match configured metrics.")

        for failed in self.failed_models:
            model = planned[failed.model_id]
            if failed.algorithm != model.algorithm or failed.model_name != model.model_name:
                raise ValueError(f"Model identity mismatch for failed model '{failed.model_id}'.")

        seen_paths = set()
        for artifact in self.artifacts:
            if artifact.path in seen_paths:
                raise ValueError(f"Duplicate artifact path: {artifact.path}")
            seen_paths.add(artifact.path)
            if artifact.model_id is not None:
                model = planned.get(artifact.model_id)
                if model is None:
                    raise ValueError(f"Artifact references model absent from plan: {artifact.model_id}")
                if artifact.model_name != model.model_name:
                    raise ValueError(f"Artifact model_name mismatch for '{artifact.model_id}'.")

        has_successes = bool(self.model_results)
        has_failures = bool(self.failed_models)
        if self.execution_status == "completed":
            if not has_successes or has_failures or missing_ids:
                raise ValueError("Completed execution requires every planned model to succeed.")
            if self.execution_error:
                raise ValueError("Completed execution cannot contain execution_error.")
        elif self.execution_status == "partial":
            if not has_successes or not has_failures or missing_ids:
                raise ValueError("Partial execution requires recorded successes and failures for every planned model.")
            if self.execution_error:
                raise ValueError("Model-level failures belong in failed_models, not execution_error.")
        elif self.execution_status == "failed":
            if has_successes:
                raise ValueError("Failed execution cannot contain successful model results.")
            # Either every model failed individually, or a workflow-level error
            # stopped execution before model-level outcomes could be recorded.
            if not has_failures and not self.execution_error:
                raise ValueError("Failed execution requires failed_models or execution_error.")
            if self.execution_error and (has_failures or successful_ids):
                raise ValueError("execution_error is reserved for workflow-level failures before model outcomes are recorded.")
        return self



class CriticRecommendation(StrictModel):
    target: Literal[
        "models",
        "features",
        "preprocessing",
        "model_hyperparameters",
        "evaluation",
        "data_split",
    ]

    model_id: str | None = None

    requested_change: str
    reason: str


class CriticFeedback(StrictModel):
    summary: str
    recommendations: list[CriticRecommendation] = Field(
        default_factory=list
    )


class BestModel(StrictModel):
    model_id: str
    algorithm: str
    model_name: str

    primary_metric: str
    primary_metric_value: float


class OptimizationSuggestion(StrictModel):
    model_id: str
    strategy: Literal["hyperparameter_tuning"] = "hyperparameter_tuning"
    # Candidate values must be a subset of the supported Optimization Catalog.
    search_space: dict[str, list[Any]] = Field(default_factory=dict)
    reason: str


class CriticResult(StrictModel):
    experiment_id: str
    plan_version: int = Field(ge=1)

    verdict: Literal["accept", "revise"]

    feedback: CriticFeedback
    best_model: BestModel | None = None
    optimization_suggestions: list[OptimizationSuggestion] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_best_model(self):
        if self.verdict == "accept" and self.best_model is None:
            raise ValueError(
                "Critic must provide a best_model when accepting an execution."
            )

        return self


class ValidationIssue(StrictModel):
    code: str
    field: str
    message: str
    suggestion: str | None = None


class ValidationResult(StrictModel):
    stage: Literal[
        "phase1",
        "phase2",
        "execution_plan",
    ]

    is_valid: bool

    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_errors(self):
        if self.is_valid and self.errors:
            raise ValueError(
                "A valid result cannot contain validation errors."
            )

        if not self.is_valid and not self.errors:
            raise ValueError(
                "An invalid result must contain at least one error."
            )

        return self



class IdentityState(StrictModel):
    run_id: str

    experiment_id: str | None = None
    plan_version: int | None = None

    dataset_path: str | None = None
    dataset_hash: str | None = None


class WorkflowState(StrictModel):
    workflow_status: WorkflowStatus = WorkflowStatus.PENDING

    current_phase: str | None = None
    planning_stage: Literal["phase1", "phase2"] | None = None


class SharedContext(StrictModel):
    dataset_profile: DatasetProfile | None = None
    target_profile: TargetProfile | None = None
    task_context: TaskContext | None = None


class AgentOutputs(StrictModel):
    assessment_result: AssessmentResult | None = None

    phase1_output: Phase1Output | None = None
    phase2_output: Phase2Output | None = None

    execution_plan: ExecutionPlan | None = None
    execution_result: ExecutionResult | None = None

    critic_result: CriticResult | None = None


class ValidationState(StrictModel):
    validation_result: ValidationResult | None = None


class OrchestrationState(StrictModel):
    identity: IdentityState

    workflow: WorkflowState = Field(
        default_factory=WorkflowState
    )

    shared_context: SharedContext = Field(
        default_factory=SharedContext
    )

    agent_outputs: AgentOutputs = Field(
        default_factory=AgentOutputs
    )

    validation: ValidationState = Field(
        default_factory=ValidationState
    )

    human_interaction: HumanInteractionState = Field(
        default_factory=HumanInteractionState
    )
