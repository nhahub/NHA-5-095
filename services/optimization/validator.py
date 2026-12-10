from __future__ import annotations

import json
from typing import Any

from core.contracts.optimization import OptimizationPlan
from core.contracts.schemas import ExecutionPlan


def _key(value: Any) -> str:
    """Type-aware comparison key: 5 == 5.0, but True != 1 and None/str are distinct."""
    if isinstance(value, bool):
        tag, val = "bool", value
    elif isinstance(value, (int, float)):
        tag, val = "num", float(value)
    elif value is None:
        tag, val = "none", None
    else:
        tag, val = type(value).__name__, value
    return json.dumps([tag, val], default=str)


def catalog_params(catalog: dict, task_type: str, algorithm: str) -> dict[str, list[Any]]:
    return (catalog.get(task_type, {}).get(algorithm, {}) or {}).get("hyperparameters", {}) or {}


def validate_optimization_plan(plan: OptimizationPlan, baseline: ExecutionPlan, catalog: dict, *,
                               budget_cap: int, eligible_models: list[str] | None = None) -> list[str]:
    """Pure-Python validation. Returns a list of error strings (empty == valid)."""
    errors: list[str] = []
    if plan.experiment_id != baseline.experiment_id:
        errors.append("experiment_id differs from the baseline ExecutionPlan.")
    if plan.baseline_plan_version != baseline.plan_version:
        errors.append("baseline_plan_version differs from the baseline ExecutionPlan.")
    if plan.dataset_hash != baseline.dataset_hash:
        errors.append("dataset_hash differs from the baseline ExecutionPlan.")
    if plan.max_trainings > budget_cap:
        errors.append(f"max_trainings={plan.max_trainings} exceeds the global budget cap {budget_cap}.")
    if plan.max_trainings < 1:
        errors.append("max_trainings must be at least 1.")

    task_type = getattr(baseline.task_context.task_type, "value", baseline.task_context.task_type)
    by_id = {m.model_id: m for m in baseline.models}
    for proposal in plan.models:
        model = by_id.get(proposal.model_id)
        if model is None:
            errors.append(f"{proposal.model_id}: model is not part of the baseline plan.")
            continue
        if eligible_models is not None and proposal.model_id not in eligible_models:
            errors.append(f"{proposal.model_id}: model was not assessed as eligible for optimization.")
        allowed = catalog_params(catalog, task_type, model.algorithm)
        if not allowed:
            errors.append(f"{proposal.model_id}: {model.algorithm} has no tunable hyperparameters in the Optimization Catalog.")
            continue
        distinct_alternative = False
        for param, values in proposal.search_space.items():
            if param not in allowed:
                errors.append(f"{proposal.model_id}.{param}: not in the Optimization Catalog for {model.algorithm}.")
                continue
            if not values:
                errors.append(f"{proposal.model_id}.{param}: empty candidate list.")
                continue
            keys = [_key(v) for v in values]
            if len(keys) != len(set(keys)):
                errors.append(f"{proposal.model_id}.{param}: duplicate candidate values.")
            allowed_keys = {_key(v) for v in allowed[param]}
            outside = [v for v in values if _key(v) not in allowed_keys]
            if outside:
                errors.append(f"{proposal.model_id}.{param}: values outside the catalog: {outside}; allowed: {allowed[param]}.")
            if any(_key(v) != _key(model.hyperparameters.get(param)) for v in values):
                distinct_alternative = True
        if not distinct_alternative:
            errors.append(f"{proposal.model_id}: search space contains nothing different from the baseline values.")
    return errors
