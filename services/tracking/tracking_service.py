import json
import os
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

class ExperimentTracking:
    def __init__(self, directory: str | Path = "tracking"):
        self.directory = Path(directory)

    def _path(self, run_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in run_id)
        return self.directory / f"{safe}.jsonl"

    def upsert(self, run_id: str, experiment_id: str, update: dict[str, Any]) -> None:
        path = self._path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        current = next((r for r in records if r.get("experiment_id") == experiment_id), None)
        if current is None:
            current = {"run_id": run_id, "experiment_id": experiment_id, "first_logged_at": now, "plan_versions": [], "registered_models": []}
            records.append(current)
        current.update(update)
        current["last_updated_at"] = now
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write("\n".join(json.dumps(record, ensure_ascii=False, default=str) for record in records) + "\n")
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def read_run(self, run_id: str) -> list[dict[str, Any]]:
        path = self._path(run_id)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def record_execution(self, *, run_id, plan, result, report_context, revision_scope=None) -> None:
        versions = [{
            "plan_version": plan.plan_version,
            "execution_plan": plan.model_dump(mode="json"),
            "execution_status": result.execution_status,
            "execution_error": result.execution_error,
            "model_results": [m.model_dump(mode="json") for m in result.model_results],
            "failed_models": [m.model_dump(mode="json") for m in result.failed_models],
            "artifacts": [a.model_dump(mode="json") for a in result.artifacts],
            "critic_evaluation": None,
        }]
        if revision_scope:
            versions[0]["revision_scope"] = revision_scope
        existing = next((r for r in self.read_run(run_id) if r.get("experiment_id") == plan.experiment_id), {})
        saved_versions = [v for v in existing.get("plan_versions", []) if v.get("plan_version") != plan.plan_version]
        saved_versions.extend(versions)
        self.upsert(run_id, plan.experiment_id, {
            "dataset_hash": plan.dataset_hash, "plan_versions": saved_versions,
            "registered_models": existing.get("registered_models", []), "report_context": report_context,
        })

    def record_critic(self, *, run_id, experiment_id, plan_version, critic_result) -> None:
        record = next((r for r in self.read_run(run_id) if r.get("experiment_id") == experiment_id), {})
        versions = record.get("plan_versions", [])
        for item in versions:
            if item.get("plan_version") == plan_version:
                item["critic_evaluation"] = critic_result.model_dump(mode="json")
        self.upsert(run_id, experiment_id, {"plan_versions": versions})

