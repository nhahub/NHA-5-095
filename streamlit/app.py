from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from application.streamlit_runtime import PipeMindAppRuntime
from config.settings import settings

st.set_page_config(
    page_title="PipeMind | AutoML Workspace",
    page_icon=str(ROOT / "ui_assets" / "pipemind_favicon.webp"),
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Inter:wght@400;500;600;700&display=swap');
:root {
  --brand:#684126; --brand-dark:#482B19; --brand-mid:#8B6245;
  --brand-soft:#F1E8E0; --brand-pale:#FAF7F4; --canvas:#FCFAF8;
  --ink:#34271F; --muted:#85776D; --line:#E9DED5;
}
.stApp { background:var(--canvas); color:var(--ink); font-family:'DM Sans','Inter',sans-serif; }
[data-testid="stSidebar"] { background:var(--brand-pale); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top:1.15rem; }
.block-container { max-width:1240px; padding-top:1.45rem; padding-bottom:3rem; }
h1,h2,h3 { color:var(--ink); letter-spacing:-.03em; }
div.stButton > button, div.stDownloadButton > button {
  border-radius:12px; border:1px solid var(--line); background:#fff; color:var(--ink);
  font-weight:600; min-height:2.55rem; transition:all .18s ease;
}
div.stButton > button[kind="primary"], div.stDownloadButton > button[kind="primary"] {
  background:var(--brand); color:#fff; border-color:var(--brand);
}
div.stButton > button:hover, div.stDownloadButton > button:hover { border-color:var(--brand-mid); color:var(--brand); transform:translateY(-1px); }
div.stButton > button[kind="primary"]:hover { background:var(--brand-dark); color:#fff; }
[data-testid="stChatMessage"] { background:#fff; border:1px solid var(--line); border-radius:18px; padding:1rem; }
[data-testid="stMetric"] { background:#fff; border:1px solid var(--line); padding:14px 16px; border-radius:15px; }
[data-testid="stFileUploader"] { background:#fff; border:1px dashed #B9967E; border-radius:16px; padding:10px; }
.pill { display:inline-block; padding:4px 10px; border-radius:99px; background:var(--brand-soft); color:var(--brand); font-size:12px; font-weight:700; }
.small-muted { color:var(--muted); font-size:13px; }
.brand-rule { height:3px; width:74px; border-radius:99px; background:linear-gradient(90deg,var(--brand-dark),#C6A58E,transparent); margin:10px 0 18px; transform-origin:left; animation:brandSweep 2.8s ease-in-out infinite; }
@keyframes brandSweep { 0%,100% { transform:scaleX(.55); opacity:.65; } 50% { transform:scaleX(1); opacity:1; } }
.status-running { color:#8B5B1F; background:#F7EEDC; }
.status-completed { color:#426A45; background:#E8F1E6; }
.status-start { color:var(--brand); background:var(--brand-soft); }
.live-stage { display:flex; align-items:center; gap:11px; margin:14px 0 18px; padding:13px 16px; border:1px solid var(--line); border-radius:14px; background:#fff; color:var(--ink); }
.live-dot { width:10px; height:10px; flex:0 0 10px; border-radius:50%; background:var(--brand-mid); box-shadow:0 0 0 0 rgba(139,98,69,.35); animation:stagePulse 1.6s ease-out infinite; }
.workflow-item { display:flex; align-items:center; gap:9px; padding:7px 3px; color:var(--muted); font-size:13px; }
.workflow-item.done { color:var(--brand); font-weight:600; }
.workflow-item.active { color:var(--brand-dark); font-weight:700; background:var(--brand-soft); border-radius:9px; padding-left:9px; }
.workflow-check { display:inline-flex; align-items:center; justify-content:center; width:17px; height:17px; border-radius:50%; background:#E7EFE4; color:#426A45; font-size:12px; font-weight:800; }
.workflow-pending { width:17px; text-align:center; color:#B7A99E; font-size:17px; }
@keyframes stagePulse { 0% { box-shadow:0 0 0 0 rgba(139,98,69,.35); opacity:1; } 70% { box-shadow:0 0 0 9px rgba(139,98,69,0); opacity:.8; } 100% { box-shadow:0 0 0 0 rgba(139,98,69,0); opacity:1; } }
.artifact-card { border:1px solid var(--line); border-radius:14px; padding:12px 14px; background:#fff; }
hr { border-color:var(--line); }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_runtime():
    return PipeMindAppRuntime()


runtime = get_runtime()
logo_path = ROOT / "ui_assets" / "pipemind_logo.webp"

with st.sidebar:
    if logo_path.exists():
        st.image(str(logo_path), width='stretch')
    st.markdown('<div class="brand-rule"></div>', unsafe_allow_html=True)
    st.markdown('<span class="pill">AUTOMATED ML WORKSPACE</span>', unsafe_allow_html=True)
    st.markdown("### Workspace")
    if st.button("＋  New experiment", width='stretch', type="primary"):
        st.session_state.active_experiment = None
        st.session_state.page = "new"
        st.rerun()
    st.markdown("---")
    page_choice = st.radio(
        "Navigation",
        ["Experiment", "Artifacts"],
        index=1 if st.session_state.get("page") == "artifacts" else 0,
        label_visibility="collapsed",
    )
    if page_choice == "Artifacts":
        st.session_state.page = "artifacts"
    elif st.session_state.get("page") == "artifacts":
        st.session_state.page = "experiment" if st.session_state.get("active_experiment") else "new"

    active_id = st.session_state.get("active_experiment")
    active_ctx = runtime.get(active_id) if active_id else None
    st.markdown("---")
    st.caption("PipeMind · MLOps")

# Header
col1, col2 = st.columns([4, 1])
with col1:
    st.markdown("## PipeMind workspace")
    st.markdown('<div class="small-muted">Explore data, guide the workflow, and collect your final model.</div><div class="brand-rule"></div>', unsafe_allow_html=True)

page = st.session_state.get("page", "new")
if "active_experiment" not in st.session_state:
    st.session_state.active_experiment = None

if page == "new" or not st.session_state.active_experiment:
    st.markdown("### Start a new experiment")
    st.markdown("Upload a tabular dataset and tell PipeMind what you want to predict.")
    with st.container(border=True):
        uploaded = st.file_uploader("Dataset (CSV)", type=["csv"], help="Upload a CSV file with a header row.")
        objective = st.text_area(
            "What would you like PipeMind to do?",
            placeholder="Example: Predict customer churn using the available customer features.",
            height=95,
        )
        start_col, hint_col = st.columns([1, 3])
        with start_col:
            start_clicked = st.button("Run PipeMind", type="primary", width='stretch', disabled=not (uploaded and objective.strip()))
        with hint_col:
            st.markdown('<div class="small-muted" style="padding:10px 0">Your existing LangGraph agents and approval checkpoints will handle the workflow.</div>', unsafe_allow_html=True)
        if start_clicked:
            try:
                exp_id = runtime.create_experiment(uploaded.getvalue(), uploaded.name, objective)
                st.session_state.active_experiment = exp_id
                st.session_state.page = "experiment"
                ctx = runtime.get(exp_id)
                if not ctx.start():
                    st.error("This experiment is already running.")
                st.success(f"Experiment created: {exp_id}")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not start experiment: {exc}")
    st.markdown("#### Recent experiments")
    for item in runtime.list_experiments():
        c1, c2, c3 = st.columns([3, 2, 1])
        c1.write(item["experiment_id"])
        c2.caption(item["status"])
        if c3.button("Open", key=f"open_{item['experiment_id']}"):
            st.session_state.active_experiment = item["experiment_id"]
            st.session_state.page = "experiment"
            st.rerun()
    st.stop()

if page == "artifacts":
    st.markdown("## Artifacts")
    st.markdown('<div class="small-muted">Generated models, reports, and experiment outputs.</div><div class="brand-rule"></div>', unsafe_allow_html=True)
    experiments = runtime.list_experiments()
    selected_ids = [x["experiment_id"] for x in experiments]
    if not selected_ids:
        st.info("No experiments or artifacts are available yet.")
    else:
        current = st.session_state.get("active_experiment")
        default_index = selected_ids.index(current) if current in selected_ids else 0
        selected_exp = st.selectbox("Experiment", selected_ids, index=default_index)
        exp_ctx = runtime.get(selected_exp)
        exp_state = exp_ctx.state() if exp_ctx else {}
        exp_dir = runtime.output_dir / selected_exp
        artifact_root = exp_dir / "artifacts" / "final_model"
        candidate_files = []
        if artifact_root.exists():
            candidate_files.extend(p for p in artifact_root.rglob("*") if p.is_file())
        reports_dir = exp_dir / "reports"
        if reports_dir.exists():
            candidate_files.extend(p for p in reports_dir.rglob("*") if p.is_file())
        report_info = (exp_state.get("reporting") or {}).get("report") or {}
        for report_key in ("markdown_path", "pdf_path", "pdf_log_path"):
            report_value = report_info.get(report_key)
            if report_value:
                report_path = Path(report_value)
                if not report_path.is_absolute():
                    report_path = ROOT / report_path
                if report_path.is_file():
                    candidate_files.append(report_path)
        candidate_files = sorted(set(candidate_files))
        if candidate_files:
            st.caption(f"{len(candidate_files)} file(s) available")
            for path in candidate_files:
                st.markdown('<div class="artifact-card">', unsafe_allow_html=True)
                a, b = st.columns([4, 1])
                a.write(f"**{path.name}**")
                a.caption(path.suffix.upper().lstrip(".") + " · " + str(path.parent.name))
                b.download_button("Download", data=path.read_bytes(), file_name=path.name, key=f"artifact_{selected_exp}_{path.name}_{path.stat().st_size}", width='stretch')
                st.markdown("</div>", unsafe_allow_html=True)
            # All downloaded files are grouped under a dedicated experiment folder in the ZIP.
            bundle = io.BytesIO()
            with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in candidate_files:
                    archive.write(path, arcname=f"{selected_exp}/artifacts/{path.name}")
            st.download_button("Download artifacts folder (.zip)", data=bundle.getvalue(), file_name=f"{selected_exp}_artifacts.zip", type="primary")
        else:
            st.info("No artifacts have been generated for this experiment yet.")
    st.stop()

ctx = runtime.get(st.session_state.active_experiment)
if ctx is None:
    st.warning("This experiment is not available in the current app session. Start a new experiment.")
    if st.button("Create experiment"):
        st.session_state.active_experiment = None
        st.session_state.page = "new"
        st.rerun()
    st.stop()

@st.fragment(run_every="2s")
def render_experiment(ctx):
    state = ctx.state()
    pending = ctx.pending()
    status = state.get("status", "starting")
    runtime_failed = bool(ctx.last_error and not ctx.worker_active and status in ("running", "starting"))
    if runtime_failed:
        status = "failed"
    exp_id = ctx.experiment_id

    st.markdown(f"### Experiment `{exp_id}`")
    if pending:
        simple_status = "Running"
        status_class = "status-running"
    elif status == "completed":
        simple_status = "Completed"
        status_class = "status-completed"
    elif status in ("running", "starting", "failed", "rejected"):
        simple_status = "Running" if status in ("running", "starting") else "Start"
        status_class = "status-running" if simple_status == "Running" else "status-start"
    else:
        simple_status = "Start"
        status_class = "status-start"
    st.markdown(f'<span class="pill {status_class}">{simple_status}</span>', unsafe_allow_html=True)

    active_span = ctx.active_stage() if ctx.worker_active else None
    trace_items = state.get("trace", []) or []
    successful_trace = {str(item) for item in trace_items if isinstance(item, str) and ":failed" not in item}
    stages = [
        ("Dataset profiling", ["load_dataset", "data_cleaning", "data_profiling", "target_profiling"]),
        ("Assessment & target approval", ["assessment"]),
        ("Planning", ["planning_phase1", "planning_phase2", "plan_builder", "plan_validation"]),
        ("Model execution", ["baseline_execution", "revision_execution", "rule_validation"]),
        ("Critic & optimization", ["critic", "select_best_version", "revision_planning", "optimization_assessment", "optimization_planning", "candidate_generation", "optimization_execution", "candidate_comparison"]),
        ("Final evaluation", ["final_result"]),
        ("Reports & artifacts", ["reporting", "registry"]),
    ]
    active_name = (active_span or {}).get("name")
    with st.sidebar:
        st.markdown("---")
        st.markdown("**Workflow**")
        for label, keys in stages:
            done = any(k in successful_trace for k in keys)
            is_active = bool(active_name in keys)
            if done:
                st.markdown(f'<div class="workflow-item done"><span class="workflow-check">✓</span>{label}</div>', unsafe_allow_html=True)
            elif is_active:
                st.markdown(f'<div class="workflow-item active"><span class="live-dot"></span>{label}</div>', unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="workflow-item pending"><span class="workflow-pending">○</span>{label}</div>', unsafe_allow_html=True)
    if ctx.worker_active:
        stage_name = (active_span or {}).get("name", "Starting workflow")
        stage_label = stage_name.replace("_", " ").replace(":", " · ").title()
        stage_started = (active_span or {}).get("started_at")
        if stage_started:
            import time as _time
            stage_elapsed = max(0, int(_time.time() - stage_started))
            elapsed_label = f" · {stage_elapsed // 60}m {stage_elapsed % 60}s"
        else:
            elapsed_label = ""
        st.markdown(
            f'<div class="live-stage"><span class="live-dot"></span>'
            f'<span><strong>Currently working:</strong> {stage_label}{elapsed_label}</span></div>',
            unsafe_allow_html=True,
        )

    if ctx.last_error:
        st.warning(ctx.last_error.get("user_message", "A workflow runtime issue occurred."))
        if ctx.last_error.get("recovery_message"):
            st.caption(ctx.last_error["recovery_message"])

    if status == "failed":
        error = state.get("workflow_error") or (ctx.last_error if runtime_failed else {}) or {}
        source_node = error.get("source_node") or state.get("failed_node") or "workflow runtime"
        st.warning(f"**{source_node.replace('_', ' ').title()} needs attention**")
        st.write(error.get("user_message", "PipeMind could not complete this workflow stage."))
        if error.get("recovery_message"):
            st.caption(error["recovery_message"])
        can_retry = ctx.run.can_retry()
        if can_retry:
            if st.button("Retry failed stage", type="primary"):
                ctx.retry()
                st.rerun()
            st.caption("Completed stages and saved outputs are preserved. Retry starts from the failed stage.")
        elif runtime_failed:
            st.info("The application encountered an unexpected runtime issue outside a resumable workflow step. Review Technical run details; this run cannot safely resume from its current checkpoint.")
        else:
            st.info("This stage cannot be resumed from the current checkpoint. Fix the issue and start a new experiment.")

    st.markdown("#### PipeMind conversation")
    st.chat_message("assistant").write("I'm ready to guide this experiment. I'll ask for your input whenever the workflow needs a human decision.")
    if pending:
        kind = pending.get("kind")
        st.chat_message("assistant").write({
            "clarification": "I need a little more information before continuing.",
            "assessment_approval": "Please review the proposed objective, task type, and target column.",
            "optimization_approval": "An optional optimization round is available. Review the evidence before deciding.",
            "final_approval": "The final evaluation is ready. Approve report generation to continue."
        }.get(kind, f"PipeMind needs your input: {kind}"))

        if kind == "clarification":
            questions = pending.get("questions", [])
            with st.form(f"clarification_{exp_id}_{pending.get('stage')}"):
                answers = [st.text_input(q, key=f"q_{i}") for i, q in enumerate(questions)]
                submitted = st.form_submit_button("Send answers", type="primary", width='stretch')
            if submitted:
                if any(not a.strip() for a in answers):
                    st.warning("Please answer every question.")
                else:
                    ctx.resume(answers)
                    st.rerun()

        elif kind == "assessment_approval":
            with st.container(border=True):
                st.write("**Objective**", pending.get("objective"))
                st.write("**Task type**", pending.get("task_type"))
                st.write("**Target column**", pending.get("target_column"))
                st.write("**Target source**", pending.get("target_source"))
                excluded_columns = pending.get("excluded_columns") or []
                excluded_labels = []
                for item in excluded_columns:
                    if isinstance(item, dict):
                        column_name = item.get("column") or item.get("name") or item.get("field")
                        reason = item.get("reason")
                        if column_name:
                            label = str(column_name)
                            if reason:
                                label += f" ({reason})"
                            excluded_labels.append(label)
                        else:
                            # Keep unexpected structured values readable instead of
                            # crashing the approval screen.
                            excluded_labels.append(str(item))
                    elif item is not None:
                        excluded_labels.append(str(item))
                if excluded_labels:
                    st.write("**Excluded columns**", ", ".join(excluded_labels))
                yes, no = st.columns(2)
                if yes.button("Yes, approve", type="primary", width='stretch', key="assessment_yes"):
                    ctx.resume({"approved": True})
                    st.rerun()
                if no.button("No, change", width='stretch', key="assessment_no"):
                    st.session_state.show_correction = True
            if st.session_state.get("show_correction"):
                correction = st.text_input("What should be corrected?")
                if st.button("Send correction", type="primary"):
                    if correction.strip():
                        ctx.resume({"approved": False, "correction": correction.strip()})
                        st.session_state.show_correction = False
                        st.rerun()

        elif kind == "optimization_approval":
            with st.container(border=True):
                st.write("**Eligible models**", ", ".join(pending.get("eligible_models", [])))
                st.write("**Maximum extra trainings**", pending.get("max_trainings"))
                st.write("**Evidence**")
                st.json(pending.get("evidence", {}))
                yes, no = st.columns(2)
                if yes.button("Yes, optimize", type="primary", width='stretch', key="opt_yes"):
                    ctx.resume({"approved": True})
                    st.rerun()
                if no.button("No, continue", width='stretch', key="opt_no"):
                    ctx.resume({"approved": False})
                    st.rerun()

        elif kind == "final_approval":
            final = pending.get("final_result", {})
            with st.container(border=True):
                st.write("**Best model**", final.get("best_model_name"))
                st.write("**Primary metric**", final.get("primary_metric"))
                st.write("**Validation score**", final.get("best_metric_value"))
                st.write("**Test score**", final.get("best_test_metric_value"))
                st.write("**Critic verdict**", pending.get("critic_verdict"))
                if pending.get("critic_warning"):
                    st.warning(pending["critic_warning"])
                yes, no = st.columns(2)
                if yes.button("Approve & generate report", type="primary", width='stretch'):
                    ctx.resume({"approved": True})
                    st.rerun()
                if no.button("Reject", width='stretch'):
                    ctx.resume({"approved": False})
                    st.rerun()
    elif ctx.worker_active:
        st.info("PipeMind is working. This page refreshes automatically.")
    elif status == "completed":
        st.success("Experiment completed. Your generated artifacts are available below.")
    elif status == "rejected":
        st.warning("The final result was rejected. No report was generated.")
    elif status == "failed":
        st.error("The workflow stopped because of an error.")
    else:
        st.info("Workflow is initializing or waiting for the next update.")

    if ctx.worker_active:
        st.caption("Live status updates every two seconds.")

    # State details — keep one diagnostics section and include all available details.
    with st.expander("Technical run details"):
        st.write("**Objective:**", ctx.objective)
        st.write("**Thread ID:**", ctx.thread_id)
        st.write("**Recorded trace:**", state.get("trace", []))
        if state.get("errors"):
            st.write("**Workflow errors:**", state["errors"])
        if state.get("workflow_error"):
            st.json(state["workflow_error"])
        if ctx.last_error:
            st.json(ctx.last_error)
        if ctx.last_traceback:
            st.markdown("**Runtime traceback**")
            st.code(ctx.last_traceback, language="text")
        if ctx.tracer.tree():
            st.markdown("**Agent activity**")
            st.dataframe(
                [{"stage": r.get("name"), "status": r.get("status"),
                  "duration (s)": r.get("duration_s")} for r in ctx.tracer.tree()],
                width="stretch", hide_index=True,
            )

    if st.button("← Back to workspace"):
        st.session_state.active_experiment = None
        st.session_state.page = "new"
        st.rerun()


render_experiment(ctx)
