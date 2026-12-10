from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    GradientBoostingClassifier, HistGradientBoostingClassifier, HistGradientBoostingRegressor,
    RandomForestClassifier, RandomForestRegressor,
)
from sklearn.linear_model import LogisticRegression, LinearRegression, Ridge
from sklearn.metrics import (
    accuracy_score, average_precision_score, balanced_accuracy_score, confusion_matrix, f1_score, precision_score,
    recall_score, roc_auc_score, mean_absolute_error, mean_squared_error,
    r2_score,
)
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from core.contracts.schemas import (
    Artifact, DatasetProfile, ExecutionPlan, ExecutionResult, FailedModel,
    ModelResult,
)
from services.pipeline_builder import build_preprocessing_pipeline


CLASSIFIERS = {
    "LogisticRegression": LogisticRegression,
    "DecisionTreeClassifier": DecisionTreeClassifier,
    "RandomForestClassifier": RandomForestClassifier,
    "HistGradientBoostingClassifier": HistGradientBoostingClassifier,
    "GradientBoostingClassifier": GradientBoostingClassifier,
    "KNeighborsClassifier": KNeighborsClassifier,
}
REGRESSORS = {
    "LinearRegression": LinearRegression,
    "Ridge": Ridge,
    "DecisionTreeRegressor": DecisionTreeRegressor,
    "RandomForestRegressor": RandomForestRegressor,
    "HistGradientBoostingRegressor": HistGradientBoostingRegressor,
}


def _estimator_for(model_plan, task_type: str, random_state: int | None = 42):
    catalog = CLASSIFIERS if task_type == "classification" else REGRESSORS
    estimator_class = catalog.get(model_plan.algorithm)
    if estimator_class is None:
        raise ValueError(f"Unsupported executable model: {model_plan.algorithm}")
    params = dict(model_plan.hyperparameters)
    supported = estimator_class().get_params(deep=False)
    unknown = sorted(set(params) - set(supported))
    if unknown:
        raise ValueError(f"Unsupported hyperparameters for {model_plan.algorithm}: {unknown}")
    # Do not infer valid parameter types from estimator defaults. Several sklearn
    # parameters accept unions (for example HistGradientBoostingClassifier's
    # early_stopping accepts "auto" or bool), and some accept None even when the
    # default is non-None. sklearn's own parameter constraints are authoritative.
    if "random_state" in supported and random_state is not None:
        params.setdefault("random_state", random_state)
    if "n_jobs" in supported and model_plan.algorithm != "LogisticRegression":
        params.setdefault("n_jobs", -1)
    if "verbose" in supported:
        params.setdefault("verbose", 0)
    if "warm_start" in supported:
        params.setdefault("warm_start", False)
    estimator = estimator_class(**params)
    if hasattr(estimator, "_validate_params"):
        estimator._validate_params()
    return estimator


def _metric_values(task_type: str, y_true, y_pred, y_score, names: list[str]) -> dict[str, float]:
    values: dict[str, float] = {}
    for name in names:
        if task_type == "classification":
            if name == "accuracy": value = accuracy_score(y_true, y_pred)
            elif name == "balanced_accuracy": value = balanced_accuracy_score(y_true, y_pred)
            elif name in {"f1", "precision", "recall"}:
                labels = pd.Series(y_true).dropna().unique().tolist()
                if len(labels) == 2:
                    positive_label = 1 if 1 in labels else sorted(labels, key=str)[-1]
                    average = "binary"
                    metric_kwargs = {"average": average, "pos_label": positive_label, "zero_division": 0}
                else:
                    metric_kwargs = {"average": "macro", "zero_division": 0}
                metric_fn = {"f1": f1_score, "precision": precision_score, "recall": recall_score}[name]
                value = metric_fn(y_true, y_pred, **metric_kwargs)
            elif name == "roc_auc":
                if y_score is None:
                    raise ValueError("roc_auc requires predict_proba or decision_function support.")
                value = roc_auc_score(y_true, y_score, multi_class="ovr" if getattr(y_score, "ndim", 1) > 1 and y_score.shape[1] > 2 else "raise")
            elif name == "average_precision":
                if y_score is None:
                    raise ValueError("average_precision requires predict_proba or decision_function support.")
                labels = pd.Series(y_true).dropna().unique().tolist()
                if len(labels) != 2:
                    raise ValueError("average_precision is currently supported for binary classification only.")
                positive_label = 1 if 1 in labels else sorted(labels, key=str)[-1]
                binary_true = (pd.Series(y_true).to_numpy() == positive_label).astype(int)
                value = average_precision_score(binary_true, y_score)
            else: raise ValueError(f"Unsupported classification metric: {name}")
        elif task_type == "regression":
            if name == "mae": value = mean_absolute_error(y_true, y_pred)
            elif name == "mse": value = mean_squared_error(y_true, y_pred)
            elif name == "rmse": value = math.sqrt(mean_squared_error(y_true, y_pred))
            elif name == "r2": value = r2_score(y_true, y_pred)
            else: raise ValueError(f"Unsupported regression metric: {name}")
        else:
            raise ValueError(f"Task type '{task_type}' is not supported by this execution runner yet.")
        values[name] = float(value)
    return values


def _score_for_auc(pipeline, X):
    if hasattr(pipeline, "predict_proba"):
        probabilities = pipeline.predict_proba(X)
        return probabilities[:, 1] if probabilities.shape[1] == 2 else probabilities
    if hasattr(pipeline, "decision_function"):
        return pipeline.decision_function(X)
    return None


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")



class LocalExecutionRunner:
    """Actual in-process sklearn execution adapter used for local integration tests."""

    def __init__(self, *, model_catalog: dict, preprocessing_catalog: dict, output_dir: str | Path):
        self.model_catalog = model_catalog
        self.preprocessing_catalog = preprocessing_catalog
        self.output_dir = Path(output_dir)

    def run(self, *, execution_plan: ExecutionPlan, dataframe: pd.DataFrame, dataset_profile: DatasetProfile) -> ExecutionResult:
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
        successes: list[ModelResult] = []
        failures: list[FailedModel] = []

        target = plan.task_context.target_column
        task_type = plan.task_context.task_type.value if hasattr(plan.task_context.task_type, "value") else plan.task_context.task_type
        if task_type == "clustering":
            return ExecutionResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                execution_plan=plan, execution_status="failed", execution_error="Clustering execution is not implemented in this first integration slice.",
                artifacts=artifacts,
            )
        if not target or target not in dataframe.columns:
            return ExecutionResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                execution_plan=plan, execution_status="failed", execution_error=f"Target column '{target}' is missing from the dataset.",
                artifacts=artifacts,
            )

        # profile_dataset already removed all-null and exact duplicate rows.
        # Remove missing targets before the shared split; do not silently clean
        # a different copy per model.
        dataframe = dataframe.dropna(subset=[target]).reset_index(drop=True)
        if dataframe.duplicated().any():
            raise ValueError("Execution input contains duplicate rows after initial dataset cleaning.")
        split = plan.shared_configuration.data_split
        if split.strategy not in {"stratified", "random"}:
            return ExecutionResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                execution_status="failed", execution_plan=plan,
                execution_error=f"Data split '{split.strategy}' is not implemented in this first integration slice. Supported: stratified, random.",
                artifacts=artifacts,
            )

        metric_names = [plan.shared_configuration.evaluation.primary_metric, *plan.shared_configuration.evaluation.secondary_metrics]
        X_all = dataframe.drop(columns=[target])
        y_all = dataframe[target]
        stratify = y_all if split.strategy == "stratified" and task_type == "classification" else None
        try:
            X_train_val, X_test, y_train_val, y_test = train_test_split(
                X_all, y_all, test_size=split.test_size,
                random_state=split.random_state, stratify=stratify,
            )
            stratify_train_val = y_train_val if stratify is not None else None
            validation_fraction = 0.20 / (1.0 - split.test_size)
            X_train, X_validation, y_train, y_validation = train_test_split(
                X_train_val, y_train_val, test_size=validation_fraction,
                random_state=split.random_state, stratify=stratify_train_val,
            )
        except Exception as exc:
            return ExecutionResult(
                experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                execution_status="failed", execution_plan=plan,
                execution_error=f"Data splitting failed: {type(exc).__name__}: {exc}", artifacts=artifacts,
            )
        test_index_hash = hashlib.sha256(json.dumps(sorted(map(int, X_test.index))).encode("utf-8")).hexdigest()
        validation_index_hash = hashlib.sha256(json.dumps(sorted(map(int, X_validation.index))).encode("utf-8")).hexdigest()
        _write_json(version_dir / "split_indices.json", {
            "train_indices": list(map(int, X_train.index)),
            "validation_indices": list(map(int, X_validation.index)),
            "test_indices": list(map(int, X_test.index)),
            "test_index_hash": test_index_hash,
            "validation_index_hash": validation_index_hash,
        })
        artifacts.append(Artifact(name="split_indices.json", path=str(version_prefix / "split_indices.json"), artifact_type="split_indices"))

        for model_plan in plan.models:
            model_dir = version_dir / "models" / model_plan.model_id
            model_dir.mkdir(parents=True, exist_ok=True)
            stage = "pipeline_building"
            try:
                preprocessor = build_preprocessing_pipeline(
                    model_plan, dataset_profile, self.preprocessing_catalog, self.model_catalog,
                )
                estimator = _estimator_for(model_plan, task_type, split.random_state)
                pipeline = Pipeline([("preprocessing", preprocessor), ("model", estimator)])

                config_payload = {
                    "model_id": model_plan.model_id,
                    "algorithm": model_plan.algorithm,
                    "model_name": model_plan.model_name,
                    "selected_features": model_plan.selected_features,
                    "hyperparameters": model_plan.hyperparameters,
                }
                preprocessing_payload = {
                    column: [step.model_dump(mode="json") for step in steps]
                    for column, steps in model_plan.preprocessing.items()
                }
                _write_json(model_dir / "model_config.json", config_payload)
                _write_json(model_dir / "preprocessing_config.json", preprocessing_payload)
                stage = "training"
                selected = model_plan.selected_features
                started = time.perf_counter()
                pipeline.fit(X_train[selected], y_train)
                training_time = time.perf_counter() - started
                stage = "evaluation"
                # Test rows are deliberately not evaluated during model development.
                metric_values = {}
                train_predictions = pipeline.predict(X_train[selected])
                train_scores = _score_for_auc(pipeline, X_train[selected]) if any(name in metric_names for name in ("roc_auc", "average_precision")) else None
                train_metric_values = _metric_values(task_type, y_train, train_predictions, train_scores, metric_names)
                validation_predictions = pipeline.predict(X_validation[selected])
                validation_scores = _score_for_auc(pipeline, X_validation[selected]) if any(name in metric_names for name in ("roc_auc", "average_precision")) else None
                validation_metric_values = _metric_values(task_type, y_validation, validation_predictions, validation_scores, metric_names)
                diagnostics = {}
                stage = "artifact_collection"
                model_path = model_dir / "model.pkl"
                joblib.dump(pipeline, model_path)
                result = ModelResult(
                    model_id=model_plan.model_id, algorithm=model_plan.algorithm,
                    model_name=model_plan.model_name, metrics=metric_values,
                    metric_std={}, train_metrics=train_metric_values, validation_metrics=validation_metric_values,
                    diagnostics=diagnostics, training_time=training_time, test_index_hash=test_index_hash,
                    validation_index_hash=validation_index_hash,
                )
                _write_json(model_dir / "results.json", result.model_dump(mode="json"))
                successes.append(result)
                for filename, kind in [
                    ("model.pkl", "trained_model"),
                    ("model_config.json", "model_config"),
                    ("preprocessing_config.json", "preprocessing_config"),
                    ("results.json", "model_results"),
                ]:
                    artifacts.append(Artifact(
                        name=filename, path=str(version_prefix / "models" / model_plan.model_id / filename),
                        artifact_type=kind, model_id=model_plan.model_id, model_name=model_plan.model_name,
                    ))
            except Exception as exc:
                failures.append(FailedModel(
                    model_id=model_plan.model_id, algorithm=model_plan.algorithm,
                    model_name=model_plan.model_name, failure_stage=stage,
                    error=f"{type(exc).__name__}: {exc}",
                ))

        if successes and failures: status = "partial"
        elif successes: status = "completed"
        else: status = "failed"
        execution_error = None if successes or failures else "No model was attempted."
        result = ExecutionResult(
            experiment_id=plan.experiment_id, plan_version=plan.plan_version,
            execution_plan=plan, execution_status=status,
            model_results=successes, failed_models=failures,
            artifacts=artifacts, execution_error=execution_error,
        )
        result.artifacts.append(Artifact(
            name="execution_result.json", path=str(version_prefix / "execution_result.json"), artifact_type="execution_result",
        ))
        _write_json(version_dir / "execution_result.json", result.model_dump(mode="json"))
        return result
