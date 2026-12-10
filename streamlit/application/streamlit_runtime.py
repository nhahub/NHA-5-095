from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
import time
import traceback
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from langgraph.checkpoint.sqlite import SqliteSaver

from agents.assessment.agent import AssessmentAgent
from agents.critic.agent import CriticAgent
from agents.planning.agent import PlanningAgent
from agents.reporting.pdf_report_service import PDFReportService
from agents.reporting.report_agent import ReportingAgent
from agents.reporting.report_generator import ReportGenerator
from agents.reporting.pdf_agent import make_llm_call
from config.settings import settings
from core.graph.deps import GraphDeps
from core.graph.main_graph import PipeMindRun, build_main_graph
from core.contracts.workflow_error import classify_workflow_error, user_facing_error
from services.execution.factory import create_execution_agent, create_optimization_planner
from services.llm.factory import create_chat_model
from services.registry.registry_service import RegistryService
from services.tracking.tracing import Tracer
from services.tracking.tracking_service import ExperimentTracking


def load_catalogs() -> dict:
    names = ("models", "preprocessing", "metrics", "splits", "optimization")
    return {n: json.loads((ROOT / "catalogs" / f"{n}.json").read_text(encoding="utf-8")) for n in names}


def _max_tokens(agent: str, default: int) -> int:
    raw = os.getenv(f"{agent}_LLM_MAX_TOKENS", "").strip()
    if not raw:
        return default
    value = int(raw)
    if value < 1000:
        raise ValueError(f"{agent}_LLM_MAX_TOKENS must be at least 1000.")
    return value


def build_deps(tracer: Tracer, output_dir: Path) -> GraphDeps:
    catalogs = load_catalogs()
    pdf_llm_call = None
    reporting_llm_error = None
    if settings.reporting_llm.provider and settings.reporting_llm.model:
        try:
            pdf_llm_call = make_llm_call(
                create_chat_model(settings.reporting_llm, max_tokens=_max_tokens("REPORTING", 8192))
            )
        except Exception as exc:
            reporting_llm_error = f"{type(exc).__name__}: {exc}"
    else:
        missing = []
        if not settings.reporting_llm.provider:
            missing.append("REPORTING_LLM_PROVIDER")
        if not settings.reporting_llm.model:
            missing.append("REPORTING_LLM_MODEL")
        reporting_llm_error = "Missing .env setting(s): " + ", ".join(missing)

    return GraphDeps(
        assessment=AssessmentAgent(
            llm=create_chat_model(settings.assessment_llm, max_tokens=_max_tokens("ASSESSMENT", 16000))
        ),
        planning=PlanningAgent(
            phase1_llm=create_chat_model(settings.planning_llm, max_tokens=_max_tokens("PLANNING", 16000)),
            phase2_llm=create_chat_model(settings.planning_llm, max_tokens=_max_tokens("PLANNING", 16000)),
        ),
        execution=create_execution_agent(settings, tracer=tracer, output_dir=output_dir),
        critic=CriticAgent(
            llm=create_chat_model(settings.critic_llm, max_tokens=_max_tokens("CRITIC", 12000)),
            metrics_catalog=catalogs["metrics"],
            optimization_catalog=catalogs["optimization"],
            model_catalog=catalogs["models"],
            preprocessing_catalog=catalogs["preprocessing"],
        ),
        optimization_planner=create_optimization_planner(settings, tracer=tracer),
        catalogs=catalogs,
        output_dir=output_dir,
        tracking=ExperimentTracking(settings.tracking_dir),
        registry=RegistryService(output_dir),
        reporting=ReportingAgent(
            ReportGenerator(),
            PDFReportService(llm_call=pdf_llm_call, llm_unavailable_reason=reporting_llm_error),
            output_dir=output_dir / "reports",
        ),
        tracer=tracer,
        max_revisions=settings.max_revisions,
        optimization_max_trainings=settings.optimization_max_trainings,
        random_state=settings.random_state,
    )


class ExperimentContext:
    def __init__(self, experiment_id: str, thread_id: str, csv_path: Path, objective: str, saver):
        self.experiment_id = experiment_id
        self.thread_id = thread_id
        self.csv_path = csv_path
        self.objective = objective
        self.tracer = Tracer(experiment_id=experiment_id, run_id=f"run-{uuid.uuid4().hex[:8]}", session_id=thread_id)
        deps = build_deps(self.tracer, settings.output_dir)
        self.run = PipeMindRun(build_main_graph(deps, saver), thread_id, tracer=self.tracer)
        self.lock = threading.RLock()
        self.worker: threading.Thread | None = None
        self.worker_active = False
        self.last_error: dict | None = None
        self.last_traceback: str | None = None
        self.worker_started_at: float | None = None
        self.worker_finished_at: float | None = None

    def state(self) -> dict:
        try:
            return self.run.state() or {}
        except Exception:
            return {}

    def pending(self) -> dict | None:
        try:
            return self.run.pending()
        except Exception:
            return None

    def active_stage(self) -> dict | None:
        active = self.tracer.active_span()
        if not active:
            return None
        # Resolve nested LLM/tool spans to the owning graph node for a meaningful UI label.
        records = {record.get("id"): record for record in self.tracer.tree()}
        current = active
        while current and current.get("parent_id"):
            parent = records.get(current.get("parent_id"))
            if not parent:
                break
            if parent.get("name") != "experiment_workflow_invocation":
                current = parent
            else:
                break
        return current

    def _launch(self, fn, *args, **kwargs):
        with self.lock:
            if self.worker_active:
                return False
            self.worker_active = True
            self.last_error = None
            self.last_traceback = None
            self.worker_started_at = time.time()
            self.worker_finished_at = None

        def target():
            try:
                fn(*args, **kwargs)
                # A normal return must either complete/fail the graph or pause at a human interrupt.
                current = self.state()
                if current.get("status") in {"running", "starting"} and self.pending() is None:
                    raise RuntimeError(
                        "The workflow worker returned while the graph was still marked as running "
                        "and no human approval checkpoint was pending."
                    )
            except BaseException as exc:
                # Capture failures outside guarded graph nodes too, including runtime/checkpoint errors.
                current = self.state()
                source = current.get("failed_node") or "workflow_runtime"
                structured = classify_workflow_error(source, exc)
                self.last_error = user_facing_error(structured.to_dict())
                self.last_traceback = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                try:
                    log_dir = settings.output_dir / self.experiment_id / "logs"
                    log_dir.mkdir(parents=True, exist_ok=True)
                    (log_dir / "workflow_runtime.log").write_text(self.last_traceback, encoding="utf-8")
                except Exception:
                    pass
            finally:
                self.worker_active = False
                self.worker_finished_at = time.time()
                try:
                    self.tracer.flush()
                except Exception:
                    pass

        self.worker = threading.Thread(target=target, daemon=True, name=f"pipemind-{self.experiment_id}")
        self.worker.start()
        return True

    def start(self):
        return self._launch(
            self.run.start,
            run_id=self.tracer.run_id,
            session_id=self.thread_id,
            experiment_id=self.experiment_id,
            csv_path=str(self.csv_path.resolve()),
            objective=self.objective,
        )

    def resume(self, answer: Any):
        return self._launch(self.run.resume, answer)

    def retry(self):
        return self._launch(self.run.retry_failed)


class PipeMindAppRuntime:
    """Small in-process runtime for the Streamlit demo; graph logic remains in PipeMind."""
    def __init__(self):
        self.output_dir = settings.output_dir if settings.output_dir.is_absolute() else ROOT / settings.output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "checkpoints.sqlite").parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.output_dir / "checkpoints.sqlite", check_same_thread=False)
        self.saver = SqliteSaver(self.conn)
        self.contexts: dict[str, ExperimentContext] = {}
        self.lock = threading.RLock()

    def create_experiment(self, uploaded_bytes: bytes, filename: str, objective: str) -> str:
        if not filename.lower().endswith(".csv"):
            raise ValueError("Please upload a CSV file.")
        if not objective.strip():
            raise ValueError("Please enter an experiment objective.")
        experiment_id = f"exp-{uuid.uuid4().hex[:8]}"
        thread_id = experiment_id
        exp_dir = self.output_dir / experiment_id
        exp_dir.mkdir(parents=True, exist_ok=True)
        csv_path = exp_dir / "input.csv"
        csv_path.write_bytes(uploaded_bytes)
        # Fail early on invalid/empty CSV before building expensive LLM clients.
        import pandas as pd
        frame = pd.read_csv(csv_path)
        if frame.empty or len(frame.columns) < 2:
            raise ValueError("The CSV must contain rows and at least two columns.")
        context = ExperimentContext(experiment_id, thread_id, csv_path, objective.strip(), self.saver)
        with self.lock:
            self.contexts[experiment_id] = context
        return experiment_id

    def get(self, experiment_id: str) -> ExperimentContext | None:
        return self.contexts.get(experiment_id)

    def list_experiments(self) -> list[dict]:
        items = []
        for exp_id, ctx in self.contexts.items():
            state = ctx.state()
            items.append({
                "experiment_id": exp_id,
                "status": state.get("status", "starting"),
                "objective": ctx.objective,
                "pending": ctx.pending(),
            })
        return sorted(items, key=lambda x: x["experiment_id"], reverse=True)

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass
