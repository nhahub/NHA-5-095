from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable

from core.contracts.schemas import CriticRecommendation, ExecutionPlan, ExecutionResult, ModelPlan

# Fields of a ModelPlan that define how it is trained. `planning_rationale` is prose and is ignored.
MODEL_EXECUTABLE_FIELDS = ("algorithm", "model_name", "selected_features", "hyperparameters", "preprocessing")
# Critic targets that are never model-local: they describe shared experiment settings.
SHARED_TARGETS = frozenset({"evaluation", "data_split"})


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def _model_payload(model: ModelPlan) -> dict[str, Any]:
    dumped = model.model_dump(mode="json")
    return {name: dumped[name] for name in MODEL_EXECUTABLE_FIELDS}


def model_fingerprint(model: ModelPlan) -> str:
    """Hash of everything that influences training of one model (rationale text excluded)."""
    return hashlib.sha256(_canonical(_model_payload(model)).encode("utf-8")).hexdigest()


def _shared_payload(plan: ExecutionPlan) -> dict[str, Any]:
    return {
        "dataset_hash": plan.dataset_hash,
        "task_context": plan.task_context.model_dump(mode="json"),
        "data_split": plan.shared_configuration.data_split.model_dump(mode="json"),
        "evaluation": plan.shared_configuration.evaluation.model_dump(mode="json"),
    }


def plan_fingerprint(plan: ExecutionPlan) -> str:
    """Identity of a plan's executable content, independent of plan_version and rationale text."""
    body = {"shared": _shared_payload(plan), "models": {m.model_id: _model_payload(m) for m in plan.models}}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlanDiff:
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    modified: dict[str, tuple[str, ...]] = field(default_factory=dict)   # model_id -> changed field names
    unchanged: tuple[str, ...] = ()
    shared_changed: tuple[str, ...] = ()                                  # e.g. ("evaluation",)

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.modified or self.shared_changed)

    def to_dict(self) -> dict[str, Any]:
        return {"added": list(self.added), "removed": list(self.removed),
                "modified": {k: list(v) for k, v in self.modified.items()},
                "unchanged": list(self.unchanged), "shared_changed": list(self.shared_changed)}


def diff_plans(old: ExecutionPlan, new: ExecutionPlan) -> PlanDiff:
    """Model-by-model comparison of the executable content of two plans."""
    old_by_id, new_by_id = {m.model_id: m for m in old.models}, {m.model_id: m for m in new.models}
    added = tuple(m.model_id for m in new.models if m.model_id not in old_by_id)
    removed = tuple(m.model_id for m in old.models if m.model_id not in new_by_id)
    modified: dict[str, tuple[str, ...]] = {}
    unchanged: list[str] = []
    for model in new.models:
        previous = old_by_id.get(model.model_id)
        if previous is None:
            continue
        before, after = _model_payload(previous), _model_payload(model)
        fields = tuple(name for name in MODEL_EXECUTABLE_FIELDS if before[name] != after[name])
        if fields:
            modified[model.model_id] = fields
        else:
            unchanged.append(model.model_id)
    shared_before, shared_after = _shared_payload(old), _shared_payload(new)
    shared_changed = tuple(k for k in shared_after if shared_before[k] != shared_after[k])
    return PlanDiff(added=added, removed=removed, modified=modified, unchanged=tuple(unchanged), shared_changed=shared_changed)


@dataclass(frozen=True)
class RevisionScope:
    """Outcome of scope analysis. `rerun_ids` follows the order of the revised plan."""
    rerun_ids: tuple[str, ...]
    reuse_ids: tuple[str, ...]
    removed_ids: tuple[str, ...]
    rerun_all: bool
    reasons: dict[str, str]                 # model_id -> why it reruns
    diff: PlanDiff
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"rerun_ids": list(self.rerun_ids), "reuse_ids": list(self.reuse_ids), "removed_ids": list(self.removed_ids),
                "rerun_all": self.rerun_all, "reasons": dict(self.reasons), "diff": self.diff.to_dict(),
                "warnings": list(self.warnings)}


def _recommendation_scope(recommendations: Iterable[CriticRecommendation], new_ids: set[str]) -> tuple[bool, set[str], list[str]]:
    """Return (general, targeted_ids, warnings).

    * A recommendation without `model_id` is GENERAL (it cannot be attributed to one model).
    * A recommendation about a shared setting (evaluation / data_split) is general even with a model_id.
    * A recommendation naming a model that is not in the revised plan is ignored with a warning.
    """
    general, targeted, warnings = False, set(), []
    for rec in recommendations:
        if rec.target in SHARED_TARGETS or not rec.model_id:
            general = True
        elif rec.model_id in new_ids:
            targeted.add(rec.model_id)
        else:
            warnings.append(f"Critic recommendation targets '{rec.model_id}' ({rec.target}), which is not in the revised plan.")
    return general, targeted, warnings


def determine_scope(*, previous_result: ExecutionResult | None, revised_plan: ExecutionPlan,
                    recommendations: Iterable[CriticRecommendation] = (),
                    rerun_all_on_general_recommendations: bool = True,
                    allow_identical_plan: bool = False) -> RevisionScope:
    """Decide which models of `revised_plan` are affected.

    Always rerun: added models, models whose executable config changed, models that have no successful
    previous result, and models the Critic named explicitly (training code is LLM-generated, so a flagged
    model can legitimately improve without a config change). Rerun everything when the shared
    configuration changed, or (policy) when the Critic's recommendation was general and the plan changed.
    `allow_identical_plan` covers an execution-level retry after a Rule-Validation failure, where the plan
    may legitimately stay the same while the faulty run must be redone.
    """
    new_ids = [m.model_id for m in revised_plan.models]
    reasons: dict[str, str] = {}
    warnings: list[str] = []

    if previous_result is None:
        diff = PlanDiff(added=tuple(new_ids))
        return RevisionScope(rerun_ids=tuple(new_ids), reuse_ids=(), removed_ids=(), rerun_all=True,
                             reasons={i: "no previous result to reuse" for i in new_ids}, diff=diff)

    old_plan = previous_result.execution_plan
    diff = diff_plans(old_plan, revised_plan)
    successful = {m.model_id for m in previous_result.model_results}

    general, targeted, rec_warnings = _recommendation_scope(recommendations, set(new_ids))
    warnings.extend(rec_warnings)

    rerun_all, why_all = False, ""
    if diff.shared_changed:
        rerun_all, why_all = True, f"shared configuration changed ({', '.join(diff.shared_changed)}); previous results are not comparable"
    elif general and rerun_all_on_general_recommendations and (diff.has_changes or allow_identical_plan):
        rerun_all, why_all = True, "general Critic recommendation (not attributable to one model)"

    for model_id in new_ids:
        if rerun_all:
            reasons[model_id] = why_all
        elif model_id in diff.added:
            reasons[model_id] = "new model in the revised plan"
        elif model_id in diff.modified:
            reasons[model_id] = "configuration changed: " + ", ".join(diff.modified[model_id])
        elif model_id not in successful:
            reasons[model_id] = "no successful previous result"
        elif model_id in targeted:
            reasons[model_id] = "named by a Critic recommendation"
            if model_id in diff.unchanged:
                warnings.append(f"Critic flagged '{model_id}' but Planning left its configuration identical; it is retrained anyway.")

    rerun = tuple(i for i in new_ids if i in reasons)
    return RevisionScope(rerun_ids=rerun, reuse_ids=tuple(i for i in new_ids if i not in reasons), removed_ids=diff.removed,
                         rerun_all=rerun_all, reasons=reasons, diff=diff, warnings=tuple(warnings))


def reuse_blockers(*, previous_result: ExecutionResult, revised_plan: ExecutionPlan, model_id: str,
                   test_index_hash: str, validation_index_hash: str) -> str | None:
    """None when the previous result of `model_id` is valid for `revised_plan`, otherwise the reason it is not.

    Compares the configuration that actually PRODUCED the result (the plan embedded in the previous
    ExecutionResult) with the revised plan - a matching model_id alone is never enough.
    """
    old_plan = previous_result.execution_plan
    new_model = next((m for m in revised_plan.models if m.model_id == model_id), None)
    old_model = next((m for m in old_plan.models if m.model_id == model_id), None)
    result = next((m for m in previous_result.model_results if m.model_id == model_id), None)
    if new_model is None:
        return "model is not in the revised plan"
    if old_model is None or result is None:
        return "no successful previous result"
    if diff_plans(old_plan, revised_plan).shared_changed:
        return "shared configuration changed"
    if model_fingerprint(old_model) != model_fingerprint(new_model):
        return "model configuration differs from the one that produced the previous result"
    if result.test_index_hash != test_index_hash or result.validation_index_hash != validation_index_hash:
        return "previous result was produced on a different data split"
    return None
