from __future__ import annotations

import json
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agents.base import Agent
from services.tracking.tracing import llm_callbacks
from core.contracts.schemas import (
    CriticFeedback,
    CriticRecommendation,
    CriticResult,
    BestModel,
    DatasetProfile,
    ExecutionPlan,
    ExecutionResult,
    OptimizationSuggestion,
    ModelPlanning,
    Phase1Output,
)


class CriticClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    materiality: Literal["central", "material", "minor"] = "material"
    verdict: Literal["supported", "partially_supported", "unsupported", "refuted", "undetermined"]
    confidence: float = Field(ge=0, le=1)
    evidence_note: str = ""


class CriticAssumption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    risk: Literal["low", "medium", "high"]


class CriticCounterargument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    argument: str
    strength: Literal["weak", "moderate", "strong"]
    basis: str
    status: Literal["unresolved", "addressed"] = "unresolved"




class OptimizationAssessment(BaseModel):
    """LLM output after deterministic validation; it cannot reject the experiment."""
    model_config = ConfigDict(extra="ignore")
    summary: str = Field(min_length=1)
    optimization_suggestions: list[OptimizationSuggestion] = Field(default_factory=list)


class CriticReviewRecommendation(CriticRecommendation):
    """Review-time recommendation. `blocking=True` means the experiment DESIGN is wrong and must be re-planned
    (leakage, wrong target/metric, invalid features/preprocessing, failed models). Quality improvements such as
    overfitting, underfitting or hyperparameter tuning are NOT blocking: the optimization stage handles them."""
    blocking: bool = True


# Recommendations a revision can never satisfy or that belong to the optimization stage:
#  hyperparameter tuning/regularization is the optimization stage's job
#  the shared data split (and hence cross-validation) is frozen for the whole experiment.
NON_BLOCKING_TARGETS = {"model_hyperparameters", "data_split"}


def _is_blocking(rec: CriticReviewRecommendation) -> bool:
    return rec.blocking and rec.target not in NON_BLOCKING_TARGETS


class CriticReview(BaseModel):
    """Private claim-level LLM review; it is reconciled to the two public verdicts."""
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["supported", "partially_supported", "unsupported", "refuted", "undetermined"]
    summary: str = Field(min_length=1)
    claims: list[CriticClaim] = Field(default_factory=list)
    assumptions: list[CriticAssumption] = Field(default_factory=list)
    counterarguments: list[CriticCounterargument] = Field(default_factory=list)
    evidence_assessment: str = ""
    strongest_case_for: list[str] = Field(default_factory=list)
    recommendations: list[CriticReviewRecommendation] = Field(default_factory=list)
    would_change_if: list[str] = Field(default_factory=list)
    optimization_suggestions: list[OptimizationSuggestion] = Field(default_factory=list)

    @field_validator("recommendations", mode="before")
    @classmethod
    def _accept_public_recommendations(cls, value):
        return [r.model_dump() if isinstance(r, CriticRecommendation) and not isinstance(r, CriticReviewRecommendation) else r
                for r in (value or [])]



_METRIC_BOUNDS = {
    "accuracy": (0.0, 1.0), "balanced_accuracy": (0.0, 1.0),
    "precision": (0.0, 1.0), "recall": (0.0, 1.0),
    "f1": (0.0, 1.0), "f1_macro": (0.0, 1.0),
    "f1_weighted": (0.0, 1.0), "roc_auc": (0.0, 1.0),
    "average_precision": (0.0, 1.0),
    "log_loss": (0.0, None), "rmse": (0.0, None),
    "mae": (0.0, None), "mse": (0.0, None),
    "r2": (None, 1.0), "silhouette": (-1.0, 1.0),
    "davies_bouldin": (0.0, None), "calinski_harabasz": (0.0, None),
}
_PERFECT_MAX = {"accuracy", "balanced_accuracy", "precision", "recall", "f1", "f1_macro", "f1_weighted", "roc_auc", "average_precision", "r2", "silhouette"}
_PERFECT_MIN = {"rmse", "mae", "mse", "log_loss", "davies_bouldin"}


SYSTEM_PROMPT = """You are PipeMind's Critic Agent and quality gate after deterministic rule validation.
Return a skeptical, evidence-grounded review of the experiment and a public decision that will be mapped to accept or revise.

Review:
- Whether the approved objective, task, target, features, preprocessing, metric, and frozen data split form a methodologically valid experiment.
- Whether execution evidence is internally consistent and at least one model produced usable results.
- Describe train-versus-validation generalization, overfitting, underfitting, and weak performance as PERFORMANCE findings, not design defects by themselves.
- Held-out test metrics are never supplied for acceptance or optimization selection and MUST NOT be requested or inferred.

Decision rules:
- The public ACCEPT/REVISE decision answers ONLY: is the experiment design methodologically valid and is there at least one usable model result?
- REVISE only for a concrete design/methodology defect: leakage, wrong target/task/metric, invalid or unknown features, incorrect preprocessing, invalid split construction, or contradictory/invalid execution evidence.
- Overfitting, underfitting, low scores, train-validation gaps, regularization, class weighting, and hyperparameter tuning are NOT revision blockers. Report them as performance findings and, where supported by the supplied catalog, propose optimization_suggestions.
- Mark blocking=true ONLY for a methodology/design defect that a new plan must fix. Mark performance and tuning recommendations blocking=false.
- If there is at least one usable model and no methodology-blocking recommendation, the experiment is supported for workflow purposes even if its performance is poor. Do not use unsupported/refuted labels merely to express poor model quality.
- A weak or overfit non-winning model does NOT invalidate an experiment when another model is usable.
- Never recommend cross-validation or a different data split: the shared split is frozen for the whole experiment and a revision cannot change it.
- Use verdict='supported' (or 'partially_supported' with only non-blocking recommendations) when at least one model is valid and usable even if it could be improved.
- Never confuse the best model's quality with the status of every model in the experiment.
- Do not invent evidence, metric values, business conclusions, or expected gains.
- Optimization suggestions must use only the supplied catalog, target existing model_ids, and propose catalog-listed values.
- Do not rewrite plans, train models, calculate metrics, or modify execution results.
- Return concise, actionable findings and recommendations.
"""


class CriticAgent(Agent):
    """Reviews one immutable execution plan/result pair and returns a typed CriticResult."""

    def __init__(self, llm=None, metrics_catalog: dict | None = None, optimization_catalog: dict | None = None, model_catalog: dict | None = None, preprocessing_catalog: dict | None = None):
        self.llm = llm
        self.metrics_catalog = metrics_catalog or {}
        self.optimization_catalog = optimization_catalog or {}
        self.model_catalog = model_catalog or {}
        self.preprocessing_catalog = preprocessing_catalog or {}

    def run(
        self,
        *,
        execution_plan: ExecutionPlan | dict,
        execution_result: ExecutionResult | dict,
        dataset_profile: DatasetProfile | dict | None = None,
        metrics_catalog: dict | None = None,
        optimization_catalog: dict | None = None,
        model_catalog: dict | None = None,
        preprocessing_catalog: dict | None = None,
        allow_optimization: bool = True,
        **context,
    ) -> CriticResult:
        plan = ExecutionPlan.model_validate(execution_plan)
        result = ExecutionResult.model_validate(execution_result)
        profile = DatasetProfile.model_validate(dataset_profile) if dataset_profile is not None else None

        if result.experiment_id != plan.experiment_id:
            raise ValueError("Critic received an ExecutionResult for a different experiment.")
        if result.plan_version != plan.plan_version:
            raise ValueError("Critic received an ExecutionResult for a different plan version.")
        if result.execution_plan != plan:
            raise ValueError("Critic received an ExecutionResult produced from a different ExecutionPlan.")

        directions = (metrics_catalog or self.metrics_catalog).get(
            plan.task_context.task_type, {}
        ).get("directions", {})
        primary_metric = plan.shared_configuration.evaluation.primary_metric
        best_model = self._best_model(result, primary_metric, directions)

        deterministic_recommendations = self._rule_checks(
            plan, result, profile, directions
        )
        catalog_recommendations = self._catalog_rule_checks(
            plan, profile, model_catalog or self.model_catalog,
            preprocessing_catalog or self.preprocessing_catalog,
        )
        deterministic_recommendations = self._merge_recommendations(
            deterministic_recommendations, catalog_recommendations
        )
        hard_revise = (
            self._has_critical_issue(plan, result, profile, directions)
            or bool(catalog_recommendations)
        )

        # Deterministic hard failures are not negotiable and do not need an LLM verdict.
        if hard_revise or not result.model_results:
            recommendations = deterministic_recommendations or [CriticRecommendation(
                target="models",
                requested_change="Resolve the execution failure and rerun the planned models.",
                reason=result.execution_error or "No model produced usable results.",
            )]
            return CriticResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                verdict="revise",
                feedback=CriticFeedback(
                    summary=(
                        "Deterministic validation found a critical experiment issue; revise before accepting."
                        if hard_revise else
                        "Execution produced no successful model results. This is an execution failure, not evidence that the experiment design is wrong."
                    ),
                    recommendations=recommendations,
                ),
                best_model=None,
            )

        if self.llm is None:
            raise RuntimeError("Critic LLM is not configured.")

        # Enforce the split boundary structurally: the LLM never receives held-out
        # metrics or diagnostics, even if an upstream producer accidentally adds them.
        safe_result = result.model_dump(mode="json")
        for model_data in safe_result.get("model_results", []):
            model_data["metrics"] = {}
            model_data["diagnostics"] = {}
        safe_best = best_model.model_dump(mode="json") if best_model else None
        if safe_best is not None:
            safe_best["metrics"] = {}
            safe_best["diagnostics"] = {}
        payload = {
            "objective": plan.task_context.objective,
            "task_type": plan.task_context.task_type,
            "target_column": plan.task_context.target_column,
            "plan": plan.model_dump(mode="json"),
            "execution_result": safe_result,
            "dataset_profile": profile.model_dump(mode="json") if profile else None,
            "deterministic_checks": [r.model_dump(mode="json") for r in deterministic_recommendations],
            "best_model_by_primary_metric": safe_best,
            "optimization_catalog": (optimization_catalog or self.optimization_catalog) if allow_optimization else {},
            "review_mode": "validation_and_optional_optimization" if allow_optimization else "validation_only",
        }
        structured_llm = self.llm.with_structured_output(CriticReview)
        response = structured_llm.invoke([
            ("system", SYSTEM_PROMPT),
            ("human", json.dumps(payload, ensure_ascii=False, default=str)),
        ], **llm_callbacks("critic_review"))
        review = response if isinstance(response, CriticReview) else CriticReview.model_validate(response)

        # Public contract remains exactly accept / revise. A partially supported or
        # inconclusive material review cannot silently pass the quality gate.
        review_recs = list(review.recommendations)
        blocking = [r for r in review_recs if _is_blocking(r)]
        # Critic is a design-validity gate, not a model-quality gate. Performance-only findings
        # are advisory and are routed to the deterministic Optimization Assessor.
        has_usable_model = best_model is not None and bool(result.model_results)
        accept = has_usable_model and not blocking
        verdict = "accept" if accept else "revise"
        to_public = lambda items: [CriticRecommendation.model_validate(r.model_dump(exclude={"blocking"})) for r in items]
        if verdict == "revise":
            recommendations = to_public(blocking or review_recs)
        else:
            recommendations = to_public(review_recs)          # advisory notes, kept for the report
        if verdict == "revise" and not recommendations:
            recommendations = [CriticRecommendation(
                target="evaluation",
                requested_change="Resolve the material issues identified by the Critic and rerun the experiment.",
                reason=review.summary,
            )]
        allowed_suggestions = self._validate_optimization_suggestions(
            review.optimization_suggestions if allow_optimization and verdict == "accept" else [],
            plan=plan,
            catalog=optimization_catalog or self.optimization_catalog,
        )
        return CriticResult(
            experiment_id=plan.experiment_id,
            plan_version=plan.plan_version,
            verdict=verdict,
            feedback=CriticFeedback(summary=review.summary.strip()[:1500], recommendations=recommendations),
            best_model=best_model if verdict == "accept" else None,
            optimization_suggestions=allowed_suggestions,
        )

    @staticmethod
    def _catalog_rule_checks(plan, profile, model_catalog, preprocessing_catalog):
        if profile is None or not model_catalog or not preprocessing_catalog:
            return []
        from services.validation.validator import validate_phase1

        phase1 = Phase1Output(models=[
            ModelPlanning(
                model_id=model.model_id, algorithm=model.algorithm,
                selected_features=model.selected_features,
                hyperparameters=model.hyperparameters, preprocessing=model.preprocessing,
                planning_rationale=model.planning_rationale,
            ) for model in plan.models
        ])
        validation = validate_phase1(
            phase1, columns={column.name for column in profile.columns},
            task_type=plan.task_context.task_type,
            target_column=plan.task_context.target_column,
            dataset_profile=profile, model_catalog=model_catalog,
            preprocessing_catalog=preprocessing_catalog,
        )
        recommendations = []
        for issue in validation.errors:
            code = issue.code.upper()
            target = (
                "features" if "FEATURE" in code or "TARGET" in code
                else "models" if "MODEL" in code
                else "preprocessing"
            )
            recommendations.append(CriticRecommendation(
                target=target, requested_change=issue.suggestion or issue.message,
                reason=f"Deterministic plan validation [{issue.code}] {issue.field}: {issue.message}",
            ))
        return recommendations

    @staticmethod
    def _validate_optimization_suggestions(suggestions, *, plan, catalog):
        task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
        task_catalog = catalog.get(task_type, {})
        model_by_id = {model.model_id: model for model in plan.models}
        accepted = []
        for suggestion in suggestions:
            model = model_by_id.get(suggestion.model_id)
            if model is None:
                continue
            model_catalog = task_catalog.get(model.algorithm, {}).get("hyperparameters", {})
            if not model_catalog:
                continue
            valid_space = {}
            for parameter, values in suggestion.search_space.items():
                allowed = model_catalog.get(parameter)
                if not allowed or not isinstance(values, list):
                    continue
                filtered = [value for value in values if value in allowed]
                if filtered:
                    valid_space[parameter] = filtered
            if valid_space:
                accepted.append(suggestion.model_copy(update={"search_space": valid_space}))
        return accepted

    @staticmethod
    def _recommendation_target(text: str) -> str:
        value = text.lower()
        if any(word in value for word in ("preprocess", "imput", "encod", "scal")):
            return "preprocessing"
        if any(word in value for word in ("feature", "leakage", "target column")):
            return "features"
        if any(word in value for word in ("hyperparameter", "tuning", "regularization")):
            return "model_hyperparameters"
        if any(word in value for word in ("split", "cross-validation", "cross validation", "fold")):
            return "data_split"
        if any(word in value for word in ("model", "algorithm", "baseline")):
            return "models"
        return "evaluation"

    @staticmethod
    def _best_model(result: ExecutionResult, metric: str, directions: dict) :
        if not result.model_results:
            return None
        direction = directions.get(metric)
        if direction not in {"maximize", "minimize"}:
            raise ValueError(f"No valid optimization direction configured for primary metric '{metric}'.")
        if any(metric not in item.validation_metrics for item in result.model_results):
            raise ValueError(f"Critic requires validation metric '{metric}' for every successful model; rerun with the updated split contract.")
        key = lambda item: item.validation_metrics[metric]
        selected = (max if direction == "maximize" else min)(result.model_results, key=key)
        return BestModel(
            model_id=selected.model_id,
            algorithm=selected.algorithm,
            model_name=selected.model_name,
            primary_metric=metric,
            primary_metric_value=selected.validation_metrics[metric],
        )

    @staticmethod
    def _rule_checks(
        plan: ExecutionPlan,
        result: ExecutionResult,
        profile: DatasetProfile | None,
        directions: dict,
    ) -> list[CriticRecommendation]:
        recommendations: list[CriticRecommendation] = []
        target = plan.task_context.target_column
        for model in plan.models:
            if target and target in model.selected_features:
                recommendations.append(CriticRecommendation(
                    target="features",
                    model_id=model.model_id,
                    requested_change=f"Remove target column '{target}' from selected_features.",
                    reason="The target column is included among model input features, causing direct target leakage.",
                ))

        if result.execution_status == "failed" or not result.model_results:
            recommendations.append(CriticRecommendation(
                target="models",
                requested_change="Resolve the execution failure and rerun the planned models.",
                reason=result.execution_error or "No successful model results are available to review.",
            ))

        # Partial execution is evidence, not an automatic failure. The LLM decides
        # whether the successful models are sufficient for the user's objective.
        for model in result.model_results:
            for metric_name, value in model.validation_metrics.items():
                lower, upper = _METRIC_BOUNDS.get(metric_name, (None, None))
                invalid = (not math.isfinite(value) or
                           (lower is not None and value < lower) or
                           (upper is not None and value > upper))
                if invalid:
                    recommendations.append(CriticRecommendation(
                        target="evaluation", model_id=model.model_id,
                        requested_change=f"Verify and correct the calculation of metric '{metric_name}'.",
                        reason=f"{model.model_name} reported an invalid {metric_name} value: {value}.",
                    ))
                elif ((metric_name in _PERFECT_MAX and directions.get(metric_name) == "maximize" and value >= 0.999)
                      or (metric_name in _PERFECT_MIN and directions.get(metric_name) == "minimize" and value <= 1e-12)):
                    recommendations.append(CriticRecommendation(
                        target="features", model_id=model.model_id,
                        requested_change="Investigate possible target leakage or duplicated information before accepting this score.",
                        reason=f"The reported {metric_name}={value:.4f} is suspiciously close to perfect.",
                    ))

        for model in result.model_results:
            for metric_name, std_value in model.metric_std.items():
                if std_value > 0.15:
                    recommendations.append(CriticRecommendation(
                        target="evaluation", model_id=model.model_id,
                        requested_change=f"Record and assess the high fold-to-fold variability in '{metric_name}' as a performance limitation; do not change the frozen split.",
                        reason=f"The reported standard deviation for {metric_name} is {std_value:.4f}.",
                    ))
            for metric_name, validation_value in model.validation_metrics.items():
                train_value = model.train_metrics.get(metric_name)
                if train_value is not None:
                    gap = abs(float(train_value) - float(validation_value))
                    bounded = metric_name in _METRIC_BOUNDS and _METRIC_BOUNDS[metric_name] == (0.0, 1.0)
                    threshold = 0.20 if bounded else max(0.25, abs(float(train_value)) * 0.5)
                    if gap > threshold:
                        recommendations.append(CriticRecommendation(
                            target="evaluation", model_id=model.model_id,
                            requested_change=f"Investigate the training-to-validation generalization gap for '{metric_name}'.",
                            reason=f"Training {metric_name}={train_value:.4f} versus validation {metric_name}={validation_value:.4f} (gap {gap:.4f}).",
                        ))

        if profile is not None:
            known_columns = {column.name for column in profile.columns}
            for model in plan.models:
                unknown = sorted(set(model.selected_features) - known_columns)
                if unknown:
                    recommendations.append(CriticRecommendation(
                        target="features",
                        model_id=model.model_id,
                        requested_change=f"Remove or correct unknown feature columns: {unknown}.",
                        reason="The selected feature names do not exist in the dataset profile.",
                    ))

        return CriticAgent._merge_recommendations([], recommendations)

    @staticmethod
    def _has_critical_issue(plan, result, profile, directions) -> bool:
        # Keep criticality derived from the same deterministic checks used in the dossier.
        checks = CriticAgent._rule_checks(plan, result, profile, directions)
        return any(
            item.target == "features"
            and ("target column" in item.reason.lower() or "unknown feature" in item.reason.lower()
                 or "unknown feature" in item.requested_change.lower())
            for item in checks
        ) or any(
            # The perfect-score recommendation is emitted with target="features" (possible leakage) while
            # invalid-metric ones use target="evaluation"; match on the reason so BOTH are critical.
            (item.target == "evaluation" and "invalid" in item.reason.lower())
            or "suspiciously close to perfect" in item.reason.lower()
            for item in checks
        )

    @staticmethod
    def _merge_recommendations(*groups) -> list[CriticRecommendation]:
        merged: list[CriticRecommendation] = []
        seen = set()
        for group in groups:
            for item in group:
                recommendation = item if isinstance(item, CriticRecommendation) else CriticRecommendation.model_validate(item)
                key = (recommendation.target, recommendation.model_id, recommendation.requested_change)
                if key not in seen:
                    seen.add(key)
                    merged.append(recommendation)
        return merged
