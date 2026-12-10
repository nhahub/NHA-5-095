from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from agents.base import Agent
from agents.optimization.prompts import PLANNER_SYSTEM_PROMPT
from core.contracts.optimization import OptimizationModelProposal, OptimizationPlan
from core.contracts.schemas import ExecutionPlan
from services.optimization.validator import catalog_params, validate_optimization_plan
from services.tracking.tracing import NullTracer, Tracer, extract_usage, llm_callbacks

MAX_REPAIR_ATTEMPTS = 1


class _ProposalOut(BaseModel):
    model_id: str
    priority: int = Field(ge=1)
    search_space: dict[str, list[Any]]
    reason: str


class OptimizationPlannerOutput(BaseModel):
    """What the LLM is allowed to produce. Everything else is filled by Python."""
    models: list[_ProposalOut]
    rationale: str


class OptimizationPlanningError(ValueError):
    pass


class OptimizationPlanner(Agent):
    def __init__(self, llm: Any, *, tracer: Tracer | None = None, model_label: str | None = None, provider_label: str | None = None):
        if llm is None:
            raise ValueError("Optimization Planner requires an LLM.")
        self.llm, self.tracer = llm, tracer or NullTracer()
        self.model_label, self.provider_label = model_label, provider_label

    def run(self, *, baseline_plan: ExecutionPlan, eligible_models: list[str], evidence: dict[str, list[str]],
            optimization_catalog: dict, max_trainings: int, seed: int) -> OptimizationPlan:  # type: ignore[override]
        task = getattr(baseline_plan.task_context.task_type, "value", baseline_plan.task_context.task_type)
        by_id = {m.model_id: m for m in baseline_plan.models}
        payload = {
            "task_type": task, "primary_metric": baseline_plan.shared_configuration.evaluation.primary_metric,
            "training_budget_total": max_trainings,
            "eligible_models": [{
                "model_id": mid, "algorithm": by_id[mid].algorithm, "current_hyperparameters": by_id[mid].hyperparameters,
                "evidence": evidence.get(mid, []),
                "optimization_catalog": catalog_params(optimization_catalog, task, by_id[mid].algorithm),
            } for mid in eligible_models],
        }
        feedback: list[str] = []
        last_errors: list[str] = []
        for attempt in range(MAX_REPAIR_ATTEMPTS + 1):
            human = json.dumps(payload, ensure_ascii=False, default=str)
            if feedback:
                human += "\n\nYour previous proposal was rejected by validation. Fix ONLY these issues:\n" + "\n".join(f"- {e}" for e in feedback)
            with self.tracer.span("optimization_planning", kind="generation", metadata={"attempt": attempt + 1}) as span:
                structured = self.llm.with_structured_output(OptimizationPlannerOutput)
                raw = structured.invoke([("system", PLANNER_SYSTEM_PROMPT), ("human", human)], **llm_callbacks("optimization_planner"))
                span.update(model=self.model_label, provider=self.provider_label, usage=extract_usage(raw))
            out = raw if isinstance(raw, OptimizationPlannerOutput) else OptimizationPlannerOutput.model_validate(raw)
            try:
                plan = OptimizationPlan(
                    experiment_id=baseline_plan.experiment_id, baseline_plan_version=baseline_plan.plan_version,
                    dataset_hash=baseline_plan.dataset_hash, seed=seed, max_trainings=max_trainings,
                    models=[OptimizationModelProposal(**m.model_dump()) for m in out.models], rationale=out.rationale)
                errors = validate_optimization_plan(plan, baseline_plan, optimization_catalog,
                                                    budget_cap=max_trainings, eligible_models=eligible_models)
            except Exception as exc:  # pydantic contract violation
                plan, errors = None, [f"Contract violation: {exc}"]
            if not errors and plan is not None:
                return plan
            feedback, last_errors = errors, errors
        raise OptimizationPlanningError("OptimizationPlan failed validation: " + "; ".join(last_errors))
