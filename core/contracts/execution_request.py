from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from core.contracts.schemas import ModelPlan, StrictModel

ExecutionMode = Literal["baseline", "revision", "optimization"]


class ExecutionRequest(StrictModel):
    """Everything the Execution Agent may know. The mode is explicit, never inferred."""
    mode: ExecutionMode
    experiment_id: str
    plan_version: int = Field(ge=1)
    model: ModelPlan
    task_type: str
    target_column: str
    # Shared, read-only inputs already prepared by the Execution Agent.
    test_index_hash: str
    validation_index_hash: str
    primary_metric: str
    secondary_metrics: list[str] = Field(default_factory=list)
    # Where this model's artifacts go, relative to the experiment dir.
    relative_model_dir: str
    # optimization mode only
    candidate_id: str | None = None
    baseline_hyperparameters: dict[str, Any] | None = None
    allowed_override_keys: list[str] = Field(default_factory=list)
    # revision mode only: free-text context from the already-applied revision.
    revision_context: str | None = None

    @model_validator(mode="after")
    def _mode_fields(self):
        if self.mode == "optimization":
            if not (self.candidate_id and self.baseline_hyperparameters is not None and self.allowed_override_keys):
                raise ValueError("optimization requests require candidate_id, baseline_hyperparameters and allowed_override_keys.")
            changed = {
                k for k in set(self.model.hyperparameters) | set(self.baseline_hyperparameters)
                if self.model.hyperparameters.get(k) != self.baseline_hyperparameters.get(k)
            }
            if not changed <= set(self.allowed_override_keys):
                raise ValueError(f"Hyperparameters changed outside allowed_override_keys: {sorted(changed - set(self.allowed_override_keys))}")
        else:
            if self.candidate_id or self.allowed_override_keys:
                raise ValueError("candidate fields are only valid in optimization mode.")
        return self


class ExecutionToolOutcome(StrictModel):
    status: Literal["success", "failed"]
    failure_stage: Literal[
        "code_generation", "code_validation", "sandbox_execution",
        "artifact_collection", "infrastructure",
    ] | None = None
    error: str | None = None
    script: str | None = None
    repairs_used: int = 0
    steps_used: int = 0
    training_started: bool = False
    tool_calls: list[str] = Field(default_factory=list)
    logs: str = ""


class ModelExecution(StrictModel):
    """Outcome of ONE model/candidate training attempt (success xor failure)."""
    model_id: str
    candidate_id: str | None = None
    attempts: int = Field(ge=1, default=1)
    result: "ModelResult | None" = None
    failed: "FailedModel | None" = None
    artifacts: "list[Artifact]" = Field(default_factory=list)
    tool_runtime: ExecutionToolOutcome

    @model_validator(mode="after")
    def _xor(self):
        if (self.result is None) == (self.failed is None):
            raise ValueError("ModelExecution requires exactly one of result / failed.")
        return self


from core.contracts.schemas import Artifact, FailedModel, ModelResult  # noqa: E402
ModelExecution.model_rebuild()
