from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from core.contracts.schemas import (
    Artifact, DatasetProfile, ExecutionPlan, ExecutionResult, FailedModel, ModelResult,
)
from services.execution.code_validator import PythonCodeValidator


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _normalize_metric_keys(values: dict[str, float], expected: set[str], prefixes: tuple[str, ...]) -> dict[str, float]:
    if set(values) == expected:
        return values
    normalized = {}
    for key, value in values.items():
        metric = next((key[len(prefix):] for prefix in prefixes if key.startswith(prefix)), key)
        if metric not in expected or metric in normalized:
            return values
        normalized[metric] = value
    return normalized


class AgenticExecutionRunner:
    """Coordinates LLM code generation, static validation, E2B execution and collection."""

    def __init__(self, *, code_generator, sandbox, output_dir: str | Path, code_validator=None):
        self.code_generator = code_generator
        self.sandbox = sandbox
        self.code_validator = code_validator or PythonCodeValidator()
        self.output_dir = Path(output_dir)

    def run(self, *, execution_plan: ExecutionPlan, dataframe: pd.DataFrame, dataset_profile: DatasetProfile, dataset_bytes: bytes | None = None) -> ExecutionResult:
        plan = execution_plan
        experiment_dir = self.output_dir / plan.experiment_id
        version_prefix = Path() if plan.plan_version == 1 else Path("versions") / f"version_{plan.plan_version}"
        version_dir = experiment_dir / version_prefix
        version_dir.mkdir(parents=True, exist_ok=True)
        _write_json(version_dir / "experiment_plan.json", plan.model_dump(mode="json"))
        _write_json(version_dir / "dataset_profile.json", dataset_profile.model_dump(mode="json"))

        artifacts = [
            Artifact(name="experiment_plan.json", path=str(version_prefix / "experiment_plan.json"), artifact_type="experiment_plan"),
            Artifact(name="dataset_profile.json", path=str(version_prefix / "dataset_profile.json"), artifact_type="dataset_profile"),
        ]
        task_type = plan.task_context.task_type.value if hasattr(plan.task_context.task_type, "value") else plan.task_context.task_type
        if task_type == "clustering":
            result = ExecutionResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                execution_plan=plan, execution_status="failed",
                execution_error="Clustering execution is not supported by the current E2B training adapter. Planning should not select clustering until an executor is added.",
                artifacts=[*artifacts, Artifact(name="execution_result.json", path=str(version_prefix / "execution_result.json"), artifact_type="execution_result")],
            )
            _write_json(version_dir / "execution_result.json", result.model_dump(mode="json"))
            return result
        if dataset_bytes is not None:
            actual_hash = hashlib.sha256(dataset_bytes).hexdigest()
            if actual_hash != plan.dataset_hash:
                raise ValueError("Original dataset bytes do not match ExecutionPlan.dataset_hash.")

        target = plan.task_context.target_column
        if not target or target not in dataframe.columns:
            raise ValueError(f"Target column '{target}' is missing from the dataset.")
        # `dataframe` is already the deduplicated/all-null-cleaned frame returned
        # by profile_dataset. Remove missing targets once, before creating the
        # shared split. The exact same frame is serialized for every model.
        clean_df = dataframe.dropna(subset=[target]).reset_index(drop=True)
        if clean_df.duplicated().any():
            raise ValueError("Execution input contains duplicate rows after initial dataset cleaning.")
        from services.execution.shared_inputs import build_development_payload, build_shared_inputs, persist_shared_inputs
        shared = build_shared_inputs(plan, clean_df)
        # Preserve the protected full split/data for a later final evaluator.
        persist_shared_inputs(shared, experiment_dir)
        development_dataset, development_split = build_development_payload(shared)
        split_payload = shared.split_payload
        test_index_hash = shared.test_index_hash
        validation_index_hash = shared.validation_index_hash
        _write_json(version_dir / "split_indices.json", split_payload)
        artifacts.append(Artifact(name="split_indices.json", path=str(version_prefix / "split_indices.json"), artifact_type="split_indices"))
        successes: list[ModelResult] = []
        failures: list[FailedModel] = []

        for model_plan in plan.models:
            model_dir = version_dir / "models" / model_plan.model_id
            model_dir.mkdir(parents=True, exist_ok=True)
            stage = "code_generation"
            try:
                model_config = {
                    "model_id": model_plan.model_id,
                    "algorithm": model_plan.algorithm,
                    "model_name": model_plan.model_name,
                    "selected_features": model_plan.selected_features,
                    "hyperparameters": model_plan.hyperparameters,
                    "target_column": plan.task_context.target_column,
                    "task_type": plan.task_context.task_type.value if hasattr(plan.task_context.task_type, "value") else plan.task_context.task_type,
                }
                preprocessing_config = {
                    column: [step.model_dump(mode="json") for step in steps]
                    for column, steps in model_plan.preprocessing.items()
                }
                execution_config = {
                    "data_split": plan.shared_configuration.data_split.model_dump(mode="json"),
                    "evaluation": plan.shared_configuration.evaluation.model_dump(mode="json"),
                    "test_index_hash": test_index_hash,
                    "validation_index_hash": validation_index_hash,
                }
                _write_json(model_dir / "model_config.json", model_config)
                _write_json(model_dir / "preprocessing_config.json", preprocessing_config)

                relative_model_dir = version_prefix / "models" / model_plan.model_id
                script_path = model_dir / "train.py"
                repair_feedback = None
                script = None
                stage = "code_generation"
                for generation_attempt in range(2):
                    script = self.code_generator.generate(
                        execution_plan=plan, model_plan=model_plan,
                        dataset_profile=dataset_profile, repair_feedback=repair_feedback,
                    )
                    script_path.write_text(script, encoding="utf-8")
                    stage = "code_validation"
                    try:
                        self.code_validator.validate_or_raise(script)
                        break
                    except Exception as validation_error:
                        if generation_attempt == 1:
                            raise
                        repair_feedback = (
                            "Repair the generated script. Static validation failed with: "
                            + str(validation_error) + ". Return a complete corrected script only."
                        )
                artifacts.append(Artifact(
                    name="train.py", path=str(relative_model_dir / "train.py"),
                    artifact_type="train_script", model_id=model_plan.model_id,
                    model_name=model_plan.model_name,
                ))

                input_files = {
                    "dataset.csv": development_dataset,
                    "model_config.json": json.dumps(model_config, ensure_ascii=False, indent=2),
                    "preprocessing_config.json": json.dumps(preprocessing_config, ensure_ascii=False, indent=2),
                    "execution_config.json": json.dumps(execution_config, ensure_ascii=False, indent=2),
                    "split_indices.json": json.dumps(development_split, ensure_ascii=False, indent=2),
                    "train.py": script,
                }
                stage = "sandbox_execution"
                for runtime_attempt in range(2):
                    try:
                        outputs = self.sandbox.execute(
                            files=input_files, entrypoint="train.py",
                            output_paths=["model.pkl", "results.json"],
                        )
                        if "model.pkl" not in outputs or "results.json" not in outputs:
                            raise ValueError("Sandbox did not return both model.pkl and results.json.")
                        stage = "artifact_collection"
                        result_payload = json.loads(outputs["results.json"].decode("utf-8"))
                        model_result = ModelResult.model_validate(result_payload)
                        if (
                            model_result.model_id != model_plan.model_id
                            or model_result.algorithm != model_plan.algorithm
                            or model_result.model_name != model_plan.model_name
                        ):
                            raise ValueError("Generated results.json contains model identity that differs from the approved plan.")
                        expected_metrics = {
                            plan.shared_configuration.evaluation.primary_metric,
                            *plan.shared_configuration.evaluation.secondary_metrics,
                        }
                        if model_result.metrics:
                            raise ValueError("Generated results.json must not contain held-out test metrics during development.")
                        normalized_train = _normalize_metric_keys(model_result.train_metrics, expected_metrics, ("train_",))
                        if set(normalized_train) != expected_metrics:
                            raise ValueError(f"Generated results.json train_metrics must exactly match {sorted(expected_metrics)}.")
                        if model_result.test_index_hash != test_index_hash:
                            raise ValueError("Generated results.json must report the exact approved test_index_hash.")
                        if model_result.validation_index_hash != validation_index_hash:
                            raise ValueError("Generated results.json must report the exact approved validation_index_hash.")
                        normalized_validation = _normalize_metric_keys(model_result.validation_metrics, expected_metrics, ("validation_", "val_"))
                        if set(normalized_validation) != expected_metrics:
                            raise ValueError(f"Generated results.json validation_metrics must exactly match {sorted(expected_metrics)}.")
                        if normalized_train != model_result.train_metrics or normalized_validation != model_result.validation_metrics:
                            model_result = model_result.model_copy(update={"train_metrics": normalized_train,
                                                                           "validation_metrics": normalized_validation})
                            result_payload = model_result.model_dump(mode="json")
                            outputs["results.json"] = json.dumps(result_payload, ensure_ascii=False, indent=2).encode("utf-8")
                        if model_result.diagnostics:
                            raise ValueError("Generated results.json must not contain held-out test diagnostics during development.")
                        break
                    except Exception as runtime_error:
                        message = str(runtime_error).lower()
                        infrastructure_error = any(token in message for token in (
                            "408", "424", "429", "500", "502", "503", "504", "rate limit", "sandbox channel",
                            "channel closed", "timeout", "timed out", "quota", "service unavailable",
                        ))
                        if infrastructure_error:
                            stage = "infrastructure"
                            raise
                        if runtime_attempt == 1:
                            raise
                        repair_feedback = (
                            "Repair the script after this execution/output-validation error: "
                            + str(runtime_error)
                            + ". Preserve the approved model, preprocessing, metrics and split. Return a complete script only."
                        )
                        script = self.code_generator.generate(
                            execution_plan=plan, model_plan=model_plan,
                            dataset_profile=dataset_profile, repair_feedback=repair_feedback,
                        )
                        self.code_validator.validate_or_raise(script)
                        script_path.write_text(script, encoding="utf-8")
                        input_files["train.py"] = script
                        stage = "sandbox_execution"

                (model_dir / "model.pkl").write_bytes(outputs["model.pkl"])
                (model_dir / "results.json").write_bytes(outputs["results.json"])
                _write_json(model_dir / "model_config.json", model_config)
                _write_json(model_dir / "preprocessing_config.json", preprocessing_config)
                successes.append(model_result)
                for filename, artifact_type in (
                    ("model.pkl", "trained_model"),
                    ("model_config.json", "model_config"),
                    ("preprocessing_config.json", "preprocessing_config"),
                    ("results.json", "model_results"),
                ):
                    artifacts.append(Artifact(
                        name=filename, path=str(relative_model_dir / filename),
                        artifact_type=artifact_type, model_id=model_plan.model_id,
                        model_name=model_plan.model_name,
                    ))
            except Exception as exc:
                from core.contracts.workflow_error import is_configuration_problem, is_infrastructure_problem
                error_text = f"{type(exc).__name__}: {exc}"
                if is_infrastructure_problem(error_text, exc) or is_configuration_problem(error_text, exc):
                    stage = "infrastructure"
                failures.append(FailedModel(
                    model_id=model_plan.model_id,
                    algorithm=model_plan.algorithm,
                    model_name=model_plan.model_name,
                    failure_stage=stage,
                    error=f"{type(exc).__name__}: {exc}",
                ))
                # Preserve generated/config files for diagnosis without claiming they are trained outputs.
                for filename, artifact_type in (("model_config.json", "model_config"), ("preprocessing_config.json", "preprocessing_config")):
                    path = model_dir / filename
                    if path.is_file() and not any(a.path == str(version_prefix / "models" / model_plan.model_id / filename) for a in artifacts):
                        artifacts.append(Artifact(
                            name=filename, path=str(version_prefix / "models" / model_plan.model_id / filename),
                            artifact_type=artifact_type, model_id=model_plan.model_id,
                            model_name=model_plan.model_name,
                        ))

        if successes and failures:
            status = "partial"
        elif successes:
            status = "completed"
        else:
            status = "failed"

        artifacts.append(Artifact(
            name="execution_result.json", path=str(version_prefix / "execution_result.json"), artifact_type="execution_result",
        ))
        result = ExecutionResult(
            experiment_id=plan.experiment_id,
            plan_version=plan.plan_version,
            execution_plan=plan,
            execution_status=status,
            model_results=successes,
            failed_models=failures,
            artifacts=artifacts,
        )
        _write_json(version_dir / "execution_result.json", result.model_dump(mode="json"))
        return result
