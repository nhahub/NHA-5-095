from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from services.execution.sandbox_preflight import local_versions
from services.monitoring.metrics import record_artifact_export_error


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_final_model(*, experiment_dir: str | Path, approved_model: dict[str, Any],
                       report_context: dict[str, Any] | None = None) -> dict[str, str]:
    try:
        root = Path(experiment_dir).resolve()
        artifacts = approved_model.get("artifacts") or []
        model_artifact = next((a for a in artifacts if isinstance(a, dict) and a.get("artifact_type") == "trained_model"), None)
        if model_artifact is None:
            raise FileNotFoundError("The approved best model has no trained_model artifact.")
        relative = str(model_artifact.get("path", "")).replace("\\", "/")
        source = (root / relative).resolve()
        if root not in source.parents or not source.is_file():
            raise FileNotFoundError(f"Approved model artifact does not exist inside the experiment directory: {relative}")

        target_dir = root / "artifacts" / "final_model"
        target_dir.mkdir(parents=True, exist_ok=True)
        target_model = target_dir / "model.pkl"
        shutil.copy2(source, target_model)

        copied: dict[str, str] = {"model.pkl": str(target_model.relative_to(root)).replace("\\", "/")}
        for kind, filename in (("model_config", "model_config.json"),
                               ("preprocessing_config", "preprocessing_config.json"),
                               ("model_results", "results.json")):
            artifact = next((a for a in artifacts if isinstance(a, dict) and a.get("artifact_type") == kind), None)
            if artifact:
                src = (root / str(artifact.get("path", "")).replace("\\", "/")).resolve()
                if root in src.parents and src.is_file():
                    shutil.copy2(src, target_dir / filename)
                    copied[filename] = str((target_dir / filename).relative_to(root)).replace("\\", "/")

        selected_features: list[str] | None = None
        model_cfg_path = target_dir / "model_config.json"
        if model_cfg_path.is_file():
            try:
                model_cfg = json.loads(model_cfg_path.read_text(encoding="utf-8"))
                if isinstance(model_cfg.get("selected_features"), list):
                    selected_features = list(model_cfg["selected_features"])
            except Exception:
                pass

        context = report_context or {}
        manifest = {
            "experiment_id": context.get("experiment_id"),
            "model_id": approved_model.get("model_id"),
            "model_name": approved_model.get("model_name"),
            "algorithm": approved_model.get("algorithm"),
            "selection_source": approved_model.get("source", "baseline"),
            "candidate_id": approved_model.get("candidate_id"),
            "task_type": context.get("task_type"),
            "target_column": context.get("target_column"),
            "selected_features": selected_features,
            "primary_metric": context.get("primary_metric"),
            "final_score": (approved_model.get("metrics") or {}).get(context.get("primary_metric")),
            "final_score_basis": "held-out test set (evaluated once, after selection)",
            "validation_score": context.get("validation_score"),
            "critic_verdict": context.get("critic_verdict"),
            "critic_warning": context.get("critic_warning"),
            "metrics": approved_model.get("metrics") or {},
            "diagnostics": approved_model.get("diagnostics") or {},
            "artifact_path": copied["model.pkl"],
            "model_sha256": _sha256(target_model),
            "contains_preprocessing_pipeline": True,
            "environment": local_versions(),
            "files": copied,
        }
        manifest_path = target_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        handoff = target_dir / "README.txt"
        warning = context.get("critic_warning")
        handoff.write_text(
            ("WARNING: " + str(warning) + "\n\n" if warning else "") +
            "PipeMind final model handoff\n\n"
            "Load model.pkl with joblib.load(...). The artifact is the fitted preprocessing + estimator pipeline.\n"
            "Use the same input feature columns and names recorded in model_config.json.\n"
            "See manifest.json for model identity, selection source, target, environment versions, and evaluation metrics.\n",
            encoding="utf-8",
        )
        return {"model_path": copied["model.pkl"],
                "manifest_path": str(manifest_path.relative_to(root)).replace("\\", "/"),
                "handoff_path": str(handoff.relative_to(root)).replace("\\", "/")}
    except Exception:
        record_artifact_export_error()
        raise
