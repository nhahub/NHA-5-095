"""Artifact compatibility & external inference validation tests."""
from __future__ import annotations

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from core.contracts.schemas import ModelPlan, ModelPlanningRationale, PreprocessingStep
from services.execution.sandbox_preflight import local_versions
from services.pipeline_builder import build_preprocessing_pipeline
from services.profiling.dataset_profiler import profile_dataset
from services.registry.artifact_validator import validate_exported_artifact
from services.registry.final_model_export import export_final_model


def test_exported_pipeline_loads_and_predicts_outside_sandbox(tmp_path):
    catalog_dir = Path("catalogs")
    models_cat = json.loads((catalog_dir / "models.json").read_text(encoding="utf-8"))
    pre_cat = json.loads((catalog_dir / "preprocessing.json").read_text(encoding="utf-8"))

    # Use real sample churn dataset (subset for speed)
    df, profile = profile_dataset("examples/sample_churn.csv")
    df = df.head(300).copy()
    selected = ["CreditScore", "Geography", "Gender", "Age", "Balance", "EstimatedSalary"]
    target = "Exited"

    model_plan = ModelPlan(
        model_id="model_001",
        algorithm="LogisticRegression",
        model_name="logistic_regression",
        selected_features=selected,
        hyperparameters={"max_iter": 1000},
        preprocessing={
            "CreditScore": [{"operation": "imputation", "parameters": {"strategy": "median"}}, {"operation": "scaling", "parameters": {"strategy": "standard"}}],
            "Geography": [{"operation": "imputation", "parameters": {"strategy": "most_frequent"}}, {"operation": "encoding", "parameters": {"strategy": "one_hot", "handle_unknown": "ignore"}}],
            "Gender": [{"operation": "imputation", "parameters": {"strategy": "most_frequent"}}, {"operation": "encoding", "parameters": {"strategy": "one_hot", "handle_unknown": "ignore"}}],
            "Age": [{"operation": "imputation", "parameters": {"strategy": "median"}}, {"operation": "scaling", "parameters": {"strategy": "standard"}}],
            "Balance": [{"operation": "imputation", "parameters": {"strategy": "median"}}, {"operation": "scaling", "parameters": {"strategy": "standard"}}],
            "EstimatedSalary": [{"operation": "imputation", "parameters": {"strategy": "median"}}, {"operation": "scaling", "parameters": {"strategy": "standard"}}],
        },
        planning_rationale=ModelPlanningRationale(
            model_selection="Interpretable baseline classifier.",
            feature_selection="Relevant numerical and categorical predictors.",
            preprocessing="Impute, one-hot encode categoricals, standardize numericals.",
        ),
    )

    preprocessor = build_preprocessing_pipeline(model_plan, profile, pre_cat, models_cat)
    pipeline = Pipeline([("preprocessing", preprocessor), ("model", LogisticRegression(max_iter=1000, random_state=42))])
    pipeline.fit(df[selected], df[target])

    exp_dir = tmp_path / "exp-art-001"
    model_dir = exp_dir / "models" / "model_001"
    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, model_dir / "model.pkl")

    model_cfg = {
        "model_id": "model_001",
        "algorithm": "LogisticRegression",
        "model_name": "logistic_regression",
        "selected_features": selected,
        "hyperparameters": {"max_iter": 1000},
        "target_column": target,
        "task_type": "classification",
    }
    pre_cfg = {col: [PreprocessingStep.model_validate(s).model_dump(mode="json") for s in steps] for col, steps in model_plan.preprocessing.items()}
    results_payload = {
        "model_id": "model_001",
        "algorithm": "LogisticRegression",
        "model_name": "logistic_regression",
        "metrics": {"f1": 0.55},
        "validation_metrics": {"f1": 0.52},
        "train_metrics": {"f1": 0.58},
    }
    (model_dir / "model_config.json").write_text(json.dumps(model_cfg, indent=2), encoding="utf-8")
    (model_dir / "preprocessing_config.json").write_text(json.dumps(pre_cfg, indent=2), encoding="utf-8")
    (model_dir / "results.json").write_text(json.dumps(results_payload, indent=2), encoding="utf-8")

    approved_model = {
        "model_id": "model_001",
        "model_name": "logistic_regression",
        "algorithm": "LogisticRegression",
        "source": "baseline",
        "metrics": {"f1": 0.55},
        "artifacts": [
            {"name": "model.pkl", "path": "models/model_001/model.pkl", "artifact_type": "trained_model", "model_id": "model_001", "model_name": "logistic_regression"},
            {"name": "model_config.json", "path": "models/model_001/model_config.json", "artifact_type": "model_config", "model_id": "model_001", "model_name": "logistic_regression"},
            {"name": "preprocessing_config.json", "path": "models/model_001/preprocessing_config.json", "artifact_type": "preprocessing_config", "model_id": "model_001", "model_name": "logistic_regression"},
            {"name": "results.json", "path": "models/model_001/results.json", "artifact_type": "model_results", "model_id": "model_001", "model_name": "logistic_regression"},
        ],
    }

    export_info = export_final_model(
        experiment_dir=exp_dir,
        approved_model=approved_model,
        report_context={
            "experiment_id": "exp-art-001",
            "task_type": "classification",
            "target_column": target,
            "primary_metric": "f1",
            "validation_score": 0.52,
            "critic_verdict": "accept",
        },
    )

    final_dir = exp_dir / "artifacts" / "final_model"
    for fname in ("model.pkl", "manifest.json", "model_config.json", "preprocessing_config.json", "results.json", "README.txt"):
        assert (final_dir / fname).is_file(), f"Missing exported file {fname}"
    assert export_info["model_path"] == "artifacts/final_model/model.pkl"

    # Validate using real held-out raw rows (ensuring preprocessing is inside pipeline, not applied twice)
    sample_raw = df[selected].head(5)
    validation = validate_exported_artifact(final_dir, sample_df=sample_raw, allowed_root=exp_dir)
    assert validation.valid, f"Artifact validation failed: {validation.errors}"
    assert list(validation.expected_features) == selected
    assert validation.target_column == target
    assert len(validation.predictions) == 5
    assert validation.probabilities_shape == (5, 2)
    assert not validation.version_errors

    # Also validate synthetic DataFrame generation when sample_df is omitted
    synth_validation = validate_exported_artifact(final_dir, allowed_root=exp_dir)
    assert synth_validation.valid, f"Synthetic validation failed: {synth_validation.errors}"
    assert len(synth_validation.predictions) == 3

    # Verify dependency incompatibility detection
    manifest_path = final_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["environment"] = {**local_versions(), "scikit-learn": "1.0.0"}
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    bad_ver = validate_exported_artifact(final_dir, sample_df=sample_raw)
    assert not bad_ver.valid
    assert any("scikit-learn" in e for e in bad_ver.version_errors)
