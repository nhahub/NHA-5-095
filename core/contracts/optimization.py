from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import Field, model_validator

from core.contracts.schemas import Artifact, ModelResult, StrictModel


class OptimizationModelProposal(StrictModel):
    model_id: str
    priority: int = Field(ge=1)
    search_space: dict[str, list[Any]] = Field(min_length=1)
    reason: str = Field(min_length=1)


class OptimizationPlan(StrictModel):
    experiment_id: str
    baseline_plan_version: int = Field(ge=1)
    dataset_hash: str
    search_method: Literal["randomized"] = "randomized"
    seed: int
    # Global cap on extra trainings for the whole Experiment (not per model).
    max_trainings: int = Field(ge=0)
    models: list[OptimizationModelProposal] = Field(min_length=1)
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_models(self):
        ids = [m.model_id for m in self.models]
        if len(ids) != len(set(ids)):
            raise ValueError("OptimizationPlan lists the same model_id more than once.")
        return self


def config_hash(model_id: str, hyperparameters: dict[str, Any]) -> str:
    payload = json.dumps({"m": model_id, "h": hyperparameters}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class Candidate(StrictModel):
    candidate_id: str
    model_id: str
    hyperparameters: dict[str, Any]
    overrides: dict[str, Any] = Field(min_length=1)
    config_hash: str


class CandidateOutcome(StrictModel):
    candidate_id: str
    model_id: str
    status: Literal["success", "failed"]
    result: ModelResult | None = None
    failure_stage: str | None = None
    error: str | None = None
    training_started: bool = False
    artifacts: list[Artifact] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self):
        if self.status == "success" and self.result is None:
            raise ValueError("A successful candidate requires a ModelResult.")
        if self.status == "success":
            self.training_started = True
        if self.status == "failed" and not self.error:
            raise ValueError("A failed candidate requires an error.")
        return self


class ModelDecision(StrictModel):
    model_id: str
    selected: Literal["baseline", "candidate"]
    candidate_id: str | None = None
    metric: str
    baseline_value: float
    selected_value: float
    delta: float
    required_delta: float
    reason: str


class OptimizationOutcome(StrictModel):
    experiment_id: str
    baseline_plan_version: int
    round_id: str
    trainings_budget: int
    trainings_used: int
    candidate_attempts: int = 0
    infrastructure_failures: int = 0
    pre_training_failures: int = 0
    candidates: list[Candidate] = Field(default_factory=list)
    outcomes: list[CandidateOutcome] = Field(default_factory=list)
    decisions: list[ModelDecision] = Field(default_factory=list)
    # True when at least one candidate replaced its baseline model.
    improved: bool = False
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _budget_respected(self):
        if self.trainings_used > self.trainings_budget:
            raise ValueError("trainings_used exceeds the optimization budget.")
        if self.candidate_attempts != len(self.outcomes):
            raise ValueError("candidate_attempts must equal the number of recorded candidate outcomes.")
        actual_trainings = sum(1 for outcome in self.outcomes if outcome.training_started)
        if self.trainings_used != actual_trainings:
            raise ValueError("trainings_used must count only candidates whose sandbox training actually started.")
        infrastructure = sum(1 for outcome in self.outcomes if outcome.status == "failed"
                             and outcome.failure_stage == "infrastructure" and not outcome.training_started)
        pre_training = sum(1 for outcome in self.outcomes if outcome.status == "failed"
                           and outcome.failure_stage != "infrastructure" and not outcome.training_started)
        if self.infrastructure_failures != infrastructure or self.pre_training_failures != pre_training:
            raise ValueError("Optimization failure counters do not match candidate outcomes.")
        return self


class OptimizationAssessmentResult(StrictModel):
    should_optimize: bool
    reasons: list[str] = Field(default_factory=list)
    eligible_models: list[str] = Field(default_factory=list)
    evidence: dict[str, list[str]] = Field(default_factory=dict)


class PromotedModel(StrictModel):
    model_id: str
    model_name: str
    algorithm: str
    source: Literal["baseline", "candidate"]
    candidate_id: str | None = None
    hyperparameters: dict[str, Any]
    metrics: dict[str, float] 
    validation_metrics: dict[str, float] = Field(default_factory=dict)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[Artifact] = Field(default_factory=list)


class FinalResult(StrictModel):
    experiment_id: str
    plan_version: int
    source: Literal["baseline", "optimized"]
    primary_metric: str
    best_model_id: str
    best_model_name: str
    best_metric_value: float                     
    best_test_metric_value: float | None = None  
    critic_verdict: str | None = None
    critic_warning: str | None = None            
    models: list[PromotedModel]
