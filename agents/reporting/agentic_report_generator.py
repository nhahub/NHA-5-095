from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Same content as METRIC_CATALOG in the notebook (metric -> "max" higher is better | "min" lower is better).
# In the notebook, pass METRIC_CATALOG explicitly so there is a single source of truth.
DEFAULT_METRIC_CATALOG: dict[str, dict[str, str]] = {
    "classification": {"accuracy": "max", "balanced_accuracy": "max", "precision": "max", "recall": "max", "f1": "max",
                       "f1_macro": "max", "f1_weighted": "max", "roc_auc": "max", "average_precision": "max", "log_loss": "min"},
    "regression": {"rmse": "min", "mae": "min", "mse": "min", "mape": "min", "median_absolute_error": "min", "r2": "max"},
    "clustering": {"silhouette": "max", "calinski_harabasz": "max", "davies_bouldin": "min"},
}

NA = "not available"


#  small helpers
def _get(obj: Any, key: str, default: Any = None) -> Any:
    """dict.get that also works for objects and tolerates None."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        value = obj.get(key, default)
    else:
        value = getattr(obj, key, default)
    return default if value is None else value


def _val(x: Any) -> Any:
    """Enum -> its value, anything else unchanged."""
    return getattr(x, "value", x)


def _cell(x: Any) -> str:
    """Make a value safe inside a Markdown table cell."""
    text = NA if x is None or x == "" else str(_val(x))
    return text.replace("|", "\\|").replace("\n", " ")


def _num(x: Any) -> str:
    return f"{x:.4f}" if isinstance(x, (int, float)) and not isinstance(x, bool) else _cell(x)


def _bullets(items: list, empty: str = "none") -> str:
    items = [str(i) for i in items if i not in (None, "")]
    return "\n".join(f"- {i}" for i in items) if items else f"- {empty}"


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "| " + " | ".join(headers) + " |\n|" + "|".join("---" for _ in headers) + "|"
    body = "\n".join("| " + " | ".join(r) + " |" for r in rows)
    return head + ("\n" + body if rows else "")


def _random_state(split: str | None) -> str:
    m = re.search(r"random_state\s*=\s*(\d+)", split or "")
    return m.group(1) if m else NA


#  per-experiment facts
def rank_models(plan: Any, result: Any, catalog: dict) -> dict:
    """Primary metric (first planned metric that any usable model reports), direction and ranking.
    Only models with status 'success' and metrics are ranked (same rule as the analysis step)."""
    task = _val(_get(plan, "task_type", ""))
    usable = [m for m in _get(result, "model_results", []) if _get(m, "status", "success") == "success"
              and _get(m, "validation_metrics", {})]
    planned = list(_get(plan, "evaluation_metrics", []))
    # Development comparisons use validation metrics only. Legacy test-only
    # records remain visible as raw records but are never ranked here.
    reported = {k for m in usable for k in _get(m, "validation_metrics", {})}
    primary = next((m for m in planned if m in reported), None)
    direction = catalog.get(task, {}).get(primary) if primary else None
    ranking: list[tuple[str, float]] = []
    if primary:
        ranking = [(_get(m, "model_name"), _get(m, "validation_metrics")[primary])
                   for m in usable if primary in _get(m, "validation_metrics", {})]
        if direction:
            ranking.sort(key=lambda kv: kv[1], reverse=(direction == "max"))
    return {"primary": primary, "direction": direction, "ranking": ranking, "usable": usable}


def model_table(plan: Any, result: Any, catalog: dict) -> str:
    facts = rank_models(plan, result, catalog)
    models = _get(result, "model_results", [])
    if not models:
        return f"_Model results: {NA}._"
    cols = list(dict.fromkeys([*_get(plan, "evaluation_metrics", []),
                               *(k for m in models for k in _get(m, "validation_metrics", {}))]))
    best = facts["ranking"][0][0] if facts["ranking"] and facts["direction"] else None
    rows = []
    for m in models:
        name = _get(m, "model_name")
        metrics = _get(m, "validation_metrics", {})
        cells = [_num(metrics.get(c)) if c in metrics else "-" for c in cols]
        if name == best:
            cells = [f"**{c}**" if c == _num(metrics.get(facts["primary"])) and cols[i] == facts["primary"] else c for i, c in enumerate(cells)]
        label = f"**{_cell(name)}** (best)" if name == best else _cell(name)
        rows.append([label, _cell(_get(m, "status", "success")), *cells, _cell(_get(m, "error")) if _get(m, "error") else "-"])
    out = _table(["Model", "Status", *cols, "Error"], rows)
    if facts["primary"]:
        out += "\n\n_Development ranking uses validation metrics; held-out test metrics are reported only for the final selected model._"
    if facts["primary"]:
        way = {"max": "higher is better", "min": "lower is better"}.get(facts["direction"] or "", "direction unknown")
        out += f"\n\n_Ranked by primary metric `{facts['primary']}` ({way})._"
    return out


#  report sections
def _section_outcome(state: dict, history: list) -> str:
    last = history[-1] if history else {}
    final_critic = _get(last, "critic")
    lines = [
        f"- **Workflow status:** `{_cell(_get(state, 'status'))}`",
        f"- **Experiments run:** {_cell(_get(state, 'experiment_count'))}",
        f"- **Critic-reviewed iterations:** {len(history)}",
        f"- **Final Critic verdict:** `{_cell(_get(final_critic, 'verdict') or _get(last, 'critic_verdict'))}`",
    ]
    if _get(state, "error"):
        lines.append(f"- **Error:** {_cell(_get(state, 'error'))}")
    if _get(state, "final_message"):
        lines.append(f"- **Final message:** {_cell(_get(state, 'final_message'))}")
    return "## 1. Outcome\n\n" + "\n".join(lines)


def _section_objective(state: dict) -> str:
    a, meta = _get(state, "task_assessment"), _get(state, "dataset_metadata")
    cols = _get(meta, "columns", [])
    lines = [
        f"- **User objective:** {_cell(_get(state, 'user_objective'))}",
        f"- **Assessed objective:** {_cell(_get(a, 'objective'))}",
        f"- **Task type:** {_cell(_get(a, 'task_type'))}",
        f"- **Target:** {_cell(_get(a, 'target')) if _get(a, 'target') else 'none (clustering or not set)'}",
        f"- **Constraints:** {', '.join(map(str, _get(a, 'constraints', []))) or 'none recorded'}",
        f"- **Dataset:** {_cell(_get(state, 'dataset_path'))} - {_cell(_get(meta, 'n_rows'))} rows, {len(cols) if cols else NA} columns",
        f"- **Data hash:** `{_cell(_get(meta, 'data_hash'))}`",
    ]
    return "## 2. Objective and dataset\n\n" + "\n".join(lines)


def _section_overview(history: list, catalog: dict) -> str:
    rows = []
    for h in history:
        plan, result = _get(h, "plan"), _get(h, "execution_result")
        facts = rank_models(plan, result, catalog)
        best = facts["ranking"][0] if facts["ranking"] and facts["direction"] else None
        rows.append([_cell(_get(h, "experiment_id")), _cell(_get(h, "plan_version")), _cell(", ".join(_get(plan, "candidate_models", [])) or None),
                     _cell(_get(result, "status")), _cell(facts["primary"]),
                     f"{_cell(best[0])} ({_num(best[1])})" if best else NA, f"`{_cell(_get(h, 'critic_verdict'))}`"])
    body = _table(["Experiment", "Plan version", "Models", "Execution", "Primary metric", "Best model", "Critic"], rows) if rows \
        else f"_No archived iterations: {NA}._"
    return "## 3. Experiments overview\n\n" + body


def _section_details(history: list, catalog: dict) -> str:
    if not history:
        return "## 4. Experiment details\n\n_No archived iterations._"
    parts = ["## 4. Experiment details"]
    for h in history:
        plan, result, ana, critic = _get(h, "plan"), _get(h, "execution_result"), _get(h, "experiment_analysis"), _get(h, "critic")
        parts.append(f"### {_cell(_get(h, 'experiment_id'))} — Plan version {_cell(_get(h, 'plan_version'))}")
        parts.append("**Plan**\n\n" + _bullets([
            f"Features ({len(_get(plan, 'feature_columns', []))}): {', '.join(_get(plan, 'feature_columns', [])) or NA}",
            f"Preprocessing: {'; '.join(_get(plan, 'preprocessing_steps', [])) or 'none'}",
            f"Split: `{_cell(_get(plan, 'split_strategy'))}`",
            f"Candidate models: {', '.join(_get(plan, 'candidate_models', [])) or NA}",
            f"Evaluation metrics: {', '.join(_get(plan, 'evaluation_metrics', [])) or NA}"]))
        parts.append("**Results**\n\n" + model_table(plan, result, catalog))
        if _get(result, "error"):
            parts.append(f"_Execution error: {_cell(_get(result, 'error'))}_")
        parts.append("**Analysis**\n\n" + _bullets([f"Summary: {_cell(_get(ana, 'results_summary'))}",
                                                    f"Next action: `{_cell(_get(ana, 'next_action'))}` - {_cell(_get(ana, 'reason'))}"]))
        failed_models = _get(result, 'failed_models', [])
        if failed_models:
            failure_rows = [[_cell(_get(m, 'model_name')), _cell(_get(m, 'failure_stage')),
                             _cell(str(_get(m, 'error') or '').splitlines()[0][:240])] for m in failed_models]
            parts.append("**Failed models**\n\n" + _table(["Model", "Failure stage", "Reason"], failure_rows))
        if _get(result, 'error'):
            parts.append(f"**Execution-level error:** {_cell(_get(result, 'error'))}")
        if _get(h, "critic_status") == "failed":
            parts.append(f"**Critic:** failed to run (`{_cell(_get(h, 'error'))}`). No verdict exists for this attempt.")
            continue
        if _get(h, "critic_status") == "not_reached":
            parts.append("**Critic:** not reached. No verdict exists for this attempt.")
            continue
        findings = [f"[{_cell(_get(f, 'severity'))}] {_cell(_get(f, 'issue'))} - evidence: {_cell(_get(f, 'evidence'))}; "
                    f"recommendation: {_cell(_get(f, 'recommendation'))}" for f in _get(critic, "findings", [])]
        parts.append(f"**Critic verdict: `{_cell(_get(critic, 'verdict'))}`**\n\n{_cell(_get(critic, 'summary'))}\n\n"
                     "Findings:\n" + _bullets(findings) + "\n\nRevision instructions:\n" + _bullets(_get(critic, "revision_instructions", [])))
    return "\n\n".join(parts)


def _section_tracked_only(history: list, tracked: list | None, catalog: dict) -> str:
    """Experiments found in the tracking log that never reached the Critic (so they are not in iteration_history)."""
    reviewed = {_get(h, "experiment_id") for h in history}
    rest = [r for r in (tracked or []) if _get(r, "experiment_id") not in reviewed]
    if not rest:
        return ""
    rows = []
    for r in rest:
        models = _get(_get(r, "execution"), "models", [])
        params = _get(r, "params")
        # without the plan we do not know which metric is the primary one (the log file stores keys sorted), so we do not guess
        facts = rank_models(params, {"model_results": models}, catalog) if params else {"primary": None, "direction": None, "ranking": []}
        best = facts["ranking"][0] if facts["ranking"] and facts["direction"] else None
        rows.append([_cell(_get(r, "experiment_id")), _cell(", ".join(str(_get(m, "model_name")) for m in models) or None),
                     _cell(_get(_get(r, "execution"), "status")), _cell(facts["primary"]),
                     f"{_cell(best[0])} ({_num(best[1])})" if best else NA, f"`{_cell(_get(_get(r, 'analysis'), 'next_action'))}`"])
    return ("### Experiments that did not reach the Critic\n\n"
            + _table(["Experiment", "Models", "Execution", "Primary metric", "Best model", "Next action"], rows)
            + "\n\n_Source: the tracking log. These runs were analysed and then replaced or stopped, so they have no Critic verdict._")


def _section_final(history: list, catalog: dict) -> str:
    accepted = [h for h in history if _get(h, "critic_verdict") == "accept"]
    if not accepted:
        return "## 5. Final model\n\nNo experiment was accepted by the Critic, so **no verified model** is reported."
    h = accepted[-1]
    plan, result = _get(h, "plan"), _get(h, "execution_result")
    facts = rank_models(plan, result, catalog)
    best = facts["ranking"][0] if facts["ranking"] and facts["direction"] else None
    arts = _get(result, "artifacts", {})
    best_text = NA if not best else _cell(best[0]) + " (" + str(facts["primary"]) + " = " + _num(best[1]) + ")"
    lines = [f"- **Experiment:** `{_cell(_get(h, 'experiment_id'))}`",
             f"- **Best model:** {best_text}",
             f"- **Execution status:** `{_cell(_get(result, 'status'))}`",
             "- **Artifacts:**" + ("" if arts else f" {NA}")]
    lines += [f"  - {_cell(k)}: `{_cell(v)}`" for k, v in arts.items()]
    return "## 5. Final model\n\n" + "\n".join(lines)


def _section_repro(state: dict, history: list) -> str:
    meta, last_plan = _get(state, "dataset_metadata"), _get(history[-1], "plan") if history else None
    ids = [_cell(_get(h, "experiment_id")) for h in history]
    return "## 6. Reproducibility\n\n" + _bullets([
        f"Data hash: `{_cell(_get(meta, 'data_hash'))}`",
        f"Session id: `{_cell(_get(state, 'session_id'))}`",
        f"Split strategy (last plan): `{_cell(_get(last_plan, 'split_strategy'))}`",
        f"random_state (last plan): {_random_state(_get(last_plan, 'split_strategy'))}",
        f"Archived experiment ids: {', '.join(ids) or NA}"])


def _section_limitations(history: list, tracked: bool = False) -> str:
    items = [str(x) for h in history for x in _get(_get(h, "critic"), "limitations", [])]
    items.append("Experiments that never reached the Critic are listed from the tracking log (section 4) and carry no verdict." if tracked
                 else "This report covers Critic-reviewed iterations (iteration_history). Experiments that never reached the Critic are not archived.")
    return "## 7. Limitations\n\n" + _bullets(list(dict.fromkeys(items)))


#  public API
def generate_report(state: Any, metric_catalog: dict | None = None, generated_at: str | None = None,
                    tracked_records: list | None = None) -> str:
    """Build the Markdown report from a state dict (or a SharedState). Pure function: no I/O, no side effects.
    tracked_records: optional list from tracking.read_records(); adds the experiments that never reached the Critic."""
    if not isinstance(state, dict) and hasattr(state, "model_dump"):
        state = state.model_dump(mode="json")
    state = state or {}
    catalog = metric_catalog or DEFAULT_METRIC_CATALOG
    history = list(_get(state, "iteration_history", []))
    title = f"# PipeMind experiment report - session {_cell(_get(state, 'session_id'))}"
    stamp = f"_Generated at {generated_at}._" if generated_at else ""
    sections = [title, stamp, _section_outcome(state, history), _section_objective(state), _section_overview(history, catalog),
                _section_details(history, catalog) + (("\n\n" + extra) if (extra := _section_tracked_only(history, tracked_records, catalog)) else ""),
                _section_final(history, catalog), _section_repro(state, history), _section_limitations(history, tracked_records is not None)]
    return "\n\n".join(s for s in sections if s) + "\n"


def save_report(markdown: str, session_id: str | None, out_dir: str = "reports") -> str:
    """Write the report to <out_dir>/<session_id>_report.md and return the path."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "nosession")
    path = Path(out_dir) / f"{safe}_report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    return str(path)


def make_report_node(metric_catalog: dict | None = None, out_dir: str = "reports"):
    """LangGraph node. Reads the state, writes the file, returns ONLY display_message (status is left to the Orchestrator).
    TODO (team decision): once SharedState gets a `report_path` field, return it here too."""
    def report_node(state: Any) -> dict:
        try:
            md = generate_report(state, metric_catalog)
            sid = getattr(state, "session_id", None) if not isinstance(state, dict) else state.get("session_id")
            path = save_report(md, sid, out_dir)
        except Exception as exc:  # noqa: BLE001 - a report problem must not crash the workflow
            return {"display_message": f"Report generation failed: {type(exc).__name__}: {exc}"}
        return {"display_message": f"Report saved: {path}"}
    return report_node
