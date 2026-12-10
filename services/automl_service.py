"""Service adapter bridging HTTP requests to PipeMind's LangGraph + E2B AutoML engine."""
from __future__ import annotations

from contextlib import contextmanager
import io
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any
import uuid
import zipfile

from langgraph.checkpoint.sqlite import SqliteSaver

from agents.assessment.agent import AssessmentAgent
from agents.critic.agent import CriticAgent
from agents.planning.agent import PlanningAgent
from agents.reporting.pdf_agent import make_llm_call
from agents.reporting.pdf_report_service import PDFReportService
from agents.reporting.report_agent import ReportingAgent
from agents.reporting.report_generator import ReportGenerator
from config.settings import (
    ensure_runtime_directories,
    get_agent_max_tokens,
    settings,
    validate_or_raise,
)
from core.graph.deps import GraphDeps
from core.graph.main_graph import PipeMindRun, build_main_graph
from core.graph.nodes import retry_target
from services.analytics.tabular_ops import load_tabular_bytes
from services.execution.factory import create_execution_agent, create_optimization_planner
from services.llm.factory import create_chat_model
from services.logging_config import log_context
from services.registry.registry_service import RegistryService
from services.tracking.tracing import Tracer
from services.tracking.tracking_service import ExperimentTracking
from services.validation.input_validator import (
    ensure_within_directory,
    sanitize_identifier,
    validate_csv_input,
)

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def _thread_lock(thread_id: str):
    with _LOCKS_GUARD:
        lock = _THREAD_LOCKS.setdefault(thread_id, threading.Lock())
    with lock:
        yield


def _load_catalogs() -> dict[str, Any]:
    names = ("models", "preprocessing", "metrics", "splits", "optimization")
    return {n: json.loads((ROOT / "catalogs" / f"{n}.json").read_text(encoding="utf-8")) for n in names}


def _build_deps(*, experiment_id: str, run_id: str, thread_id: str) -> tuple[GraphDeps, Tracer]:
    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    catalogs = _load_catalogs()
    tracer = Tracer(experiment_id=experiment_id, run_id=run_id, session_id=thread_id)

    pdf_llm_call = None
    reporting_llm_error = None
    if settings.reporting_llm.provider and settings.reporting_llm.model:
        try:
            pdf_llm_call = make_llm_call(
                create_chat_model(settings.reporting_llm, max_tokens=get_agent_max_tokens("REPORTING", 8192))
            )
        except Exception as exc:
            reporting_llm_error = f"{type(exc).__name__}: {exc}"
            log.warning("Reporting LLM unavailable (%s); deterministic PDF fallback will be used.", reporting_llm_error)

    deps = GraphDeps(
        assessment=AssessmentAgent(
            llm=create_chat_model(settings.assessment_llm, max_tokens=get_agent_max_tokens("ASSESSMENT", 16000))
        ),
        planning=(lambda llm: PlanningAgent(phase1_llm=llm, phase2_llm=llm))(
            create_chat_model(settings.planning_llm, max_tokens=get_agent_max_tokens("PLANNING", 16000))
        ),
        execution=create_execution_agent(settings, tracer=tracer, output_dir=out),
        critic=CriticAgent(
            llm=create_chat_model(settings.critic_llm, max_tokens=get_agent_max_tokens("CRITIC", 12000)),
            metrics_catalog=catalogs["metrics"],
            optimization_catalog=catalogs["optimization"],
            model_catalog=catalogs["models"],
            preprocessing_catalog=catalogs["preprocessing"],
        ),
        optimization_planner=create_optimization_planner(settings, tracer=tracer),
        catalogs=catalogs,
        output_dir=out,
        tracking=ExperimentTracking(settings.tracking_dir),
        registry=RegistryService(out),
        reporting=ReportingAgent(
            ReportGenerator(),
            PDFReportService(
                llm_call=pdf_llm_call,
                llm_unavailable_reason=reporting_llm_error,
                mode=settings.pdf_agent_mode,
            ),
            output_dir=settings.reports_dir,
        ),
        tracer=tracer,
        max_revisions=settings.max_revisions,
        optimization_max_trainings=settings.optimization_max_trainings,
        random_state=settings.random_state,
    )
    return deps, tracer


def _map_workflow_stage(state: dict[str, Any], pending: dict[str, Any] | None) -> str:
    raw_status = str(state.get("status") or "").lower()
    if raw_status == "completed":
        return "Completed"
    if raw_status == "rejected":
        return "Cancelled"
    if raw_status == "failed":
        return "Failed"
    if pending is not None:
        return "AwaitingApproval"

    trace = state.get("trace") or []
    last = str(trace[-1]) if trace else ""
    if last in {"load_dataset", "data_cleaning", "data_profiling", "assessment"}:
        return "Assessing"
    if last in {"target_profiling", "planning_phase1", "planning_phase2", "plan_builder", "plan_validation"}:
        return "Planning"
    if last in {"baseline_execution", "revision_planning", "revision_execution", "optimization_planning", "candidate_generation", "optimization_execution"}:
        return "Executing"
    if last in {"rule_validation", "critic", "select_best_version", "optimization_assessment", "candidate_comparison", "final_result", "reporting", "registry"}:
        return "Evaluating"
    return "Pending"


def _serialize_snapshot(run: PipeMindRun, thread_id: str) -> dict[str, Any]:
    state = run.state() or {}
    pending = run.pending()
    if not state:
        raise FileNotFoundError(f"Experiment thread '{thread_id}' does not exist.")

    task_ctx = (state.get("task") or {}).get("task_context") or {}
    assessment = (state.get("task") or {}).get("assessment") or {}
    final_res = state.get("final_result")
    reporting = (state.get("reporting") or {}).get("report") or {}
    exp_id = str(state.get("experiment_id") or "")
    out_dir = Path(settings.output_dir).resolve()
    manifest: dict[str, Any] | None = None
    if exp_id:
        exp_dir = ensure_within_directory(out_dir / sanitize_identifier(exp_id, "experiment_id"), out_dir)
        manifest_path = exp_dir / "artifacts" / "final_model" / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                manifest = None

    workflow_error = state.get("workflow_error")
    errors = state.get("errors") or []
    trace = [str(t) for t in (state.get("trace") or [])]

    return {
        "thread_id": thread_id,
        "experiment_id": exp_id,
        "run_id": state.get("run_id"),
        "raw_status": state.get("status"),
        "stage": _map_workflow_stage(state, pending),
        "current_node": trace[-1] if trace else None,
        "failed_node": state.get("failed_node"),
        "can_retry": retry_target(state) is not None,
        "task_type": task_ctx.get("task_type") or assessment.get("task_type"),
        "target_column": task_ctx.get("target_column") or assessment.get("target_column"),
        "objective": task_ctx.get("objective") or state.get("user_objective"),
        "pending_interrupt": pending,
        "validation": state.get("validation"),
        "optimization": {
            "assessment": (state.get("optimization") or {}).get("assessment"),
            "outcome": (state.get("optimization") or {}).get("outcome"),
            "approved": (state.get("optimization") or {}).get("approved"),
        },
        "final_result": final_res,
        "manifest": manifest,
        "report": reporting,
        "trace": trace,
        "errors": errors,
        "workflow_error": workflow_error,
    }


def start_experiment_workflow(
    *,
    experiment_id: str,
    thread_id: str,
    objective: str,
    file_bytes: bytes,
    filename: str,
) -> dict[str, Any]:
    ensure_runtime_directories(settings)
    validate_or_raise(settings, require_e2b=True, require_llms=True)

    safe_exp = sanitize_identifier(experiment_id, "experiment_id")
    safe_thread = sanitize_identifier(thread_id, "thread_id")
    if not objective or not objective.strip():
        raise ValueError("ML objective must not be empty.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    with _thread_lock(safe_thread):
        conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
        try:
            deps, tracer = _build_deps(experiment_id=safe_exp, run_id=run_id, thread_id=safe_thread)
            run = PipeMindRun(build_main_graph(deps, SqliteSaver(conn)), safe_thread, tracer=tracer)
            existing = run.state()
            if existing:
                return _serialize_snapshot(run, safe_thread)

            uploads_root = Path(settings.uploads_dir).resolve()
            uploads_root.mkdir(parents=True, exist_ok=True)
            csv_dest = ensure_within_directory(uploads_root / f"automl_{safe_thread}.csv", uploads_root)

            df = load_tabular_bytes(file_bytes, filename)
            df.to_csv(csv_dest, index=False)
            validate_csv_input(csv_dest, limits=settings.dataset_limits, allowed_roots=[uploads_root])

            with log_context(experiment_id=safe_exp, thread_id=safe_thread, run_id=run_id):
                run.start(
                    run_id=run_id,
                    session_id=safe_thread,
                    experiment_id=safe_exp,
                    csv_path=str(csv_dest),
                    objective=objective.strip(),
                )
                tracer.flush()
                return _serialize_snapshot(run, safe_thread)
        finally:
            conn.close()


def resume_experiment_workflow(
    *,
    thread_id: str,
    decision: Any = None,
    do_retry: bool = False,
) -> dict[str, Any]:
    ensure_runtime_directories(settings)
    validate_or_raise(settings, require_e2b=True, require_llms=True)
    safe_thread = sanitize_identifier(thread_id, "thread_id")
    out = Path(settings.output_dir)

    with _thread_lock(safe_thread):
        conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
        try:
            # Inspect saved IDs before building deps
            peek = PipeMindRun(build_main_graph(_peek_deps(out), SqliteSaver(conn)), safe_thread)
            existing = peek.state()
            if not existing:
                raise FileNotFoundError(f"Experiment thread '{safe_thread}' was not found.")
            exp_id = str(existing.get("experiment_id") or f"exp-{safe_thread}")
            run_id = str(existing.get("run_id") or f"run-{uuid.uuid4().hex[:8]}")

            deps, tracer = _build_deps(experiment_id=exp_id, run_id=run_id, thread_id=safe_thread)
            run = PipeMindRun(build_main_graph(deps, SqliteSaver(conn)), safe_thread, tracer=tracer)
            with log_context(experiment_id=exp_id, thread_id=safe_thread, run_id=run_id):
                if do_retry and existing.get("status") == "failed" and run.can_retry():
                    run.retry_failed()
                elif run.pending() is not None and decision is not None:
                    run.resume(decision)
                tracer.flush()
                return _serialize_snapshot(run, safe_thread)
        finally:
            conn.close()


def _peek_deps(out: Path) -> GraphDeps:
    # Minimal placeholder GraphDeps strictly for inspecting LangGraph checkpoints without instantiating LLMs/E2B.
    return GraphDeps(
        assessment=None,  # type: ignore[arg-type]
        planning=None,    # type: ignore[arg-type]
        execution=None,   # type: ignore[arg-type]
        critic=None,      # type: ignore[arg-type]
        optimization_planner=None,
        catalogs=_load_catalogs(),
        output_dir=out,
        tracer=Tracer(experiment_id="peek", run_id="peek"),
    )


def get_experiment_snapshot(thread_id: str) -> dict[str, Any]:
    safe_thread = sanitize_identifier(thread_id, "thread_id")
    out = Path(settings.output_dir)
    if not (out / "checkpoints.sqlite").is_file():
        raise FileNotFoundError(f"Experiment thread '{safe_thread}' was not found.")
    conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
    try:
        run = PipeMindRun(build_main_graph(_peek_deps(out), SqliteSaver(conn)), safe_thread)
        return _serialize_snapshot(run, safe_thread)
    finally:
        conn.close()


def get_experiment_logs(thread_id: str) -> dict[str, Any]:
    snap = get_experiment_snapshot(thread_id)
    run_id = snap.get("run_id")
    records = []
    if run_id:
        try:
            records = ExperimentTracking(settings.tracking_dir).read_run(str(run_id))
        except Exception as exc:
            log.warning("Could not read tracking records for run %s: %s", run_id, exc)
    return {
        "thread_id": snap["thread_id"],
        "experiment_id": snap["experiment_id"],
        "stage": snap["stage"],
        "current_node": snap["current_node"],
        "trace": snap["trace"],
        "errors": snap["errors"],
        "workflow_error": snap["workflow_error"],
        "tracking_records": records,
    }


def get_experiment_artifact(thread_id: str, artifact_kind: str) -> tuple[bytes, str, str]:
    """Return (bytes, media_type, download_filename) for an exported experiment artifact."""
    snap = get_experiment_snapshot(thread_id)
    exp_id = sanitize_identifier(snap["experiment_id"], "experiment_id")
    out_root = Path(settings.output_dir).resolve()
    exp_dir = ensure_within_directory(out_root / exp_id, out_root)
    final_dir = exp_dir / "artifacts" / "final_model"

    kind = artifact_kind.strip().lower()
    if kind == "model":
        target = ensure_within_directory(final_dir / "model.pkl", final_dir)
        if not target.is_file():
            raise FileNotFoundError("model.pkl has not been exported yet.")
        return target.read_bytes(), "application/octet-stream", f"{exp_id}_model.pkl"

    if kind == "manifest":
        target = ensure_within_directory(final_dir / "manifest.json", final_dir)
        if not target.is_file():
            raise FileNotFoundError("manifest.json has not been exported yet.")
        return target.read_bytes(), "application/json", f"{exp_id}_manifest.json"

    if kind == "results":
        target = ensure_within_directory(final_dir / "results.json", final_dir)
        if not target.is_file():
            raise FileNotFoundError("results.json has not been exported yet.")
        return target.read_bytes(), "application/json", f"{exp_id}_results.json"

    if kind == "bundle":
        if not final_dir.is_dir():
            raise FileNotFoundError("Final model bundle directory does not exist.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(final_dir.iterdir()):
                if item.is_file():
                    ensure_within_directory(item, final_dir)
                    zf.write(item, arcname=item.name)
        return buf.getvalue(), "application/zip", f"{exp_id}_final_model_bundle.zip"

    report = snap.get("report") or {}
    reports_root = Path(settings.reports_dir).resolve()
    if kind in {"report_pdf", "report_md"}:
        key = "pdf_path" if kind == "report_pdf" else "markdown_path"
        raw_path = report.get(key)
        if not raw_path:
            raise FileNotFoundError(f"Report artifact '{key}' is not available.")
        candidate = Path(str(raw_path)).resolve()
        # Allow either within experiment_dir or reports_dir
        try:
            ensure_within_directory(candidate, reports_root)
        except ValueError:
            ensure_within_directory(candidate, out_root)
        if not candidate.is_file():
            raise FileNotFoundError(f"Report file missing on disk: {candidate.name}")
        media = "application/pdf" if kind == "report_pdf" else "text/markdown"
        ext = "pdf" if kind == "report_pdf" else "md"
        return candidate.read_bytes(), media, f"{exp_id}_report.{ext}"

    raise ValueError(f"Unsupported artifact kind '{artifact_kind}'.")


def _final_model_dir_for_thread(thread_id: str) -> tuple[str, Path, Path]:
    snap = get_experiment_snapshot(thread_id)
    exp_id = sanitize_identifier(snap["experiment_id"], "experiment_id")
    out_root = Path(settings.output_dir).resolve()
    exp_dir = ensure_within_directory(out_root / exp_id, out_root)
    final_dir = ensure_within_directory(exp_dir / "artifacts" / "final_model", exp_dir)
    return exp_id, out_root, final_dir


def validate_experiment_artifact(thread_id: str) -> dict[str, Any]:
    """Validate exported model.pkl, manifest, versions, and smoke-test inference."""
    from services.registry.artifact_validator import validate_exported_artifact

    exp_id, out_root, final_dir = _final_model_dir_for_thread(thread_id)
    res = validate_exported_artifact(final_dir, allowed_root=out_root)
    return {
        "valid": res.valid,
        "experiment_id": exp_id,
        "model_id": res.model_id,
        "algorithm": res.algorithm,
        "task_type": res.task_type,
        "target_column": res.target_column,
        "expected_features": list(res.expected_features),
        "sample_predictions": res.predictions,
        "probabilities_shape": list(res.probabilities_shape) if res.probabilities_shape else None,
        "version_warnings": res.version_warnings,
        "version_errors": res.version_errors,
        "errors": res.errors,
    }


def predict_with_exported_model(thread_id: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    """Run batch or single-row inference against an exported AutoML final_model/model.pkl."""
    import joblib
    import pandas as pd

    if not records:
        raise ValueError("At least one input record is required for prediction.")
    if len(records) > 1000:
        raise ValueError("Batch prediction is limited to 1,000 records per request.")

    exp_id, _out_root, final_dir = _final_model_dir_for_thread(thread_id)
    model_path = ensure_within_directory(final_dir / "model.pkl", final_dir)
    if not model_path.is_file():
        raise FileNotFoundError("Exported model.pkl is not available for this experiment.")

    manifest: dict[str, Any] = {}
    manifest_path = ensure_within_directory(final_dir / "manifest.json", final_dir)
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    model_cfg: dict[str, Any] = {}
    cfg_path = ensure_within_directory(final_dir / "model_config.json", final_dir)
    if cfg_path.is_file():
        model_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    model = joblib.load(model_path)
    df = pd.DataFrame(records)

    expected_cols = (
        list(model_cfg.get("selected_features") or [])
        or list(manifest.get("selected_features") or [])
        or (list(getattr(model, "feature_names_in_", [])) if hasattr(model, "feature_names_in_") else [])
    )
    if expected_cols:
        missing = [c for c in expected_cols if c not in df.columns]
        if missing:
            raise ValueError(f"Missing required feature column(s): {', '.join(missing)}")
        df = df[expected_cols]

    raw_preds = model.predict(df)
    predictions = [
        p.item() if hasattr(p, "item") else p
        for p in raw_preds
    ]

    probabilities: list[dict[str, float]] | None = None
    if hasattr(model, "predict_proba"):
        try:
            proba = model.predict_proba(df)
            classes = [c.item() if hasattr(c, "item") else c for c in getattr(model, "classes_", range(proba.shape[1]))]
            probabilities = [
                {str(cls): round(float(val), 6) for cls, val in zip(classes, row)}
                for row in proba
            ]
        except Exception:
            probabilities = None

    return {
        "experiment_id": exp_id,
        "thread_id": thread_id,
        "model_id": manifest.get("model_id") or model_cfg.get("model_id"),
        "algorithm": manifest.get("algorithm") or model_cfg.get("algorithm"),
        "task_type": manifest.get("task_type") or model_cfg.get("task_type"),
        "target_column": manifest.get("target_column") or model_cfg.get("target_column"),
        "feature_columns": expected_cols or [str(c) for c in df.columns],
        "count": len(predictions),
        "predictions": predictions,
        "probabilities": probabilities,
    }


def get_capabilities_metadata() -> dict[str, Any]:
    """Return safe public metadata describing available PipeMind analytical & AutoML capabilities."""
    from config.settings import validate_startup_config

    catalogs = _load_catalogs()
    models_cat = catalogs.get("models") or {}
    exec_support = models_cat.get("_execution_support") or {}
    metrics_cat = catalogs.get("metrics") or {}
    pre_cat = catalogs.get("preprocessing") or {}

    automl_ready = len(validate_startup_config(settings, require_e2b=True, require_llms=True)) == 0
    llm_ready = any(
        settings.get_provider_config(cfg.provider).api_key
        for cfg in (settings.reporting_llm, settings.assessment_llm, settings.planning_llm)
        if cfg.provider
    )
    e2b_ready = bool(settings.e2b.api_key)

    return {
        "service_version": "1.0.0",
        "supported_file_formats": [".csv", ".xlsx", ".xls"],
        "limits": {
            "max_file_size_bytes": settings.dataset_limits.max_file_size_bytes,
            "max_rows": settings.dataset_limits.max_rows,
            "max_columns": settings.dataset_limits.max_columns,
            "max_prediction_records": 1000,
        },
        "runtime_availability": {
            "automl_configured": automl_ready,
            "e2b_configured": e2b_ready,
            "llm_configured": llm_ready,
            "streaming_chat": True,
        },
        "cleaning_operations": [
            {"id": "remove_duplicates", "label": "Remove duplicate rows", "strategies": []},
            {
                "id": "handle_missing_values",
                "label": "Handle missing values",
                "strategies": ["drop", "fill_mean", "fill_median", "fill_mode", "fill_value"],
            },
            {"id": "normalize_whitespace", "label": "Normalize whitespace", "strategies": []},
            {"id": "convert_types", "label": "Convert column data type", "strategies": ["numeric", "integer", "datetime", "string"]},
        ],
        "metric_types": ["numeric_summary", "group_aggregation", "group_counts", "correlation"],
        "anomaly_methods": ["iqr", "zscore"],
        "forecasting_models": ["linear_trend", "naive_last", "damped_trend"],
        "automl": {
            "supported_tasks": [k for k, v in exec_support.items() if v is True],
            "algorithms_by_task": {
                task: list(algos.keys())
                for task, algos in models_cat.items()
                if not task.startswith("_") and isinstance(algos, dict)
            },
            "metrics_by_task": {
                task: (cfg.get("primary_candidates") or [])
                for task, cfg in metrics_cat.items()
                if isinstance(cfg, dict)
            },
            "preprocessing_steps": pre_cat.get("ordering") or [],
            "max_optimization_trainings": settings.optimization_max_trainings,
        },
        "capabilities": [
            {
                "id": "profiling_quality",
                "name": "Dataset Profiling & Quality Audit",
                "category": "data_intelligence",
                "available": True,
                "execution_mode": "sync",
                "description": "Infer column types, semantic roles, statistics, missing values, duplicates, and quality score.",
            },
            {
                "id": "data_preview",
                "name": "Paginated Data Preview",
                "category": "data_intelligence",
                "available": True,
                "execution_mode": "sync",
                "description": "Inspect paginated rows and inferred column types directly from the stored dataset.",
            },
            {
                "id": "data_cleaning",
                "name": "Versioned Data Cleaning Plans",
                "category": "data_intelligence",
                "available": True,
                "execution_mode": "sync",
                "description": "Preview and execute duplicate removal, missing value imputation, whitespace normalization, and type conversion.",
            },
            {
                "id": "exploratory_metrics",
                "name": "Dynamic Metrics & Correlation",
                "category": "analysis",
                "available": True,
                "execution_mode": "sync",
                "description": "Compute numeric summaries, grouped aggregations, counts, and pairwise correlation matrices.",
            },
            {
                "id": "distributions",
                "name": "Distribution & Frequency Analysis",
                "category": "analysis",
                "available": True,
                "execution_mode": "sync",
                "description": "Generate numeric histograms, quartiles, skewness, and categorical frequency tables.",
            },
            {
                "id": "anomalies",
                "name": "Outlier & Anomaly Detection",
                "category": "analysis",
                "available": True,
                "execution_mode": "sync",
                "description": "Detect statistical outliers using IQR or z-score thresholds.",
            },
            {
                "id": "forecasting",
                "name": "Monthly Time-Series Forecasting",
                "category": "machine_learning",
                "available": True,
                "execution_mode": "sync",
                "description": "Rolling-origin backtested forecasting with 90% nominal prediction intervals and pattern detection.",
            },
            {
                "id": "automl",
                "name": "Autonomous Multi-Agent AutoML",
                "category": "machine_learning",
                "available": automl_ready,
                "execution_mode": "async_job",
                "description": "End-to-end assessment, planning, E2B sandbox training, critic review, optimization, and export.",
            },
            {
                "id": "model_inference",
                "name": "Exported Model Prediction & Validation",
                "category": "machine_learning",
                "available": True,
                "execution_mode": "sync",
                "description": "Run single or batch predictions and artifact validation on exported AutoML models.",
            },
            {
                "id": "copilot_chat",
                "name": "AI Copilot (Streaming Markdown)",
                "category": "ai_assistant",
                "available": True,
                "execution_mode": "stream",
                "description": "Evidence-grounded conversational assistant with streaming Markdown responses.",
            },
            {
                "id": "reports",
                "name": "Executive HTML, JSON & PDF Reports",
                "category": "outputs",
                "available": True,
                "execution_mode": "sync",
                "description": "Generate downloadable HTML, JSON, and ReportLab PDF reports with grounded AI insights.",
            },
        ],
    }


def run_sandbox_preflight_check() -> dict[str, Any]:
    """Run E2B sandbox connectivity and library version parity preflight check."""
    from services.execution.sandbox_preflight import run_preflight
    from services.execution.sandbox_session import E2BSandboxSession

    validate_or_raise(settings, require_e2b=True, require_llms=False)
    session = E2BSandboxSession(settings)
    try:
        report = run_preflight(session)
        return {
            "ok": report.ok,
            "missing_libraries": list(report.missing),
            "version_mismatches": list(report.mismatches),
            "local_versions": report.local_versions,
            "sandbox_versions": report.sandbox_versions,
        }
    finally:
        session.close()
