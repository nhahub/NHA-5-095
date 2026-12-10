from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Collection

import pandas as pd

from agents.base import Agent
from core.contracts.execution_request import ExecutionMode, ExecutionRequest, ExecutionToolOutcome, ModelExecution
from core.contracts.optimization import Candidate
from core.contracts.schemas import (
    Artifact, CriticRecommendation, DatasetProfile, ExecutionPlan, ExecutionResult, FailedModel, ModelPlan,
)
from services.execution.revision import RevisionScope, determine_scope, reuse_blockers
from services.execution.shared_inputs import (
    SPLIT_FILE, SharedInputs, build_development_payload, build_shared_inputs, load_shared_inputs, persist_shared_inputs,
)
from services.tracking.tracing import NullTracer, Tracer


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def version_prefix(plan_version: int) -> Path:
    return Path() if plan_version == 1 else Path("versions") / f"version_{plan_version}"


class ExecutionAgent(Agent):
    def __init__(self, runner=None, *, llm=None, session_factory=None, tool_runtime=None,
                 output_dir: str | Path | None = None, max_repairs: int = 2,
                 max_infra_retries: int = 1, tracer: Tracer | None = None,
                 model_label: str | None = None, provider_label: str | None = None):
        self.runner = runner
        if tool_runtime is not None:
            self.tool_runtime = tool_runtime
        elif llm is not None and session_factory is not None:
            from agents.execution.tool_runtime import ExecutionToolRuntime
            self.tool_runtime = ExecutionToolRuntime(llm=llm, session_factory=session_factory,
                max_repairs=max_repairs, tracer=tracer, model_label=model_label, provider_label=provider_label)
        else:
            self.tool_runtime = None
        self.output_dir = Path(output_dir) if output_dir is not None else None
        self.max_infra_retries = max_infra_retries
        self.tracer = tracer or NullTracer()

    # legacy API
    def run(self, *, execution_plan, dataframe, dataset_profile, mode: ExecutionMode = "baseline", **context):
        if self.runner is not None:
            return self.runner.run(execution_plan=execution_plan, dataframe=dataframe, dataset_profile=dataset_profile,
                                   **({"dataset_bytes": context["dataset_bytes"]} if context.get("dataset_bytes") is not None else {}))
        return self.run_plan(plan=execution_plan, dataframe=dataframe, dataset_profile=dataset_profile, mode=mode,
                             dataset_bytes=context.get("dataset_bytes"))

    # step-wise API
    def _require_tool_runtime(self) -> None:
        if self.tool_runtime is None or self.output_dir is None:
            raise RuntimeError("Execution Agent needs an LLM, session_factory and output_dir for tool-based execution.")

    def experiment_dir(self, plan: ExecutionPlan) -> Path:
        self._require_tool_runtime()
        return self.output_dir / plan.experiment_id

    def prepare_plan_run(self, *, plan: ExecutionPlan, dataframe: pd.DataFrame, dataset_profile: DatasetProfile,
                         mode: ExecutionMode) -> list[Artifact]:
        """Baseline/revision: write experiment-level artifacts and create the single shared split."""
        if mode not in ("baseline", "revision"):
            raise ValueError("prepare_plan_run is for baseline/revision; optimization reuses the baseline split.")
        self._require_tool_runtime()
        exp_dir = self.experiment_dir(plan)
        prefix = version_prefix(plan.plan_version)
        vdir = exp_dir / prefix
        vdir.mkdir(parents=True, exist_ok=True)
        _write_json(vdir / "experiment_plan.json", plan.model_dump(mode="json"))
        _write_json(vdir / "dataset_profile.json", dataset_profile.model_dump(mode="json"))
        if mode == "baseline":
            shared = build_shared_inputs(plan, dataframe)
            persist_shared_inputs(shared, exp_dir)
        else:
            # A revision may change model/evaluation decisions, but never creates
            # a new split. Every version in this Experiment reuses the baseline.
            shared = load_shared_inputs(plan, exp_dir, dataframe)
        _write_json(vdir / SPLIT_FILE, shared.split_payload)
        return [
            Artifact(name="experiment_plan.json", path=str(prefix / "experiment_plan.json"), artifact_type="experiment_plan"),
            Artifact(name="dataset_profile.json", path=str(prefix / "dataset_profile.json"), artifact_type="dataset_profile"),
            Artifact(name="split_indices.json", path=str(prefix / SPLIT_FILE), artifact_type="split_indices"),
        ]

    def build_plan_requests(self, plan: ExecutionPlan, mode: ExecutionMode, shared: SharedInputs,
                            revision_context: str | None = None,
                            only_model_ids: Collection[str] | None = None) -> list[ExecutionRequest]:
        """One request per model. `only_model_ids` restricts a REVISION to the affected models (selective retraining)."""
        if only_model_ids is not None:
            if mode != "revision":
                raise ValueError("only_model_ids is only valid for revision mode.")
            unknown = set(only_model_ids) - {m.model_id for m in plan.models}
            if unknown:
                raise ValueError(f"Affected model IDs absent from the plan: {sorted(unknown)}")
        prefix = version_prefix(plan.plan_version)
        task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
        ev = plan.shared_configuration.evaluation
        return [ExecutionRequest(
            mode=mode, experiment_id=plan.experiment_id, plan_version=plan.plan_version, model=m, task_type=task_type,
            target_column=plan.task_context.target_column, test_index_hash=shared.test_index_hash, validation_index_hash=shared.validation_index_hash,
            primary_metric=ev.primary_metric, secondary_metrics=list(ev.secondary_metrics),
            relative_model_dir=str(prefix / "models" / m.model_id),
            revision_context=revision_context if mode == "revision" else None,
        ) for m in plan.models if only_model_ids is None or m.model_id in only_model_ids]

    def build_candidate_requests(self, plan: ExecutionPlan, candidates: list[Candidate], shared: SharedInputs,
                                 round_id: str) -> list[ExecutionRequest]:
        by_id = {m.model_id: m for m in plan.models}
        task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
        ev = plan.shared_configuration.evaluation
        requests = []
        for c in candidates:
            base = by_id[c.model_id]
            requests.append(ExecutionRequest(
                mode="optimization", experiment_id=plan.experiment_id, plan_version=plan.plan_version,
                model=base.model_copy(update={"hyperparameters": dict(c.hyperparameters)}), task_type=task_type,
                target_column=plan.task_context.target_column, test_index_hash=shared.test_index_hash, validation_index_hash=shared.validation_index_hash,
                primary_metric=ev.primary_metric, secondary_metrics=list(ev.secondary_metrics),
                relative_model_dir=str(Path("optimization") / round_id / c.candidate_id / "models" / c.model_id),
                candidate_id=c.candidate_id, baseline_hyperparameters=dict(base.hyperparameters),
                allowed_override_keys=sorted(c.overrides)))
        return requests

    def load_shared(self, plan: ExecutionPlan, dataframe: pd.DataFrame | None = None) -> SharedInputs:
        return load_shared_inputs(plan, self.experiment_dir(plan), dataframe)

    def execute_request(self, *, request: ExecutionRequest, plan: ExecutionPlan, dataset_profile: DatasetProfile,
                        shared: SharedInputs, attempt: int = 1) -> ModelExecution:
        """One training attempt through the Execution Agent. Never raises for model-level problems."""
        self._require_tool_runtime()
        exp_dir = self.experiment_dir(plan)
        model_dir = exp_dir / request.relative_model_dir
        model_dir.mkdir(parents=True, exist_ok=True)
        model = request.model
        model_config = {
            "model_id": model.model_id, "algorithm": model.algorithm, "model_name": model.model_name,
            "selected_features": model.selected_features, "hyperparameters": model.hyperparameters,
            "target_column": request.target_column, "task_type": request.task_type,
        }
        preprocessing = {c: [s.model_dump(mode="json") for s in steps] for c, steps in model.preprocessing.items()}
        _write_json(model_dir / "model_config.json", model_config)
        _write_json(model_dir / "preprocessing_config.json", preprocessing)
        # Give the sandbox a physically reduced dataset, not the full dataset
        development_dataset, development_split = build_development_payload(shared)
        input_files = {
            "dataset.csv": development_dataset,
            "model_config.json": json.dumps(model_config, ensure_ascii=False, indent=2),
            "preprocessing_config.json": json.dumps(preprocessing, ensure_ascii=False, indent=2),
            "execution_config.json": json.dumps(shared.execution_config, ensure_ascii=False, indent=2),
            "split_indices.json": json.dumps(development_split, ensure_ascii=False, indent=2),
        }
        plan_context = {"task_context": plan.task_context.model_dump(mode="json"),
                        "shared_configuration": plan.shared_configuration.model_dump(mode="json"),
                        "dataset_profile": dataset_profile.model_dump(mode="json")}
        with self.tracer.span("model_execution", kind="chain",
                              metadata={"mode": request.mode, "model_id": model.model_id,
                                        "candidate_id": request.candidate_id, "attempt": attempt}):
            coded = self.tool_runtime.run(request=request, input_files=input_files, plan_context=plan_context)

        out = coded.outcome
        base_artifacts = [Artifact(name=n, path=str(Path(request.relative_model_dir) / n), artifact_type=t,
                                   model_id=model.model_id, model_name=model.model_name)
                          for n, t in (("model_config.json", "model_config"), ("preprocessing_config.json", "preprocessing_config"))]
        if out.script:
            (model_dir / "train.py").write_text(out.script, encoding="utf-8")
        script_art = [Artifact(name="train.py", path=str(Path(request.relative_model_dir) / "train.py"),
                               artifact_type="train_script", model_id=model.model_id, model_name=model.model_name)] if out.script else []
        if out.status == "success" and coded.model_result is not None:
            (model_dir / "model.pkl").write_bytes(coded.outputs["model.pkl"])
            (model_dir / "results.json").write_bytes(coded.outputs["results.json"])
            arts = [*script_art, *base_artifacts] + [
                Artifact(name=n, path=str(Path(request.relative_model_dir) / n), artifact_type=t,
                         model_id=model.model_id, model_name=model.model_name)
                for n, t in (("model.pkl", "trained_model"), ("results.json", "model_results"))]
            return ModelExecution(model_id=model.model_id, candidate_id=request.candidate_id, attempts=attempt,
                                  result=coded.model_result, artifacts=arts, tool_runtime=out)
        failed = FailedModel(model_id=model.model_id, algorithm=model.algorithm, model_name=model.model_name,
                             attempts=attempt, failure_stage=out.failure_stage or "sandbox_execution",
                             error=out.error or "Unknown failure.")
        return ModelExecution(model_id=model.model_id, candidate_id=request.candidate_id, attempts=attempt,
                              failed=failed, artifacts=[*script_art, *base_artifacts], tool_runtime=out)

    def should_retry(self, execution: ModelExecution) -> bool:
        """Retry transient infrastructure errors only; daily provider caps are not transient."""
        if execution.failed is None or execution.failed.failure_stage != "infrastructure":
            return False
        from agents.execution.tools import is_non_retryable_configuration_error, is_non_retryable_provider_limit
        if is_non_retryable_provider_limit(execution.failed.error) or is_non_retryable_configuration_error(execution.failed.error):
            return False
        return execution.attempts <= self.max_infra_retries

    @staticmethod
    def _retry_delay(error: str, attempt: int) -> float:
        match = re.search(r"retry[-_ ]after\s*[:=]?\s*(\d+(?:\.\d+)?)", error or "", re.I)
        if match:
            return min(30.0, max(0.0, float(match.group(1))))
        return min(4.0, float(2 ** max(0, attempt - 1)))

    def run_request_with_retries(self, **kw) -> ModelExecution:
        attempt, execution = 1, None
        while True:
            execution = self.execute_request(attempt=attempt, **kw)
            if not self.should_retry(execution):
                return execution
            time.sleep(self._retry_delay(execution.failed.error, attempt))
            attempt += 1

    #  selective revision
    def load_previous_result(self, plan: ExecutionPlan, result_ref: str) -> ExecutionResult:
        return ExecutionResult.model_validate_json((self.experiment_dir(plan) / result_ref).read_text(encoding="utf-8"))

    def reuse_previous_model(self, *, plan: ExecutionPlan, previous: ExecutionResult, model_id: str,
                             shared: SharedInputs) -> tuple[ModelExecution | None, str | None]:
        """Carry ONE unaffected model into the new plan version.
        Returns (execution, None) on success or (None, reason) when the old result cannot be trusted for the
        new plan. The model's files are COPIED into the new version directory so every version stays
        self-contained: later stages (final test evaluation, registry) can never touch another version's files.
        """
        reason = reuse_blockers(previous_result=previous, revised_plan=plan, model_id=model_id,
                                test_index_hash=shared.test_index_hash, validation_index_hash=shared.validation_index_hash)
        if reason:
            return None, reason
        exp_dir = self.experiment_dir(plan)
        model_plan = next(m for m in plan.models if m.model_id == model_id)
        old_artifacts = [a for a in previous.artifacts if a.model_id == model_id]
        by_name = {a.name: a for a in old_artifacts}
        required = ("model.pkl", "results.json", "train.py", "model_config.json", "preprocessing_config.json")
        missing = [n for n in required if n not in by_name or not (exp_dir / by_name[n].path).is_file()]
        if missing:
            return None, f"previous artifacts missing on disk: {missing}"
        # The files on disk must describe the same configuration as the new plan, not merely share the model_id.
        try:
            saved = json.loads((exp_dir / by_name["model_config.json"].path).read_text(encoding="utf-8"))
            saved_pre = json.loads((exp_dir / by_name["preprocessing_config.json"].path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, "previous model_config/preprocessing_config are unreadable"
        expected_pre = {c: [s.model_dump(mode="json") for s in steps] for c, steps in model_plan.preprocessing.items()}
        if (saved.get("algorithm") != model_plan.algorithm or saved.get("selected_features") != model_plan.selected_features
                or saved.get("hyperparameters") != model_plan.hyperparameters or saved_pre != expected_pre):
            return None, "saved model files do not match the revised plan"

        relative_dir = Path(version_prefix(plan.plan_version)) / "models" / model_id
        target_dir = exp_dir / relative_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        new_artifacts: list[Artifact] = []
        for artifact in old_artifacts:
            source = exp_dir / artifact.path
            destination = target_dir / artifact.name
            if source.resolve() != destination.resolve():
                shutil.copy2(source, destination)
            new_artifacts.append(artifact.model_copy(update={"path": str(relative_dir / artifact.name),
                                                             "model_name": model_plan.model_name}))
        result = next(m for m in previous.model_results if m.model_id == model_id)
        outcome = ExecutionToolOutcome(status="success", tool_calls=[f"reused_from_plan_v{previous.plan_version}"],
                                       logs=f"Reused unchanged result from plan v{previous.plan_version}; not retrained.")
        return ModelExecution(model_id=model_id, attempts=1, result=result, artifacts=new_artifacts, tool_runtime=outcome), None

    def plan_revision_run(self, *, plan: ExecutionPlan, previous: ExecutionResult | None, shared: SharedInputs,
                          recommendations: list[CriticRecommendation] | None = None,
                          rerun_model_ids: Collection[str] | None = None
                          ) -> tuple[list[ModelExecution], list[str], dict[str, Any]]:
        """Split a revised plan into (reused executions, model IDs to retrain, scope summary).
        `rerun_model_ids` is the scope already decided by Revision Planning; when omitted it is derived here.
        Any model whose old result fails the validity checks is silently downgraded to "retrain".
        """
        scope: RevisionScope = determine_scope(previous_result=previous, revised_plan=plan, recommendations=recommendations or ())
        wanted = set(scope.rerun_ids) | (set(rerun_model_ids) if rerun_model_ids is not None else set())
        reasons = dict(scope.reasons)
        reused: list[ModelExecution] = []
        for model in plan.models:
            if model.model_id in wanted:
                continue
            execution, blocker = (self.reuse_previous_model(plan=plan, previous=previous, model_id=model.model_id, shared=shared)
                                  if previous is not None else (None, "no previous result to reuse"))
            if execution is None:
                wanted.add(model.model_id)
                reasons[model.model_id] = blocker or "previous result not reusable"
            else:
                reused.append(execution)
        rerun = [m.model_id for m in plan.models if m.model_id in wanted]
        # Drop stale directories of models that no longer belong to this version (removed models leave no files behind).
        models_root = self.experiment_dir(plan) / version_prefix(plan.plan_version) / "models"
        if models_root.is_dir():
            planned = {m.model_id for m in plan.models}
            for child in models_root.iterdir():
                if child.is_dir() and child.name not in planned:
                    shutil.rmtree(child, ignore_errors=True)
        summary = {**scope.to_dict(), "rerun_ids": rerun, "reuse_ids": [e.model_id for e in reused], "reasons": reasons,
                   "previous_plan_version": previous.plan_version if previous is not None else None}
        return reused, rerun, summary

    def assemble_result(self, *, plan: ExecutionPlan, executions: list[ModelExecution], base_artifacts: list[Artifact]) -> ExecutionResult:
        prefix = version_prefix(plan.plan_version)
        order = {m.model_id: i for i, m in enumerate(plan.models)}
        executions = sorted(executions, key=lambda e: order[e.model_id])
        successes = [e.result for e in executions if e.result is not None]
        failures = [e.failed for e in executions if e.failed is not None]
        status = "partial" if successes and failures else "completed" if successes else "failed"
        artifacts = [*base_artifacts]
        for e in executions:
            artifacts.extend(e.artifacts)
        artifacts.append(Artifact(name="execution_result.json", path=str(prefix / "execution_result.json"), artifact_type="execution_result"))
        result = ExecutionResult(experiment_id=plan.experiment_id, plan_version=plan.plan_version, execution_plan=plan,
                                 execution_status=status, model_results=successes, failed_models=failures, artifacts=artifacts)
        exp_dir = self.experiment_dir(plan)
        _write_json(exp_dir / prefix / "execution_result.json", result.model_dump(mode="json"))
        return result

    #  convenience (no graph needed)
    def run_plan(self, *, plan: ExecutionPlan, dataframe: pd.DataFrame, dataset_profile: DatasetProfile,
                 mode: ExecutionMode = "baseline", dataset_bytes: bytes | None = None, revision_context: str | None = None,
                 previous_result: ExecutionResult | None = None,
                 recommendations: list[CriticRecommendation] | None = None) -> ExecutionResult:
        import hashlib
        if dataset_bytes is not None and hashlib.sha256(dataset_bytes).hexdigest() != plan.dataset_hash:
            raise ValueError("Original dataset bytes do not match ExecutionPlan.dataset_hash.")
        base = self.prepare_plan_run(plan=plan, dataframe=dataframe, dataset_profile=dataset_profile, mode=mode)
        shared = self.load_shared(plan)
        reused: list[ModelExecution] = []
        only: list[str] | None = None
        if mode == "revision" and previous_result is not None:
            reused, only, _ = self.plan_revision_run(plan=plan, previous=previous_result, shared=shared, recommendations=recommendations)
        executions = [self.run_request_with_retries(request=r, plan=plan, dataset_profile=dataset_profile, shared=shared)
                      for r in self.build_plan_requests(plan, mode, shared, revision_context, only_model_ids=only)]
        return self.assemble_result(plan=plan, executions=[*reused, *executions], base_artifacts=base)
