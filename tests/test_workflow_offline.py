"""Offline integration & workflow reliability tests using real LangGraph + SqliteSaver.

Uses deterministic fake LLMs and LocalSandboxSession (NOT E2B) to exercise:
- Dataset loading, cleaning, profiling
- Assessment + clarification interrupt + approval interrupt
- Planning Phase 1 & 2 + PlanBuilder + PlanValidation
- Execution subgraph + ExecutionToolbox + AST validation + LocalSandboxSession
- Rule-based validation + Critic review + bounded optimization + held-out test eval
- Final approval interrupt + model export + artifact validation + reporting + registry
- Checkpoint persistence, resume without duplication, and failed-node retry
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from agents.assessment.agent import AssessmentAgent
from agents.critic.agent import CriticAgent, CriticReview
from agents.execution.agent import ExecutionAgent
from agents.optimization.planner import OptimizationPlanner, OptimizationPlannerOutput, _ProposalOut
from agents.planning.agent import PlanningAgent
from agents.reporting.pdf_report_service import PDFReportService
from agents.reporting.report_agent import ReportingAgent
from agents.reporting.report_generator import ReportGenerator
from core.contracts.schemas import (
    AssessmentResult,
    ModelPlanning,
    ModelPlanningRationale,
    Phase1Output,
    Phase2Output,
    Phase2SharedConfiguration,
    DataSplitProposal,
    EvaluationConfiguration,
    SharedPlanningRationale,
)
from core.graph.deps import GraphDeps
from core.graph.main_graph import PipeMindRun, build_main_graph
from services.execution.sandbox_preflight import run_preflight
from services.execution.sandbox_session import LocalSandboxSession, RunOutcome
from services.registry.artifact_validator import validate_exported_artifact
from services.registry.registry_service import RegistryService
from services.tracking.tracking_service import ExperimentTracking


class _StructuredFake:
    def __init__(self, fn):
        self._fn = fn

    def invoke(self, messages, **_kwargs):
        return self._fn(messages)


class _FakeLLM:
    def __init__(self, structured_fn=None, tool_fn=None):
        self._structured_fn = structured_fn
        self._tool_fn = tool_fn

    def with_structured_output(self, schema):
        return _StructuredFake(lambda msgs: self._structured_fn(schema, msgs))

    def bind_tools(self, _tools):
        return _StructuredFake(lambda msgs: self._tool_fn(msgs))


_VALID_TRAIN_SCRIPT = '''
import json
import time
import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

with open("model_config.json", "r", encoding="utf-8") as f:
    model_config = json.load(f)
with open("preprocessing_config.json", "r", encoding="utf-8") as f:
    preprocessing_config = json.load(f)
with open("execution_config.json", "r", encoding="utf-8") as f:
    execution_config = json.load(f)
with open("split_indices.json", "r", encoding="utf-8") as f:
    split = json.load(f)

df = pd.read_csv("dataset.csv")
train_idx = split["train_indices"]
val_idx = split["validation_indices"]
features = model_config["selected_features"]
target = model_config["target_column"]

X_train = df.iloc[train_idx][features]
y_train = df.iloc[train_idx][target]
X_val = df.iloc[val_idx][features]
y_val = df.iloc[val_idx][target]

transformers = []
for i, col in enumerate(features):
    steps = []
    for st in preprocessing_config.get(col, []):
        if st["operation"] == "imputation":
            steps.append(("imputation", SimpleImputer(strategy=st["parameters"].get("strategy", "median"))))
        elif st["operation"] == "scaling":
            steps.append(("scaling", StandardScaler()))
    transformers.append((f"col_{i}", Pipeline(steps) if steps else "passthrough", [col]))

pre = ColumnTransformer(transformers=transformers, remainder="drop")
hp = dict(model_config["hyperparameters"])
hp["random_state"] = execution_config["data_split"]["random_state"]
clf = LogisticRegression(**hp)
pipe = Pipeline([("preprocessing", pre), ("model", clf)])

t0 = time.perf_counter()
pipe.fit(X_train, y_train)
train_time = time.perf_counter() - t0

def eval_metrics(y_true, y_pred):
    return {
        "f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
    }

train_metrics = eval_metrics(y_train, pipe.predict(X_train))
val_metrics = eval_metrics(y_val, pipe.predict(X_val))

joblib.dump(pipe, "model.pkl")
results = {
    "model_id": model_config["model_id"],
    "algorithm": model_config["algorithm"],
    "model_name": model_config["model_name"],
    "metrics": {},
    "metric_std": {},
    "train_metrics": train_metrics,
    "validation_metrics": val_metrics,
    "diagnostics": {},
    "training_time": float(train_time),
    "test_index_hash": split["test_index_hash"],
    "validation_index_hash": split["validation_index_hash"],
}
with open("results.json", "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2)
print("Training completed successfully.")
'''


def _load_catalogs() -> dict:
    return {
        n: json.loads((Path("catalogs") / f"{n}.json").read_text(encoding="utf-8"))
        for n in ("models", "preprocessing", "metrics", "splits", "optimization")
    }


def _make_fake_deps(
    tmp_path: Path,
    *,
    fail_critic_once: bool = False,
    revise_and_optimize: bool = False,
) -> GraphDeps:
    catalogs = _load_catalogs()
    assess_calls = {"n": 0}
    planning_p1_calls = {"n": 0}
    critic_calls = {"n": 0}

    def assess_fn(_schema, _msgs):
        assess_calls["n"] += 1
        if assess_calls["n"] == 1:
            return AssessmentResult(
                objective="Classify Iris species",
                task_type="classification",
                clarification_needed=True,
                questions=["Please confirm the target column name."],
            )
        return AssessmentResult(
            objective="Classify Iris species",
            task_type="classification",
            target_column="Species",
            target_source="from_prompt",
            excluded_columns=[{"column": "Id", "reason": "Row identifier"}],
            clarification_needed=False,
            questions=[],
        )

    def planning_fn(schema, _msgs):
        if schema is Phase1Output:
            planning_p1_calls["n"] += 1
            c_val = 0.01 if (revise_and_optimize and planning_p1_calls["n"] == 1) else (1.0 if revise_and_optimize else None)
            return Phase1Output(
                models=[
                    ModelPlanning(
                        model_id="model_001",
                        algorithm="LogisticRegression",
                        selected_features=["SepalLengthCm", "SepalWidthCm", "PetalLengthCm", "PetalWidthCm"],
                        hyperparameters={"C": c_val} if c_val is not None else None,
                        preprocessing={
                            col: [
                                {"operation": "imputation", "parameters": {"strategy": "median"}},
                                {"operation": "scaling", "parameters": {"strategy": "standard"}},
                            ]
                            for col in ("SepalLengthCm", "SepalWidthCm", "PetalLengthCm", "PetalWidthCm")
                        },
                        planning_rationale=ModelPlanningRationale(
                            model_selection="Strong linear baseline for Iris.",
                            feature_selection="All four flower measurements.",
                            preprocessing="Impute and standardize numerical features.",
                        ),
                    )
                ]
            )
        return Phase2Output(
            shared_configuration=Phase2SharedConfiguration(
                data_split=DataSplitProposal(strategy="stratified", test_size=0.2),
                evaluation=EvaluationConfiguration(primary_metric="f1", secondary_metrics=["accuracy"]),
            ),
            planning_rationale=SharedPlanningRationale(
                metric_selection="Macro F1 with accuracy for multi-class balance.",
                data_split_selection="Stratified split preserves class proportions.",
            ),
        )

    def tool_fn(messages):
        tool_msgs = [m for m in messages if getattr(m, "type", "") == "tool"]
        if not tool_msgs:
            return SimpleNamespace(
                content="",
                usage_metadata={"input_tokens": 10, "output_tokens": 5},
                tool_calls=[{"id": "call_1", "name": "create_sandbox", "args": {}}],
            )
        if len(tool_msgs) == 1:
            return SimpleNamespace(
                content="",
                usage_metadata={"input_tokens": 10, "output_tokens": 50},
                tool_calls=[{"id": "call_2", "name": "write_file", "args": {"path": "train.py", "content": _VALID_TRAIN_SCRIPT}}],
            )
        if len(tool_msgs) == 2:
            return SimpleNamespace(
                content="",
                usage_metadata={"input_tokens": 10, "output_tokens": 5},
                tool_calls=[{"id": "call_3", "name": "run_code", "args": {"path": "train.py"}}],
            )
        return SimpleNamespace(
            content="Training finished.",
            usage_metadata={"input_tokens": 10, "output_tokens": 5},
            tool_calls=[],
        )

    def critic_fn(_schema, _msgs):
        critic_calls["n"] += 1
        if fail_critic_once and critic_calls["n"] == 1:
            raise RuntimeError("free-models-per-day quota exceeded")
        if revise_and_optimize and critic_calls["n"] == 1:
            from agents.critic.agent import CriticReviewRecommendation
            return CriticReview(
                verdict="partially_supported",
                summary="Adjust LogisticRegression regularization before final acceptance.",
                recommendations=[
                    CriticReviewRecommendation(
                        target="models",
                        model_id="model_001",
                        requested_change="Update LogisticRegression configuration for stronger generalization.",
                        reason="Initial baseline needs regularization check.",
                        blocking=True,
                    )
                ],
                optimization_suggestions=[],
            )
        suggestions = (
            [{"model_id": "model_001", "strategy": "hyperparameter_tuning", "search_space": {"C": [0.1, 1.0, 5.0]}, "reason": "Explore regularization strength"}]
            if revise_and_optimize else []
        )
        return CriticReview(
            verdict="supported",
            summary="Experiment design and split are valid; LogisticRegression fits Iris cleanly.",
            recommendations=[],
            optimization_suggestions=suggestions,
        )

    def opt_fn(_schema, _msgs):
        return OptimizationPlannerOutput(
            models=[_ProposalOut(model_id="model_001", priority=1, search_space={"C": [0.5, 2.0]}, reason="Test regularization")],
            rationale="Try alternative C values.",
        )

    out = tmp_path / "outputs"
    return GraphDeps(
        assessment=AssessmentAgent(llm=_FakeLLM(structured_fn=assess_fn)),
        planning=PlanningAgent(phase1_llm=_FakeLLM(structured_fn=planning_fn), phase2_llm=_FakeLLM(structured_fn=planning_fn)),
        execution=ExecutionAgent(
            llm=_FakeLLM(tool_fn=tool_fn),
            session_factory=lambda: LocalSandboxSession(timeout=60),
            output_dir=out,
            max_repairs=2,
        ),
        critic=CriticAgent(
            llm=_FakeLLM(structured_fn=critic_fn),
            metrics_catalog=catalogs["metrics"],
            optimization_catalog=catalogs["optimization"],
            model_catalog=catalogs["models"],
            preprocessing_catalog=catalogs["preprocessing"],
        ),
        optimization_planner=OptimizationPlanner(llm=_FakeLLM(structured_fn=opt_fn)),
        catalogs=catalogs,
        output_dir=out,
        tracking=ExperimentTracking(tmp_path / "tracking"),
        registry=RegistryService(out),
        reporting=ReportingAgent(ReportGenerator(), PDFReportService(mode="template"), output_dir=out / "reports"),
        max_revisions=1,
        optimization_max_trainings=2,
        random_state=42,
    )


def test_full_workflow_interrupt_resume_and_export(tmp_path):
    deps = _make_fake_deps(tmp_path)
    conn = sqlite3.connect(tmp_path / "checkpoints.sqlite", check_same_thread=False)
    saver = SqliteSaver(conn)
    try:
        graph = build_main_graph(deps, saver)
        run = PipeMindRun(graph, "thr-iris-001")
        run.start(
            run_id="run-001",
            session_id="thr-iris-001",
            experiment_id="exp-iris-001",
            csv_path=str(Path("examples/Iris.csv").resolve()),
            objective="Classify Iris species",
        )

        # 1. Assessment clarification interrupt
        p1 = run.pending()
        assert p1 and p1["kind"] == "clarification" and p1["stage"] == "assessment"
        run.resume(["Species"])

        # 2. Assessment approval interrupt
        p2 = run.pending()
        assert p2 and p2["kind"] == "assessment_approval"
        run.resume({"approved": True})

        # 3. Final approval interrupt (optimization skipped if no overfitting/critic suggestion)
        while (pending := run.pending()) is not None:
            if pending["kind"] == "optimization_approval":
                run.resume({"approved": False})
            elif pending["kind"] == "final_approval":
                run.resume({"approved": True})
            else:
                pytest.fail(f"Unexpected interrupt: {pending}")

        state = run.state()
        assert state["status"] == "completed"
        assert state["final_result"]["best_model_id"] == "model_001"
        assert state["final_result"]["best_test_metric_value"] is not None

        # Verify exported artifacts & external inference validation
        final_model_dir = tmp_path / "outputs" / "exp-iris-001" / "artifacts" / "final_model"
        val = validate_exported_artifact(final_model_dir)
        assert val.valid, val.errors

        # Verify report files
        report = state["reporting"]["report"]
        assert Path(report["markdown_path"]).is_file()
        assert Path(report["pdf_path"]).is_file()

        # Verify resuming a completed thread does not duplicate experiments
        run_resumed = PipeMindRun(graph, "thr-iris-001")
        assert run_resumed.pending() is None
        assert run_resumed.state()["experiment_id"] == "exp-iris-001"
        assert run_resumed.state()["status"] == "completed"
    finally:
        conn.close()


def test_failed_node_retry_from_checkpoint_preserves_completed_steps(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    deps = _make_fake_deps(tmp_path, fail_critic_once=True)
    conn = sqlite3.connect(tmp_path / "checkpoints_retry.sqlite", check_same_thread=False)
    saver = SqliteSaver(conn)
    try:
        graph = build_main_graph(deps, saver)
        run = PipeMindRun(graph, "thr-retry-001")
        run.start(
            run_id="run-r1",
            session_id="thr-retry-001",
            experiment_id="exp-retry-001",
            csv_path=str(Path("examples/Iris.csv").resolve()),
            objective="Classify Iris species",
        )
        run.resume(["Species"])
        run.resume({"approved": True})

        failed_state = run.state()
        assert failed_state["status"] == "failed"
        assert failed_state["failed_node"] == "critic"
        assert run.can_retry()

        # Retry from failed node (critic succeeds on 2nd attempt without rerunning baseline_execution)
        run.retry_failed()
        p = run.pending()
        assert p and p["kind"] == "final_approval"
        run.resume({"approved": True})
        final_state = run.state()
        assert final_state["status"] == "completed"
        assert "retry:critic" in final_state["trace"]
        assert final_state["trace"].count("baseline_execution") == 1
    finally:
        conn.close()


def test_revision_and_bounded_optimization_end_to_end(tmp_path):
    deps = _make_fake_deps(tmp_path, revise_and_optimize=True)
    conn = sqlite3.connect(tmp_path / "checkpoints_rev_opt.sqlite", check_same_thread=False)
    saver = SqliteSaver(conn)
    try:
        graph = build_main_graph(deps, saver)
        run = PipeMindRun(graph, "thr-rev-opt-001")
        run.start(
            run_id="run-ro1",
            session_id="thr-rev-opt-001",
            experiment_id="exp-ro-001",
            csv_path=str(Path("examples/Iris.csv").resolve()),
            objective="Classify Iris species",
        )
        run.resume(["Species"])
        run.resume({"approved": True})

        opt_prompt = run.pending()
        assert opt_prompt and opt_prompt["kind"] == "optimization_approval"
        run.resume({"approved": True})

        final_prompt = run.pending()
        assert final_prompt and final_prompt["kind"] == "final_approval"
        run.resume({"approved": True})

        state = run.state()
        assert state["status"] == "completed"
        assert "revision_planning" in state["trace"]
        assert "revision_execution" in state["trace"]
        assert "optimization_planning" in state["trace"]
        assert "candidate_generation" in state["trace"]
        assert "optimization_execution" in state["trace"]
        assert "candidate_comparison" in state["trace"]
        assert state["optimization"]["outcome"]["trainings_used"] <= 2

        final_model_dir = tmp_path / "outputs" / "exp-ro-001" / "artifacts" / "final_model"
        assert validate_exported_artifact(final_model_dir).valid
    finally:
        conn.close()


def test_sandbox_preflight_reports_ok_incompatible_and_unreachable():
    class _FakeBox:
        def __init__(self, stdout="", ok=True, boom=False):
            self.stdout, self.ok, self.boom = stdout, ok, boom
        def create(self):
            if self.boom:
                raise RuntimeError("404 template not found")
        def write_file(self, _p, _c): pass
        def run_file(self, _p):
            return RunOutcome(self.ok, stdout=self.stdout, error="" if self.ok else "boom")
        def close(self): pass

    from services.execution.sandbox_preflight import local_versions
    here = local_versions()
    ok_rep = run_preflight(_FakeBox(stdout=f"PIPEMIND_PROBE={json.dumps(here)}"), template_id="tmpl-ok", local=here)
    assert ok_rep.status == "ok" and not ok_rep.fatal

    missing_sklearn = {**here, "scikit-learn": None}
    bad_rep = run_preflight(_FakeBox(stdout=f"PIPEMIND_PROBE={json.dumps(missing_sklearn)}"), template_id="tmpl-bad", local=here)
    assert bad_rep.status == "incompatible" and bad_rep.fatal

    unreach = run_preflight(_FakeBox(boom=True), template_id="tmpl-404", local=here)
    assert unreach.status == "unreachable" and unreach.fatal
