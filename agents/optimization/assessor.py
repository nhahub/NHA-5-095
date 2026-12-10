from __future__ import annotations

import os

from core.contracts.optimization import OptimizationAssessmentResult
from core.contracts.schemas import CriticResult, ExecutionPlan, ExecutionResult
from services.optimization.validator import _key, catalog_params

# Operational thresholds, configurable per deployment; they trigger a bounded optimization
# assessment, never a Critic revision. They are not universal statistical cut-offs.
OVERFIT_GAP = float(os.getenv("OPTIMIZATION_OVERFIT_GAP", "0.15"))
OVERFIT_RELATIVE_GAP = float(os.getenv("OPTIMIZATION_OVERFIT_RELATIVE_GAP", "0.40"))


def _overfit_evidence(metric: str, direction: str | None, train: float | None, validation: float | None) -> str | None:
    if train is None or validation is None or direction not in ("maximize", "minimize"):
        return None
    if direction == "maximize":
        if (train - validation) > OVERFIT_GAP:
            return f"overfitting: train {metric}={train:.4f} vs validation {metric}={validation:.4f}"
        return None
    # minimize: compare the relative increase of the error from train to validation
    if validation > train and (validation - train) / max(abs(train), 1e-9) > OVERFIT_RELATIVE_GAP:
        return (f"overfitting: validation {metric}={validation:.4f} is "
                f"{(validation - train) / max(abs(train), 1e-9):.0%} worse than train {metric}={train:.4f}")
    return None


def _tunable(plan: ExecutionPlan, model_id: str, catalog: dict) -> list[str]:
    task = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
    model = next(m for m in plan.models if m.model_id == model_id)
    params = catalog_params(catalog, task, model.algorithm)
    return [p for p, values in params.items() if len({_key(v) for v in values}) >= 2]


def assess_optimization(*, plan: ExecutionPlan, result: ExecutionResult, critic_result: CriticResult,
                        optimization_catalog: dict, metrics_catalog: dict, budget: int, already_ran: bool) -> OptimizationAssessmentResult:
    if already_ran:
        return OptimizationAssessmentResult(should_optimize=False, reasons=["Optimization already ran for this experiment; no automatic repeat."])
    if budget < 1:
        return OptimizationAssessmentResult(should_optimize=False, reasons=["Optimization budget is 0."])
    if critic_result.verdict != "accept":
        return OptimizationAssessmentResult(should_optimize=False, reasons=["Baseline was not accepted by the Critic; resolve revision first."])

    task = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
    directions = metrics_catalog.get(task, {}).get("directions", {})
    primary = plan.shared_configuration.evaluation.primary_metric
    direction = directions.get(primary)
    suggestions = {s.model_id: s for s in critic_result.optimization_suggestions}
    evidence: dict[str, list[str]] = {}
    for r in result.model_results:
        tunable = _tunable(plan, r.model_id, optimization_catalog)
        if not tunable:
            continue
        found: list[str] = []
        train = r.train_metrics.get(primary)
        validation = r.validation_metrics.get(primary)
        overfit = _overfit_evidence(primary, direction, train, validation)
        if overfit:
            found.append(overfit)
        if r.model_id in suggestions:
            found.append(f"critic: {suggestions[r.model_id].reason}")
        # a critic suggestion alone is evidence only when it names a concrete, catalog-backed search space
        if found and (r.model_id in suggestions or any(f.startswith("overfitting") for f in found)):
            evidence[r.model_id] = found
    if not evidence:
        return OptimizationAssessmentResult(should_optimize=False, reasons=[
            "No model shows concrete evidence (overfitting or a Critic-identified, catalog-backed issue); tunable hyperparameters alone do not justify the cost."])
    return OptimizationAssessmentResult(should_optimize=True, eligible_models=sorted(evidence), evidence=evidence,
                                        reasons=[f"{len(evidence)} model(s) show actionable evidence."])
