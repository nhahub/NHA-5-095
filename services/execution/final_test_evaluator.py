from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.metrics import confusion_matrix

from core.contracts.schemas import ExecutionPlan
from services.execution.runner import _metric_values, _score_for_auc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def evaluate_selected_model(*, experiment_dir: str | Path, plan: ExecutionPlan,
                             selected_model: dict[str, Any]) -> dict[str, Any]:
    """Evaluate only the chosen fitted pipeline, caching and locking the test use.

    The development sandbox never receives test row indices. This trusted step
    reads the protected split after baseline/revision/optimization selection.
    A fingerprinted record makes graph resume idempotent and prevents evaluating
    a different model against the same experiment's held-out test set.
    """
    root = Path(experiment_dir).resolve()
    dataset_path = root / "cleaned_dataset.csv"
    split_path = root / "split_indices.json"
    if not dataset_path.is_file() or not split_path.is_file():
        raise FileNotFoundError("Protected cleaned dataset or shared split is missing for final test evaluation.")

    model_artifacts = selected_model.get("artifacts") or []
    model_artifact = next((a for a in model_artifacts if a.get("artifact_type") == "trained_model"), None)
    if model_artifact is None:
        raise FileNotFoundError("Selected final model has no trained_model artifact.")
    model_path = (root / str(model_artifact["path"])).resolve()
    if root not in model_path.parents or not model_path.is_file():
        raise FileNotFoundError("Selected model artifact is missing or outside the experiment directory.")

    split = json.loads(split_path.read_text(encoding="utf-8"))
    test_indices = split.get("test_indices")
    if not isinstance(test_indices, list) or not test_indices:
        raise ValueError("Protected split_indices.json has no test_indices for final evaluation.")
    if len(test_indices) != len(set(test_indices)):
        raise ValueError("Held-out test indices contain duplicates.")
    test_hash = hashlib.sha256(json.dumps(sorted(map(int, test_indices))).encode("utf-8")).hexdigest()
    if test_hash != split.get("test_index_hash"):
        raise ValueError("Held-out test index hash does not match the protected split manifest.")

    fingerprint = {
        "experiment_id": plan.experiment_id,
        "plan_version": plan.plan_version,
        "model_id": selected_model["model_id"],
        "model_sha256": _sha256(model_path),
        "dataset_sha256": _sha256(dataset_path),
        "test_index_hash": test_hash,
    }
    record_path = root / "final_test_evaluation.json"
    marker_path = root / "final_test_evaluation.in_progress.json"

    def persist_selected_result(record: dict[str, Any]) -> None:
        results_path = model_path.parent / "results.json"
        if results_path.is_file():
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["metrics"] = record["metrics"]
            results["diagnostics"] = record["diagnostics"]
            results["final_test_evaluation"] = True
            results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    if record_path.exists():
        previous = json.loads(record_path.read_text(encoding="utf-8"))
        if previous.get("fingerprint") != fingerprint:
            raise RuntimeError("The held-out test set was already evaluated for a different final model; refusing a second evaluation.")
        persist_selected_result(previous)
        if marker_path.exists():
            marker_path.unlink()
        return previous
    if marker_path.exists():
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        if marker.get("fingerprint") != fingerprint:
            raise RuntimeError("A different final test evaluation is already in progress; refusing to reuse the test set.")
        raise RuntimeError("Final test evaluation was interrupted before its result was committed; refusing to evaluate the test set a second time.")
    with marker_path.open("x", encoding="utf-8") as marker_file:
        json.dump({"fingerprint": fingerprint}, marker_file, ensure_ascii=False, indent=2)

    try:
        dataframe = pd.read_csv(dataset_path)
        if max(test_indices) >= len(dataframe) or min(test_indices) < 0:
            raise ValueError("Held-out test indices are outside the cleaned dataset bounds.")
        model_plan = next((m for m in plan.models if m.model_id == selected_model["model_id"]), None)
        if model_plan is None:
            raise ValueError("Selected model is not part of the approved ExecutionPlan.")
        target = plan.task_context.target_column
        features = model_plan.selected_features
        if target not in dataframe.columns or any(c not in dataframe.columns for c in features):
            raise ValueError("Final evaluation target/features are missing from the cleaned dataset.")

        test = dataframe.iloc[test_indices]
        X_test, y_test = test[features], test[target]
        try:
            pipeline = joblib.load(model_path)
        except Exception as exc:
            raise RuntimeError(
                f"model.pkl could not be loaded locally ({type(exc).__name__}: {exc}). It was trained inside the E2B template; "
                f"a different scikit-learn/numpy version there is the usual cause. Run `python check_sandbox.py` and rebuild the "
                f"template to match this environment (docs/E2B_TEMPLATE.md).") from exc
        predictions = pipeline.predict(X_test)
        metric_names = [plan.shared_configuration.evaluation.primary_metric,
                        *plan.shared_configuration.evaluation.secondary_metrics]
        needs_scores = any(name in metric_names for name in ("roc_auc", "average_precision"))
        scores = _score_for_auc(pipeline, X_test) if needs_scores else None
        task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
        metrics = _metric_values(task_type, y_test, predictions, scores, metric_names)
        diagnostics: dict[str, Any] = {}
        if task_type == "classification":
            labels = sorted(pd.Series(y_test).dropna().unique().tolist(), key=str)
            diagnostics["confusion_matrix"] = {
                "labels": [str(label) for label in labels],
                "matrix": confusion_matrix(y_test, predictions, labels=labels).tolist(),
            }
        record = {"fingerprint": fingerprint, "metrics": metrics, "diagnostics": diagnostics}
        record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except BaseException:
        marker_path.unlink(missing_ok=True)
        raise
    persist_selected_result(record)
    marker_path.unlink(missing_ok=True)
    return record
