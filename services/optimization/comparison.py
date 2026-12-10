"""Baseline vs candidates: validity filtering, noise-aware thresholds, per-model selection."""
from __future__ import annotations

import math
from typing import Any

from core.contracts.optimization import (
    Candidate, CandidateOutcome, FinalResult, ModelDecision, OptimizationOutcome, PromotedModel,
)
from core.contracts.schemas import ExecutionResult, ModelResult

MIN_RELATIVE_GAIN = 0.005   # 0.5% of max(1, |baseline|): below this a "gain" is treated as noise
STD_FACTOR = 1.0            # gain must also exceed the reported metric_std when available


def _directions(metrics_catalog: dict, task_type: str) -> dict[str, str]:
    return metrics_catalog.get(task_type, {}).get("directions", {})


def signed_gain(metric: str, baseline: float, candidate: float, directions: dict[str, str]) -> float:
    return candidate - baseline if directions.get(metric, "maximize") == "maximize" else baseline - candidate


def required_gain(metric: str, base: ModelResult, cand: ModelResult) -> float:
    # Selection thresholds are derived from validation values, never held-out test scores.
    base_value = (base.validation_metrics or {}).get(metric)
    if base_value is None:
        raise ValueError(f"Baseline validation metric '{metric}' is required for optimization selection.")
    floor = MIN_RELATIVE_GAIN * max(1.0, abs(base_value))
    std = max(base.metric_std.get(metric, 0.0), cand.metric_std.get(metric, 0.0))
    return max(floor, STD_FACTOR * std)


def is_valid_candidate(outcome: CandidateOutcome, base: ModelResult, expected_metrics: set[str]) -> str | None:
    """Returns None if usable, else the reason it is excluded."""
    if outcome.status != "success" or outcome.result is None:
        return f"failed ({outcome.failure_stage}): {outcome.error}"
    r = outcome.result
    if not base.validation_metrics or not r.validation_metrics:
        return "validation metrics are missing; refusing to select candidates using test-set scores"
    if r.validation_index_hash != base.validation_index_hash:
        return "evaluated on a different validation split than the baseline"
    if set(r.validation_metrics) != expected_metrics:
        return "validation metrics do not match the plan"
    if r.metrics or r.diagnostics:
        return "held-out test metrics or diagnostics were exposed during optimization"
    if any(not math.isfinite(v) for v in r.validation_metrics.values()):
        return "non-finite validation metric"
    return None


def select_per_model(*, plan, baseline: ExecutionResult, outcomes: list[CandidateOutcome], candidates: list[Candidate],
                     metrics_catalog: dict) -> tuple[list[ModelDecision], list[str]]:
    task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
    directions = _directions(metrics_catalog, task_type)
    ev = plan.shared_configuration.evaluation
    primary, secondaries = ev.primary_metric, list(ev.secondary_metrics)
    expected = {primary, *secondaries}
    base_by_id = {m.model_id: m for m in baseline.model_results}
    outcome_by_id = {o.candidate_id: o for o in outcomes}
    decisions: list[ModelDecision] = []
    notes: list[str] = []

    for model_id in dict.fromkeys(c.model_id for c in candidates):
        base = base_by_id.get(model_id)
        if base is None:
            notes.append(f"{model_id}: no successful baseline result; candidates ignored.")
            continue
        best: tuple[float, float, CandidateOutcome, float] | None = None
        for cand in (c for c in candidates if c.model_id == model_id):
            out = outcome_by_id.get(cand.candidate_id)
            if out is None:
                notes.append(f"{cand.candidate_id}: no outcome recorded.")
                continue
            problem = is_valid_candidate(out, base, expected)
            if problem:
                notes.append(f"{cand.candidate_id} excluded: {problem}")
                continue
            r = out.result
            gain = signed_gain(primary, base.validation_metrics[primary], r.validation_metrics[primary], directions)
            need = required_gain(primary, base, r)
            if gain < need:
                notes.append(f"{cand.candidate_id}: primary gain {gain:+.4f} < required {need:.4f}; not an improvement.")
                continue
            vetoed = [s for s in secondaries
                      if signed_gain(s, base.validation_metrics[s], r.validation_metrics[s], directions) < -required_gain(s, base, r)]
            if vetoed:
                notes.append(f"{cand.candidate_id}: vetoed, secondary metric(s) degraded: {vetoed}.")
                continue
            sec = sum(signed_gain(s, base.validation_metrics[s], r.validation_metrics[s], directions) for s in secondaries)
            key = (gain, sec, out, need)
            # prefer larger primary gain; when gains are within the noise floor, prefer better secondary metrics
            if best is None or gain > best[0] + best[3] or (abs(gain - best[0]) <= best[3] and sec > best[1]):
                best = key
        if best is None:
            decisions.append(ModelDecision(model_id=model_id, selected="baseline", metric=primary,
                                           baseline_value=base.validation_metrics[primary], selected_value=base.validation_metrics[primary],
                                           delta=0.0, required_delta=0.0, reason="No valid candidate improved the baseline; baseline kept."))
        else:
            gain, _, out, need = best
            decisions.append(ModelDecision(model_id=model_id, selected="candidate", candidate_id=out.candidate_id, metric=primary,
                                           baseline_value=base.validation_metrics[primary], selected_value=out.result.validation_metrics[primary],
                                           delta=gain, required_delta=need,
                                           reason=f"{out.candidate_id} improved validation {primary} by {gain:.4f} (required {need:.4f}); final test metrics remain untouched for reporting."))
    return decisions, notes


def build_final_result(*, plan, baseline: ExecutionResult, outcome: OptimizationOutcome | None, metrics_catalog: dict) -> FinalResult:
    task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
    directions = _directions(metrics_catalog, task_type)
    primary = plan.shared_configuration.evaluation.primary_metric
    chosen = {d.model_id: d for d in (outcome.decisions if outcome else []) if d.selected == "candidate"}
    out_by_id = {o.candidate_id: o for o in (outcome.outcomes if outcome else [])}
    cand_by_id = {c.candidate_id: c for c in (outcome.candidates if outcome else [])}
    plan_by_id = {m.model_id: m for m in plan.models}
    promoted: list[PromotedModel] = []
    for res in baseline.model_results:
        d = chosen.get(res.model_id)
        if d is not None:
            o, c = out_by_id[d.candidate_id], cand_by_id[d.candidate_id]
            promoted.append(PromotedModel(model_id=res.model_id, model_name=res.model_name, algorithm=res.algorithm,
                                          source="candidate", candidate_id=d.candidate_id, hyperparameters=c.hyperparameters,
                                          metrics={}, validation_metrics=o.result.validation_metrics,
                                          diagnostics=o.result.diagnostics, artifacts=o.artifacts))
        else:
            promoted.append(PromotedModel(model_id=res.model_id, model_name=res.model_name, algorithm=res.algorithm,
                                          source="baseline", hyperparameters=plan_by_id[res.model_id].hyperparameters,
                                          metrics={}, validation_metrics=res.validation_metrics,
                                          diagnostics={},
                                          artifacts=[a for a in baseline.artifacts if a.model_id == res.model_id]))
    if not promoted:
        raise ValueError("Cannot build a FinalResult without any successful model.")
    maximize = directions.get(primary, "maximize") == "maximize"
    if any(primary not in m.validation_metrics for m in promoted):
        raise ValueError(f"Cannot select the final model without validation metric '{primary}' for every successful model.")
    # The best model is selected on validation; its test metric is reported only after selection.
    best = (max if maximize else min)(promoted, key=lambda m: m.validation_metrics[primary])
    return FinalResult(experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                       source="optimized" if chosen else "baseline", primary_metric=primary, best_model_id=best.model_id,
                       best_model_name=best.model_name, best_metric_value=best.validation_metrics[primary], models=promoted)


def executions_to_outcomes(candidates: list[Candidate], executions) -> list[CandidateOutcome]:
    """ModelExecution -> CandidateOutcome, strictly one per candidate, in candidate order."""
    by_cand = {e.candidate_id: e for e in executions}
    outcomes = []
    for c in candidates:
        e = by_cand.get(c.candidate_id)
        if e is None:
            continue  # never trained (e.g. cut by an earlier fatal error) -> consumes no budget
        if e.result is not None:
            outcomes.append(CandidateOutcome(candidate_id=c.candidate_id, model_id=c.model_id, status="success",
                                             result=e.result, training_started=True, artifacts=e.artifacts))
        else:
            outcomes.append(CandidateOutcome(candidate_id=c.candidate_id, model_id=c.model_id, status="failed",
                                             failure_stage=e.failed.failure_stage, error=e.failed.error,
                                             training_started=e.tool_runtime.training_started, artifacts=e.artifacts))
    return outcomes


def build_outcome(*, plan, round_id: str, budget: int, candidates: list[Candidate], executions,
                  baseline: ExecutionResult, metrics_catalog: dict) -> OptimizationOutcome:
    outcomes = executions_to_outcomes(candidates, executions)
    decisions, notes = select_per_model(plan=plan, baseline=baseline, outcomes=outcomes, candidates=candidates,
                                        metrics_catalog=metrics_catalog)
    return OptimizationOutcome(
        experiment_id=plan.experiment_id, baseline_plan_version=plan.plan_version, round_id=round_id,
        trainings_budget=budget,
        trainings_used=sum(1 for item in outcomes if item.training_started),
        candidate_attempts=len(outcomes),
        infrastructure_failures=sum(1 for item in outcomes if item.status == "failed" and item.failure_stage == "infrastructure" and not item.training_started),
        pre_training_failures=sum(1 for item in outcomes if item.status == "failed" and item.failure_stage != "infrastructure" and not item.training_started),
        candidates=candidates, outcomes=outcomes,
        decisions=decisions, improved=any(d.selected == "candidate" for d in decisions), notes=notes)
