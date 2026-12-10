from __future__ import annotations

import json
from pathlib import Path

from pydantic import Field

from core.contracts.schemas import CriticRecommendation, DatasetProfile, ExecutionPlan, ExecutionResult, StrictModel

REQUIRED_MODEL_FILES = ("model.pkl", "results.json", "train.py")


class RuleValidationReport(StrictModel):
    passed: bool
    hard_failures: list[str] = Field(default_factory=list)
    recommendations: list[CriticRecommendation] = Field(default_factory=list)
    has_successful_models: bool = False
    infrastructure_failure: bool = False
    checks_run: list[str] = Field(default_factory=list)


def validate_execution_result(*, plan: ExecutionPlan, result: ExecutionResult, profile: DatasetProfile | None,
                              metrics_catalog: dict, model_catalog: dict | None = None,
                              preprocessing_catalog: dict | None = None, experiment_dir: Path | None = None) -> RuleValidationReport:
    from agents.critic.agent import CriticAgent  # deterministic static checks only; no LLM is touched
    hard: list[str] = []
    checks = ["contract_consistency", "critic_rule_checks", "catalog_rule_checks"]
    if result.execution_plan != plan:
        hard.append("ExecutionResult was produced from a different ExecutionPlan.")
    directions = metrics_catalog.get(getattr(plan.task_context.task_type, "value", plan.task_context.task_type), {}).get("directions", {})
    recs = CriticAgent._rule_checks(plan, result, profile, directions)
    catalog_recs = CriticAgent._catalog_rule_checks(plan, profile, model_catalog or {}, preprocessing_catalog or {})
    recs = CriticAgent._merge_recommendations(recs, catalog_recs)
    if CriticAgent._has_critical_issue(plan, result, profile, directions):
        hard.append("Critical deterministic issue (target leakage, unknown feature, invalid or suspiciously perfect metric).")
    if catalog_recs:
        hard.append("Plan violates model/preprocessing catalog rules.")

    checks.append("shared_split")
    hashes = {m.test_index_hash for m in result.model_results}
    if len(hashes) > 1:
        hard.append(f"Models were evaluated on different test splits: {sorted(h or 'None' for h in hashes)}.")
    if None in hashes:
        hard.append("A model result does not report test_index_hash.")

    validation_hashes = {m.validation_index_hash for m in result.model_results}
    if len(validation_hashes) > 1:
        hard.append(f"Models were evaluated on different validation splits: {sorted(h or 'None' for h in validation_hashes)}.")
    if None in validation_hashes:
        hard.append("A model result does not report validation_index_hash; rerun with the train/validation/test contract.")
    expected_metrics = {plan.shared_configuration.evaluation.primary_metric,
                        *plan.shared_configuration.evaluation.secondary_metrics}
    for model in result.model_results:
        if model.metrics:
            hard.append(f"{model.model_id}: held-out test metrics must not be present during development; final test evaluation occurs after model selection.")
        if model.diagnostics:
            hard.append(f"{model.model_id}: held-out diagnostics must not be present during development.")
        if set(model.validation_metrics) != expected_metrics:
            hard.append(f"{model.model_id}: validation_metrics do not match the approved evaluation configuration.")
        if set(model.train_metrics) != expected_metrics:
            hard.append(f"{model.model_id}: train_metrics do not match the approved evaluation configuration.")

    if experiment_dir is not None:
        checks += ["artifacts_exist", "split_matches_saved_indices"]
        for artifact in result.artifacts:
            if artifact.artifact_type == "execution_result":
                continue  # written right after validation inputs are assembled
            if not (experiment_dir / artifact.path).is_file():
                hard.append(f"Artifact missing on disk: {artifact.path}")
        for m in result.model_results:
            have = {a.name for a in result.artifacts if a.model_id == m.model_id}
            missing = [f for f in REQUIRED_MODEL_FILES if f not in have]
            if missing:
                hard.append(f"{m.model_id}: missing artifact entries {missing}.")
        # Version integrity: after a selective revision, reused models must really belong to THIS plan version.
        checks += ["version_artifact_paths", "saved_config_matches_plan"]
        version_root = "" if plan.plan_version == 1 else f"versions/version_{plan.plan_version}/"
        planned = {m.model_id: m for m in plan.models}
        for artifact in result.artifacts:
            if artifact.model_id is not None and not artifact.path.replace("\\", "/").startswith(f"{version_root}models/{artifact.model_id}/"):
                hard.append(f"Artifact {artifact.path} is not stored under plan v{plan.plan_version}'s own model directory.")
        for m in result.model_results:
            config_art = next((a for a in result.artifacts if a.model_id == m.model_id and a.artifact_type == "model_config"), None)
            config_file = experiment_dir / config_art.path if config_art else None
            if config_file is None or not config_file.is_file():
                continue  # missing files are already reported above
            try:
                saved = json.loads(config_file.read_text(encoding="utf-8"))
            except ValueError:
                hard.append(f"{m.model_id}: model_config.json is unreadable.")
                continue
            expected = planned[m.model_id]
            if (saved.get("algorithm") != expected.algorithm or saved.get("selected_features") != expected.selected_features
                    or saved.get("hyperparameters") != expected.hyperparameters):
                hard.append(f"{m.model_id}: saved model_config.json does not match the plan (stale result from another plan version?).")
        split_file = experiment_dir / ("split_indices.json" if plan.plan_version == 1 else f"versions/version_{plan.plan_version}/split_indices.json")
        if split_file.is_file() and hashes:
            saved_split = json.loads(split_file.read_text(encoding="utf-8"))
            if hashes != {saved_split.get("test_index_hash")}:
                hard.append("Reported test_index_hash differs from the saved split_indices.json.")
            if validation_hashes != {saved_split.get("validation_index_hash")}:
                hard.append("Reported validation_index_hash differs from the saved split_indices.json.")

    infra = any(f.failure_stage == "infrastructure" for f in result.failed_models)
    return RuleValidationReport(passed=not hard and bool(result.model_results), hard_failures=hard, recommendations=recs,
                                has_successful_models=bool(result.model_results), infrastructure_failure=infra, checks_run=checks)
