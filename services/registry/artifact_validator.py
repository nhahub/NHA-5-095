from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from services.execution.sandbox_preflight import compare_versions, local_versions
from services.validation.input_validator import ensure_within_directory


@dataclass(frozen=True)
class ArtifactValidationResult:
    valid: bool
    artifact_dir: Path
    model_id: str | None = None
    algorithm: str | None = None
    task_type: str | None = None
    expected_features: tuple[str, ...] = ()
    target_column: str | None = None
    predictions: list[Any] = field(default_factory=list)
    probabilities_shape: tuple[int, ...] | None = None
    version_errors: list[str] = field(default_factory=list)
    version_warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _sample_value_for_column(col: str, pre_steps: list[dict[str, Any]]) -> Any:
    """Construct a valid representative sample value compatible with column preprocessing."""
    for step in pre_steps:
        if step.get("operation") == "encoding":
            params = step.get("parameters") or {}
            cats = params.get("categories")
            if isinstance(cats, list) and cats and isinstance(cats[0], list) and cats[0]:
                return cats[0][0]
            return "sample_category"
    return 1.0


def build_sample_dataframe(
    *,
    selected_features: list[str],
    preprocessing_config: dict[str, list[dict[str, Any]]] | None = None,
    n_rows: int = 3,
) -> pd.DataFrame:
    """Build a valid synthetic DataFrame matching the exported pipeline's expected features."""
    pre = preprocessing_config or {}
    data: dict[str, list[Any]] = {}
    for col in selected_features:
        val = _sample_value_for_column(col, pre.get(col, []))
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            data[col] = [float(val) + i * 0.5 for i in range(n_rows)]
        else:
            data[col] = [val for _ in range(n_rows)]
    return pd.DataFrame(data)


def validate_exported_artifact(
    artifact_dir: str | Path,
    *,
    sample_df: pd.DataFrame | None = None,
    allowed_root: str | Path | None = None,
) -> ArtifactValidationResult:
    """Load an exported final_model directory, verify metadata, versions, features, and inference."""
    root = Path(artifact_dir).resolve()
    if allowed_root is not None:
        ensure_within_directory(root, Path(allowed_root), "artifact_dir")
    if not root.is_dir():
        return ArtifactValidationResult(False, root, errors=[f"Artifact directory does not exist: {root}"])

    model_path = ensure_within_directory(root / "model.pkl", root, "model.pkl")
    manifest_path = ensure_within_directory(root / "manifest.json", root, "manifest.json")
    model_cfg_path = ensure_within_directory(root / "model_config.json", root, "model_config.json")
    pre_cfg_path = ensure_within_directory(root / "preprocessing_config.json", root, "preprocessing_config.json")
    results_path = ensure_within_directory(root / "results.json", root, "results.json")

    errors: list[str] = []
    for req in (model_path, manifest_path, model_cfg_path):
        if not req.is_file():
            errors.append(f"Missing required artifact file: {req.name}")
    if errors:
        return ArtifactValidationResult(False, root, errors=errors)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    model_cfg = json.loads(model_cfg_path.read_text(encoding="utf-8"))
    pre_cfg = json.loads(pre_cfg_path.read_text(encoding="utf-8")) if pre_cfg_path.is_file() else {}
    if results_path.is_file():
        json.loads(results_path.read_text(encoding="utf-8"))

    version_errors: list[str] = []
    version_warnings: list[str] = []
    recorded_env = manifest.get("environment")
    if isinstance(recorded_env, dict):
        version_errors, version_warnings = compare_versions(recorded_env, local_versions())
        errors.extend(version_errors)

    selected_features = list(model_cfg.get("selected_features") or manifest.get("selected_features") or [])
    target_column = model_cfg.get("target_column") or manifest.get("target_column")
    if not selected_features:
        errors.append("No selected_features recorded in model_config.json or manifest.json.")
    if target_column and target_column in selected_features:
        errors.append(f"Target column '{target_column}' is present in selected_features.")

    try:
        pipeline = joblib.load(model_path)
    except Exception as exc:
        errors.append(f"Failed to unpickle model.pkl ({type(exc).__name__}: {exc}).")
        return ArtifactValidationResult(
            False, root,
            model_id=manifest.get("model_id"),
            algorithm=manifest.get("algorithm"),
            task_type=manifest.get("task_type"),
            expected_features=tuple(selected_features),
            target_column=target_column,
            version_errors=version_errors,
            version_warnings=version_warnings,
            errors=errors,
        )

    # Verify fitted Pipeline structure includes preprocessing when preprocessing config is non-empty
    if hasattr(pipeline, "named_steps") and "preprocessing" not in pipeline.named_steps and len(getattr(pipeline, "steps", [])) < 2:
        version_warnings.append("Loaded model does not expose a named 'preprocessing' Pipeline step.")

    if sample_df is not None:
        missing_cols = [c for c in selected_features if c not in sample_df.columns]
        if missing_cols:
            errors.append(f"Provided sample DataFrame is missing expected feature columns: {missing_cols}")
            return ArtifactValidationResult(
                False, root,
                model_id=manifest.get("model_id"),
                algorithm=manifest.get("algorithm"),
                task_type=manifest.get("task_type"),
                expected_features=tuple(selected_features),
                target_column=target_column,
                version_errors=version_errors,
                version_warnings=version_warnings,
                errors=errors,
            )
        X = sample_df[selected_features]
    else:
        X = build_sample_dataframe(selected_features=selected_features, preprocessing_config=pre_cfg)

    preds_list: list[Any] = []
    proba_shape: tuple[int, ...] | None = None
    try:
        preds = pipeline.predict(X)
        if len(preds) != len(X):
            errors.append(f"Prediction length {len(preds)} does not match input rows {len(X)}.")
        preds_list = [p.item() if hasattr(p, "item") else p for p in preds]
    except Exception as exc:
        errors.append(f"pipeline.predict failed ({type(exc).__name__}: {exc}).")

    if hasattr(pipeline, "predict_proba"):
        try:
            proba = pipeline.predict_proba(X)
            proba_arr = np.asarray(proba)
            proba_shape = tuple(proba_arr.shape)
            if proba_arr.shape[0] != len(X):
                errors.append(f"predict_proba row count {proba_arr.shape[0]} != {len(X)}.")
            if not np.all(np.isfinite(proba_arr)):
                errors.append("predict_proba returned non-finite values.")
        except Exception as exc:
            errors.append(f"pipeline.predict_proba failed ({type(exc).__name__}: {exc}).")

    return ArtifactValidationResult(
        valid=not errors,
        artifact_dir=root,
        model_id=manifest.get("model_id"),
        algorithm=manifest.get("algorithm"),
        task_type=manifest.get("task_type"),
        expected_features=tuple(selected_features),
        target_column=target_column,
        predictions=preds_list,
        probabilities_shape=proba_shape,
        version_errors=version_errors,
        version_warnings=version_warnings,
        errors=errors,
    )
