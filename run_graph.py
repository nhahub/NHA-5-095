from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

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
from services.execution.factory import create_execution_agent, create_optimization_planner
from services.llm.factory import create_chat_model
from services.logging_config import configure_logging, log_context
from services.registry.registry_service import RegistryService
from services.tracking.tracing import Tracer
from services.tracking.tracking_service import ExperimentTracking
from services.validation.input_validator import sanitize_identifier, validate_csv_input

log = logging.getLogger(__name__)


def load_catalogs() -> dict:
    names = ("models", "preprocessing", "metrics", "splits", "optimization")
    return {n: json.loads((ROOT / "catalogs" / f"{n}.json").read_text(encoding="utf-8")) for n in names}


def ask(payload: dict):
    kind = payload["kind"]
    if kind == "clarification":
        print(f"\n[{payload['stage']}] PipeMind needs clarification:")
        return [input(f"  {q}\n  > ").strip() for q in payload["questions"]]
    if kind == "assessment_approval":
        print("\n=== ASSESSMENT ===")
        for k in ("objective", "task_type", "target_column", "target_source", "excluded_columns"):
            print(f"{k:16}: {payload.get(k)}")
        if input("Approve objective + task + target together? [y/n]: ").lower().startswith("y"):
            return {"approved": True}
        return {"approved": False, "correction": input("What should be corrected? ").strip()}
    if kind == "optimization_approval":
        print("\n=== OPTIONAL OPTIMIZATION ===")
        print(f"Eligible models: {payload['eligible_models']}  (max {payload['max_trainings']} extra trainings in total)")
        for m, ev in payload["evidence"].items():
            print(f"  {m}: {ev}")
        return {"approved": input("Run one bounded optimization round? [y/n]: ").lower().startswith("y")}
    if kind == "final_approval":
        f = payload["final_result"]
        test_value = f.get("best_test_metric_value")
        print(
            f"\n=== FINAL RESULT ({f['source']}) ===\nBest: {f['best_model_name']}  {f['primary_metric']}: "
            f"validation={f['best_metric_value']:.4f}"
            + (f"  test={test_value:.4f}" if test_value is not None else "")
            + f"  critic={payload['critic_verdict']}"
        )
        if payload.get("critic_warning"):
            print(f"\n!!! WARNING: {payload['critic_warning']}\n")
        return {"approved": input("Approve and generate the report? [y/n]: ").lower().startswith("y")}
    raise ValueError(f"Unknown interrupt: {kind}")


def _max_tokens(agent: str, default: int) -> int:
    return get_agent_max_tokens(agent, default)


def format_failure(state: dict, thread: str, csv: str = "<csv>", objective: str = "<objective>") -> str:
    """Readable failure summary: what failed, why, and how to continue (completed work is kept)."""
    from core.contracts.workflow_error import recovery_hint
    from core.graph.nodes import retry_target

    err = state.get("workflow_error") or {}
    lines = [
        "",
        "Run failed.",
        f"  Failed step : {err.get('source_node') or state.get('failed_node') or 'unknown'}",
        f"  Error       : {err.get('error_code', 'UNKNOWN')} - {str(err.get('message', ''))[:300]}",
        f"  What to do  : {recovery_hint(err)}",
    ]
    if retry_target(state):
        lines.append(
            f"  Then resume : python run_graph.py {csv} \"{objective}\" --thread {thread}   "
            f"(continues from '{retry_target(state)}'; completed steps are NOT redone)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run or resume a PipeMind tabular AutoML experiment.")
    ap.add_argument("csv", nargs="?", help="Path to the input CSV dataset.")
    ap.add_argument("objective", nargs="?", help="Machine-learning objective description.")
    ap.add_argument("--thread", help="Existing thread ID to resume or custom thread ID to assign.")
    ap.add_argument("--no-retry", action="store_true", help="When resuming a failed thread, only show its status.")
    ap.add_argument("--validate-config", action="store_true", help="Validate environment configuration and exit.")
    args = ap.parse_args(argv)

    configure_logging(
        level=settings.logging.level,
        log_format=settings.logging.format,
        log_dir=settings.logging.log_dir,
        log_to_file=settings.logging.log_to_file,
    )
    ensure_runtime_directories(settings)

    if args.validate_config:
        try:
            validate_or_raise(settings, require_e2b=True, require_llms=True)
            print("Configuration valid.")
            return 0
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    if not args.csv or not args.objective:
        ap.error("csv and objective are required unless --validate-config is passed.")

    try:
        validate_or_raise(settings, require_e2b=True, require_llms=True)
    except ValueError as exc:
        log.error("Startup configuration validation failed: %s", exc)
        print(str(exc), file=sys.stderr)
        return 2

    if args.thread:
        thread = sanitize_identifier(args.thread, "thread")
    else:
        thread = f"exp-{uuid.uuid4().hex[:8]}"

    experiment_id = f"exp-{uuid.uuid4().hex[:8]}"
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    from services.monitoring.metrics import start_metrics_server
    start_metrics_server()

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    tracer = Tracer(experiment_id=experiment_id, run_id=run_id, session_id=thread)
    catalogs = load_catalogs()

    if settings.e2b.api_key and settings.sandbox_preflight:
        from services.execution.sandbox_preflight import run_preflight
        from services.execution.sandbox_session import E2BSandboxSession

        report = run_preflight(
            E2BSandboxSession(
                api_key=settings.e2b.api_key,
                template_id=settings.e2b.template_id,
                timeout=min(settings.e2b.timeout, 120),
            ),
            template_id=settings.e2b.template_id,
        )
        print(report.render())
        if report.fatal:
            print(
                "\nStopping before the run starts. Fix the sandbox template (docs/E2B_DEPLOYMENT.md) "
                "or set SANDBOX_PREFLIGHT=0 to skip this check."
            )
            return 2

    pdf_llm_call = None
    reporting_llm_error = None
    if settings.reporting_llm.provider and settings.reporting_llm.model:
        try:
            pdf_llm_call = make_llm_call(
                create_chat_model(settings.reporting_llm, max_tokens=_max_tokens("REPORTING", 8192))
            )
        except Exception as exc:
            # A Reporting LLM failure must not prevent the deterministic PDF fallback.
            reporting_llm_error = f"{type(exc).__name__}: {exc}"
            log.warning("Reporting LLM unavailable (%s); deterministic PDF fallback will be used.", reporting_llm_error)
    else:
        missing = []
        if not settings.reporting_llm.provider:
            missing.append("REPORTING_LLM_PROVIDER")
        if not settings.reporting_llm.model:
            missing.append("REPORTING_LLM_MODEL")
        reporting_llm_error = "Missing .env setting(s): " + ", ".join(missing)

    deps = GraphDeps(
        assessment=AssessmentAgent(llm=create_chat_model(settings.assessment_llm, max_tokens=_max_tokens("ASSESSMENT", 16000))),
        planning=(lambda llm: PlanningAgent(phase1_llm=llm, phase2_llm=llm))(
            create_chat_model(settings.planning_llm, max_tokens=_max_tokens("PLANNING", 16000))
        ),
        execution=create_execution_agent(settings, tracer=tracer, output_dir=out),
        critic=CriticAgent(
            llm=create_chat_model(settings.critic_llm, max_tokens=_max_tokens("CRITIC", 12000)),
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

    conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
    saver = SqliteSaver(conn)
    try:
        run = PipeMindRun(build_main_graph(deps, saver), thread, tracer=tracer)
        existing_state = run.state()
        if existing_state:
            persisted_exp = existing_state.get("experiment_id", experiment_id)
            persisted_run = existing_state.get("run_id", run_id)
            persisted_thread = existing_state.get("session_id", thread)
            tracer.experiment_id = persisted_exp
            tracer.run_id = persisted_run
            tracer.session_id = persisted_thread
            with log_context(experiment_id=persisted_exp, thread_id=thread, run_id=persisted_run):
                print(f"Resuming thread {thread} (experiment {persisted_exp})")
                log.info("Resuming existing thread %s with persisted experiment_id=%s", thread, persisted_exp)
                persisted_csv = (existing_state.get("dataset") or {}).get("csv_path")
                if persisted_csv and Path(args.csv).resolve() != Path(persisted_csv).resolve():
                    log.warning("CLI csv argument differs from persisted dataset %s; using persisted dataset.", persisted_csv)
                    print(f"Note: keeping persisted dataset for thread {thread}: {persisted_csv}")
                if existing_state.get("status") == "failed" and not args.no_retry and run.can_retry():
                    failed_at = existing_state.get("failed_node") or (existing_state.get("workflow_error") or {}).get("source_node")
                    print(f"Previous run failed at '{failed_at}' - retrying that step; completed steps are kept.")
                    run.retry_failed()
                while (payload := run.pending()) is not None:
                    run.resume(ask(payload))
                st = run.state()
        else:
            csv_info = validate_csv_input(args.csv, limits=settings.dataset_limits)
            with log_context(experiment_id=experiment_id, thread_id=thread, run_id=run_id):
                log.info(
                    "Starting new workflow: csv=%s (%d rows, %d cols)",
                    csv_info.path.name,
                    csv_info.row_count,
                    csv_info.column_count,
                )
                run.start(
                    run_id=run_id,
                    session_id=thread,
                    experiment_id=experiment_id,
                    csv_path=str(csv_info.path),
                    objective=args.objective,
                )
                while (payload := run.pending()) is not None:
                    run.resume(ask(payload))
                st = run.state()
    finally:
        conn.close()

    tracer.flush()
    print(f"\nStatus: {st.get('status')}  (thread {thread})")
    for e in st.get("errors", []):
        print("ERROR:", e)
    if st.get("status") == "failed":
        print(format_failure(st, thread, args.csv, args.objective))
    return 0 if st.get("status") in {"completed", "rejected"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
