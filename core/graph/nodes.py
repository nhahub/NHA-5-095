from __future__ import annotations

import functools
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from langgraph.errors import GraphBubbleUp
from langgraph.types import interrupt

from agents.optimization.assessor import assess_optimization
from agents.optimization.planner import OptimizationPlanner
from config.settings import settings
from core.contracts.optimization import (
    Candidate, OptimizationAssessmentResult, OptimizationOutcome, OptimizationPlan,
)
from core.contracts.schemas import (
    AssessmentResult, Clarification, ClarificationHistory, CriticFeedback, CriticResult, DatasetProfile,
    ExecutionPlan, ExecutionResult, Phase1Output, Phase2Output, TargetProfile, TaskContext, TaskType,
)
from core.graph.data import load_cleaned_dataframe
from core.graph.deps import GraphDeps
from core.contracts.workflow_error import classify_model_failures, classify_workflow_error
from core.workflow_limits import MAX_ASSESSMENT_ROUNDS, MAX_PLAN_BUILD_ATTEMPTS, MAX_PLANNING_CLARIFICATION_ROUNDS
from services.logging_config import log_context
from services.monitoring.metrics import record_llm_error, record_model_training, record_node
from services.optimization.candidates import generate_candidates
from services.optimization.comparison import build_final_result, build_outcome
from services.execution.revision import determine_scope, plan_fingerprint
from services.plan_builder.builder import build_execution_plan
from services.plan_builder.revision import revise_execution_plan
from services.profiling.dataset_profiler import compute_dataset_hash, profile_dataset, profile_target
from services.validation.assessment_validator import AssessmentValidationStatus, AssessmentValidator
from services.validation.input_validator import validate_csv_input
from services.validation.result_validator import validate_execution_result
from services.validation.validator import validate_execution_plan

log = logging.getLogger(__name__)


def guarded(name: str, *, fatal: bool = True, retries: int = 0):
    """Trace, bounded local retry for explicitly safe nodes, then classify centrally.

    Retries are enabled only on pure LLM decision nodes. Execution owns its own
    per-model infrastructure retry; side-effecting nodes are never replayed here.
    Human interrupts always propagate untouched.
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self: "GraphNodes", state):
            node_started = time.perf_counter()
            attempt = 0
            with log_context(
                experiment_id=state.get("experiment_id"),
                thread_id=state.get("session_id"),
                run_id=state.get("run_id"),
            ):
                with self.deps.tracer.span(name, kind="chain",
                                           input={"node": name, "state_keys": sorted(state.keys())},
                                           metadata={"node": name, "experiment_id": state.get("experiment_id"), "run_id": state.get("run_id")}) as span:
                    while True:
                        try:
                            out = dict(fn(self, state) or {})
                            out["trace"] = [name]
                            node_status = "error" if out.get("status") == "failed" else "success"
                            record_node(name, node_status, time.perf_counter() - node_started, attempt)
                            log.info("Node '%s' finished (%s, %.2fs)", name, node_status, time.perf_counter() - node_started)
                            span.update(output={"output_keys": sorted(out.keys()), "status": out.get("status", "ok"),
                                                "local_retries": attempt})
                            return out
                        except GraphBubbleUp:
                            raise
                        except Exception as exc:
                            structured = classify_workflow_error(name, exc, retry_count=attempt)
                            if structured.error_type in {"provider", "provider_quota", "provider_request"}:
                                record_llm_error(name)
                            if structured.retryable and attempt < retries:
                                message = str(exc)
                                match = re.search(r"retry[-_ ]after\s*[:=]?\s*(\d+(?:\.\d+)?)", message, re.I)
                                delay = min(30.0, max(0.0, float(match.group(1)))) if match else min(4.0, float(2 ** attempt))
                                log.warning("Retrying node '%s' (attempt %d/%d, code=%s) in %.1fs",
                                            name, attempt + 1, retries, structured.error_code, delay)
                                span.update(metadata={"local_retry": attempt + 1, "retry_delay_s": delay,
                                                      "error_code": structured.error_code})
                                time.sleep(delay)
                                attempt += 1
                                continue
                            message = f"{type(exc).__name__}: {exc}"
                            record_node(name, "error", time.perf_counter() - node_started, attempt)
                            log.exception("Node '%s' failed (%s): %s", name, structured.error_code, message)
                            span.update(error=message, metadata={"local_retries": attempt,
                                                                 "error_code": structured.error_code})
                            if fatal:
                                return {"status": "failed", "failed_node": name, "workflow_error": structured.to_dict(),
                                        "errors": [f"[{name}] {message}"], "trace": [f"{name}:failed"]}
                            opt = {**state.get("optimization", {}), "error": f"[{name}] {message}"}
                            return {"optimization": opt, "errors": [f"[{name}] {message}"],
                                    "trace": [f"{name}:failed(non-fatal)"]}
        return wrapper
    return deco


MAX_REVISION_PLAN_ATTEMPTS = 2   # ask Planning at most twice for a revision that actually differs from every earlier version

_EXECUTION_NODE_BY_MODE = {"baseline": "baseline_execution", "revision": "revision_execution"}


def retry_target(state) -> str | None:
    """The node a failed run should re-enter, or None when the failure cannot be retried from the checkpoint."""
    if state.get("status") != "failed":
        return None
    node = state.get("failed_node")
    if node and node not in ("failure", "retry_router"):
        return node
    error = state.get("workflow_error") or {}
    if error.get("source_node") == "execution_agent":        # every planned model failed
        return _EXECUTION_NODE_BY_MODE.get((state.get("execution") or {}).get("mode"))
    return None


def _section(state, key: str, **changes) -> dict:
    return {**state.get(key, {}), **changes}


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


class GraphNodes:
    def __init__(self, deps: GraphDeps, exec_subgraph):
        self.deps, self.exec_subgraph = deps, exec_subgraph
        c = deps.catalogs
        self.model_catalog, self.preprocessing_catalog = c["models"], c["preprocessing"]
        self.metrics_catalog, self.splits_catalog = c["metrics"], c["splits"]
        self.optimization_catalog = c["optimization"]

    #  helpers
    def _exp_dir(self, state) -> Path:
        return self.deps.experiment_dir(state["experiment_id"])

    def _profile(self, state) -> DatasetProfile:
        return DatasetProfile.model_validate(state["dataset"]["profile"])

    def _plan(self, state) -> ExecutionPlan:
        return ExecutionPlan.model_validate(state["planning"]["plan"])

    def _history(self, state) -> ClarificationHistory:
        return ClarificationHistory.model_validate(state.get("human", {}).get("clarification_history") or {})

    def _task_context(self, state) -> TaskContext:
        return TaskContext.model_validate(state["task"]["task_context"])

    def _target_profile(self, state):
        tp = state["task"].get("target_profile")
        return TargetProfile.model_validate(tp) if tp else None

    def _baseline_result(self, state) -> ExecutionResult:
        ref = state["execution"]["result_ref"]
        return ExecutionResult.model_validate_json((self._exp_dir(state) / ref).read_text(encoding="utf-8"))

    #  1-3 dataset handling
    @guarded("load_dataset")
    def load_dataset(self, state):
        path = Path(state["dataset"]["csv_path"])
        if not path.is_file():
            raise FileNotFoundError(f"CSV not found: {path}")
        if not state.get("user_objective", "").strip():
            raise ValueError("user_objective must not be empty.")
        validate_csv_input(path, limits=settings.dataset_limits)
        return {"status": "running", "dataset": _section(state, "dataset", raw_sha256=compute_dataset_hash(path)),
                "human": {"clarification_history": {"assessment": [], "planning": []}, "assessment_rounds": 0,
                          "planning_rounds": 0, "approvals": []},
                "revision": {"count": 0, "max": self.deps.max_revisions, "feedback": None},
                "optimization": {"rounds_done": 0}}

    @guarded("data_cleaning")
    def data_cleaning(self, state):
        # Existing cleaning policy (exact duplicates + fully-empty rows removed, partial NaN kept) lives in profile_dataset.
        df, profile = profile_dataset(state["dataset"]["csv_path"])
        if df.empty or profile.row_count == 0:
            raise ValueError("Dataset contains 0 usable rows after removing empty and duplicate rows.")
        cleaned = self._exp_dir(state) / "cleaned_input.csv"
        cleaned.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cleaned, index=False)
        return {"dataset": _section(state, "dataset", cleaned_path=str(cleaned), rows=len(df), columns=len(df.columns),
                                    rows_removed_duplicates=profile.duplicate_rows_removed_count,
                                    rows_removed_all_null=profile.all_null_rows_count,
                                    profile=profile.model_dump(mode="json"))}

    @guarded("data_profiling")
    def data_profiling(self, state):
        profile, cleaned = self._profile(state), load_cleaned_dataframe(state["dataset"]["cleaned_path"])
        if len(cleaned) != profile.row_count or len(cleaned.columns) != profile.column_count:
            raise ValueError("Cleaned CSV does not match its DatasetProfile; refusing to continue.")
        if profile.remaining_duplicate_rows_count:
            raise ValueError("Cleaned dataset still contains duplicate rows.")
        _write_json(self._exp_dir(state) / "dataset_profile.json", profile.model_dump(mode="json"))
        return {}

    #  4-5 assessment
    @guarded("assessment", retries=1)
    def assessment(self, state):
        human = state["human"]
        if human["assessment_rounds"] >= MAX_ASSESSMENT_ROUNDS:
            raise RuntimeError(f"Assessment exceeded {MAX_ASSESSMENT_ROUNDS} interaction rounds.")
        profile = self._profile(state)
        result = self.deps.assessment.run(user_objective=state["user_objective"], dataset_profile=profile,
                                          clarification_history=self._history(state))
        checked = AssessmentValidator().validate(result, profile)
        if checked.status == AssessmentValidationStatus.INVALID:
            raise ValueError("Assessment validation failed: " + "; ".join(checked.errors))
        questions: list[str] = []
        if result.clarification_needed or checked.status == AssessmentValidationStatus.CLARIFICATION_REQUIRED:
            questions = list(result.questions or checked.questions)
            if not questions:
                raise ValueError("Assessment requires clarification but returned no questions.")
        return {"task": {**state.get("task", {}), "assessment": result.model_dump(mode="json")},
                "human": _section(state, "human", assessment_rounds=human["assessment_rounds"] + 1, pending_questions=questions),
                "status": "running"}

    def route_after_assessment(self, state) -> str:
        if state.get("status") == "failed":
            return "failure"
        return "human_clarification" if state["human"].get("pending_questions") else "human_approval"

    def human_clarification(self, state):
        """Pure wait node (assessment clarification)."""
        questions = state["human"]["pending_questions"]
        answers = interrupt({"kind": "clarification", "stage": "assessment", "questions": questions})
        return self._record_answers(state, "assessment", questions, answers, "human_clarification")

    def planning_clarification(self, state):
        questions = state["human"]["pending_questions"]
        answers = interrupt({"kind": "clarification", "stage": "planning", "questions": questions})
        return self._record_answers(state, "planning", questions, answers, "planning_clarification")

    def _record_answers(self, state, stage: str, questions, answers, node: str) -> dict:
        if isinstance(answers, str):
            answers = [answers]
        if not isinstance(answers, (list, tuple)) or len(answers) != len(questions) or any(not isinstance(a, str) or not a.strip() for a in answers):
            return {"status": "failed", "failed_node": node, "errors": [f"[{node}] one non-empty answer per question is required."], "trace": [node + ":failed"]}
        history = self._history(state)
        getattr(history, stage).extend(Clarification(question=q, answer=a.strip()) for q, a in zip(questions, answers))
        return {"human": _section(state, "human", clarification_history=history.model_dump(mode="json"), pending_questions=[]),
                "trace": [node], "status": "running"}

    def human_approval(self, state):
        """Objective + Task Type + Target are approved together."""
        a = state["task"]["assessment"]
        decision = interrupt({"kind": "assessment_approval", "objective": a["objective"], "task_type": a["task_type"],
                              "target_column": a.get("target_column"), "target_source": a.get("target_source"),
                              "excluded_columns": a.get("excluded_columns", [])})
        decision = decision if isinstance(decision, dict) else {"approved": bool(decision)}
        approvals = [*state["human"].get("approvals", []), {"stage": "assessment", "approved": bool(decision.get("approved"))}]
        if decision.get("approved"):
            return {"human": _section(state, "human", approvals=approvals), "trace": ["human_approval:approved"], "status": "running"}
        correction = (decision.get("correction") or "").strip()
        if not correction:
            return {"status": "failed", "failed_node": "human_approval", "errors": ["[human_approval] a correction is required when approval is declined."],
                    "trace": ["human_approval:failed"]}
        history = self._history(state)
        history.assessment.append(Clarification(question="User correction after reviewing Objective, Task Type, and Target", answer=correction))
        return {"human": _section(state, "human", clarification_history=history.model_dump(mode="json"), approvals=approvals),
                "user_objective": state["user_objective"] + "\nUser correction after reviewing the assessment: " + correction,
                "trace": ["human_approval:declined"], "status": "running"}

    def route_after_approval(self, state) -> str:
        if state.get("status") == "failed":
            return "failure"
        return "target_profiling" if state["human"]["approvals"][-1]["approved"] else "assessment"

    def route_after_planning_clarification(self, state) -> str:
        return "failure" if state.get("status") == "failed" else "planning_phase1"

    def route_after_human_clarification(self, state) -> str:
        return "failure" if state.get("status") == "failed" else "assessment"

    #  6 target profiling
    @guarded("target_profiling")
    def target_profiling(self, state):
        a = AssessmentResult.model_validate(state["task"]["assessment"])
        task_type = TaskType(a.task_type)
        if task_type == TaskType.CLUSTERING:
            raise ValueError("Clustering is out of scope for this version; only classification and regression are executable.")
        # TargetProfile exists ONLY after the user approved the target.
        approved = [x for x in state["human"]["approvals"] if x["stage"] == "assessment" and x["approved"]]
        if not approved:
            raise PermissionError("Target profiling requires the user's approval of the target.")
        tp = profile_target(load_cleaned_dataframe(state["dataset"]["cleaned_path"]), target=a.target_column, task_type=task_type)
        ctx = TaskContext(objective=a.objective, task_type=task_type, target_column=a.target_column)
        return {"task": {**state["task"], "task_context": ctx.model_dump(mode="json"),
                         "target_profile": tp.model_dump(mode="json"), "excluded_columns": [e.model_dump(mode="json") for e in a.excluded_columns]},
                "planning": {"build_attempt": 0, "validation_feedback": None, "plan_versions": []}}

    #  7-11 planning
    @guarded("planning_phase1", retries=1)
    def planning_phase1(self, state):
        planning, human = state["planning"], state["human"]
        attempt = planning.get("build_attempt", 0)
        phase1 = self.deps.planning.run_phase1(
            task_context=self._task_context(state), dataset_profile=self._profile(state),
            target_profile=self._target_profile(state), model_catalog=self.model_catalog,
            preprocessing_catalog=self.preprocessing_catalog, clarification_history=self._history(state),
            excluded_columns=state["task"].get("excluded_columns", []),
            **({"revision_feedback": planning.get("validation_feedback")} if attempt > 0 else {}))
        questions: list[str] = []
        rounds = human.get("planning_rounds", 0)
        if phase1.clarification_needed:
            if attempt > 0:
                raise RuntimeError("Planning requested clarification during the bounded validation-repair attempt.")
            if rounds >= MAX_PLANNING_CLARIFICATION_ROUNDS:
                raise RuntimeError(f"Planning Phase 1 exceeded {MAX_PLANNING_CLARIFICATION_ROUNDS} clarification rounds.")
            questions, rounds = list(phase1.questions), rounds + 1
        return {"planning": _section(state, "planning", phase1=phase1.model_dump(mode="json")),
                "human": _section(state, "human", pending_questions=questions, planning_rounds=rounds)}

    def route_after_phase1(self, state) -> str:
        if state.get("status") == "failed":
            return "failure"
        return "planning_clarification" if state["human"].get("pending_questions") else "planning_phase2"

    @guarded("planning_phase2", retries=1)
    def planning_phase2(self, state):
        phase2 = self.deps.planning.run_phase2(
            task_context=self._task_context(state), dataset_profile=self._profile(state),
            target_profile=self._target_profile(state), phase1_output=Phase1Output.model_validate(state["planning"]["phase1"]),
            metrics_catalog=self.metrics_catalog, splits_catalog=self.splits_catalog)
        return {"planning": _section(state, "planning", phase2=phase2.model_dump(mode="json"))}

    @guarded("plan_builder")
    def plan_builder(self, state):
        p = state["planning"]
        plan = build_execution_plan(
            experiment_id=state["experiment_id"], plan_version=1, dataset_hash=state["dataset"]["raw_sha256"],
            task_context=state["task"]["task_context"], phase1=Phase1Output.model_validate(p["phase1"]),
            phase2=Phase2Output.model_validate(p["phase2"]), model_catalog=self.model_catalog, random_state=self.deps.random_state)
        # phase1/phase2 are folded into the plan; keep a single source of truth.
        return {"planning": _section(state, "planning", plan=plan.model_dump(mode="json"), phase1=None, phase2=None)}

    @guarded("plan_validation")
    def plan_validation(self, state):
        plan = self._plan(state)
        v = validate_execution_plan(plan, columns={c.name for c in self._profile(state).columns})
        attempt = state["planning"].get("build_attempt", 0)
        if v.is_valid:
            return {"planning": _section(state, "planning", validation_feedback=None,
                                         plan_versions=[*state["planning"].get("plan_versions", []), plan.plan_version])}
        feedback = ("ExecutionPlan validation failed. Correct only these issues and preserve approved task context:\n"
                    + "\n".join(f"- [{i.code}] {i.field}: {i.message}" for i in v.errors))
        if attempt + 1 >= MAX_PLAN_BUILD_ATTEMPTS:
            raise ValueError(f"ExecutionPlan validation failed after {MAX_PLAN_BUILD_ATTEMPTS} bounded attempts:\n{feedback}")
        return {"planning": _section(state, "planning", validation_feedback=feedback, build_attempt=attempt + 1, plan=None)}

    def route_after_plan_validation(self, state) -> str:
        if state.get("status") == "failed":
            return "failure"
        return "planning_phase1" if state["planning"].get("validation_feedback") else "baseline_execution"

    #  12 + revision execution
    def _run_execution(self, state, mode: str, *, revision_context: str | None = None) -> dict:
        plan = self._plan(state)
        payload = {
            "mode": mode, "plan": plan.model_dump(mode="json"), "dataset_cleaned_path": state["dataset"]["cleaned_path"],
            "dataset_profile": state["dataset"]["profile"], "revision_context": revision_context}
        if mode == "revision":
            # Selective retraining: the subgraph retrains only the affected models and merges the rest from the
            # previous version, so the ExecutionResult below always covers EVERY model of the revised plan.
            scope = (state.get("revision") or {}).get("scope") or {}
            payload.update(
                previous_result_ref=(state.get("execution") or {}).get("result_ref"),
                critic_recommendations=((state.get("validation", {}).get("critic") or {}).get("feedback") or {}).get("recommendations", []),
                rerun_model_ids=scope.get("rerun_ids"))
        out = self.exec_subgraph.invoke(payload)
        result = ExecutionResult.model_validate(out["result"])
        for _ in result.model_results:
            record_model_training("success")
        for _ in result.failed_models:
            record_model_training("failed")
        prefix = "" if plan.plan_version == 1 else f"versions/version_{plan.plan_version}/"
        revision_scope = out.get("revision_scope")
        if self.deps.tracking:
            # `result` is the MERGED result (reused + retrained), never only the selectively executed part.
            self.deps.tracking.record_execution(
                run_id=state["run_id"], plan=plan, result=result, revision_scope=revision_scope,
                report_context={"objective": plan.task_context.objective, "task_type": plan.task_context.task_type,
                                "target_column": plan.task_context.target_column, "dataset_hash": plan.dataset_hash})
        execution = {"mode": mode, "status": result.execution_status, "plan_version": plan.plan_version,
                     "result_ref": f"{prefix}execution_result.json",
                     "succeeded": [m.model_id for m in result.model_results], "failed": [m.model_id for m in result.failed_models]}
        if revision_scope:
            execution.update(rerun=list(revision_scope["rerun_ids"]), reused=list(revision_scope["reuse_ids"]))
        return {"execution": execution, "validation": {"rule_report": None, "critic": None}}

    @guarded("baseline_execution")
    def baseline_execution(self, state):
        return self._run_execution(state, "baseline")

    @guarded("revision_execution")
    def revision_execution(self, state):
        return self._run_execution(state, "revision", revision_context=state["revision"].get("feedback"))

    #  13 rule-based validation
    @guarded("rule_validation")
    def rule_validation(self, state):
        plan, result = self._plan(state), self._baseline_result(state)
        report = validate_execution_result(plan=plan, result=result, profile=self._profile(state),
                                           metrics_catalog=self.metrics_catalog, model_catalog=self.model_catalog,
                                           preprocessing_catalog=self.preprocessing_catalog, experiment_dir=self._exp_dir(state))
        updates = {"validation": _section(state, "validation", rule_report=report.model_dump(mode="json"))}
        if not result.model_results and result.failed_models:
            classified = classify_model_failures(result.failed_models)
            if classified is not None:
                updates["workflow_error"] = classified.to_dict()
        return updates

    #  14 critic
    @guarded("critic", retries=1)
    def critic(self, state):
        plan, result = self._plan(state), self._baseline_result(state)
        from services.validation.result_validator import RuleValidationReport
        report = RuleValidationReport.model_validate(state["validation"]["rule_report"])
        if not report.passed:
            # Rule-Based Validation is authoritative: the Critic LLM can neither override nor soften it.
            recs = report.recommendations or []
            if not recs:
                from core.contracts.schemas import CriticRecommendation
                recs = [CriticRecommendation(target="models", requested_change="Resolve the validation failures and rerun.",
                                             reason="; ".join(report.hard_failures) or "No usable model results.")]
            critic = CriticResult(experiment_id=plan.experiment_id, plan_version=plan.plan_version, verdict="revise",
                                  feedback=CriticFeedback(summary="Rule-Based Validation failed: " + "; ".join(report.hard_failures or ["no usable results"]),
                                                          recommendations=recs))
        else:
            critic = self.deps.critic.run(
                execution_plan=plan, execution_result=result, dataset_profile=self._profile(state),
                metrics_catalog=self.metrics_catalog, optimization_catalog=self.optimization_catalog,
                model_catalog=self.model_catalog, preprocessing_catalog=self.preprocessing_catalog)
        if self.deps.tracking:
            self.deps.tracking.record_critic(run_id=state["run_id"], experiment_id=plan.experiment_id,
                                             plan_version=plan.plan_version, critic_result=critic)
        _write_json(self._exp_dir(state) / f"critic_result_v{plan.plan_version}.json", critic.model_dump(mode="json"))
        rule = state["validation"]["rule_report"]
        rev = state["revision"]
        primary = plan.shared_configuration.evaluation.primary_metric
        task = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
        direction = (self.metrics_catalog.get(task, {}).get("directions") or {}).get(primary, "maximize")
        scores = [m.validation_metrics[primary] for m in result.model_results if primary in m.validation_metrics]
        score = (max(scores) if direction == "maximize" else min(scores)) if scores else None
        snapshot = {"plan_version": plan.plan_version, "usable": bool(rule.get("has_successful_models")),
                    "score": score, "primary_metric": primary, "direction": direction,
                    "plan": plan.model_dump(mode="json"), "execution": state["execution"],
                    "rule_report": rule, "critic": critic.model_dump(mode="json")}
        history = [h for h in rev.get("history", []) if h["plan_version"] != plan.plan_version] + [snapshot]
        return {"validation": _section(state, "validation", critic=critic.model_dump(mode="json")),
                "revision": {**rev, "history": history}}

    #  15 revision routing
    def route_after_critic(self, state) -> str:
        """accept/exhausted -> leave the revision loop, keeping the BEST plan version (baseline stays the reference)."""
        if state.get("status") == "failed":
            # e.g. the Critic LLM hit a provider limit after earlier versions were already reviewed
            return "select_best_version" if self._best_version(state) else "failure"
        critic = state["validation"]["critic"]
        accept = critic["verdict"] == "accept"
        rule = state["validation"]["rule_report"]
        revision = state["revision"]
        if not accept:
            retryable = rule["has_successful_models"] and not rule["infrastructure_failure"]
            if retryable and revision["count"] < revision["max"]:
                return "revision_planning"
        return self._leave_revision_loop(state, accept=accept)

    def _leave_revision_loop(self, state, *, accept: bool) -> str:
        best = self._best_version(state)
        if best is None:
            return "failure"
        if best["plan_version"] != self._plan(state).plan_version:
            return "select_best_version"      # an earlier version beat the latest one (or the latest is unusable)
        return "optimization_assessment" if accept else "final_result"

    @staticmethod
    def _best_version(state) -> dict | None:
        """Best reviewed plan version by validation primary metric.

        Only versions that passed rule validation compete (a leaky 1.0 must not beat an honest score).
        Ties keep the earlier version, so the baseline is replaced only by a strictly better revision.
        With no rule-passing version, the latest usable one is used."""
        history = sorted((state.get("revision") or {}).get("history", []), key=lambda h: h["plan_version"])
        usable = [h for h in history if h.get("usable")]
        if not usable:
            return None
        pool = [h for h in usable if (h.get("rule_report") or {}).get("passed") and h.get("score") is not None]
        if not pool:
            return usable[-1]
        best = pool[0]
        for h in pool[1:]:
            better = h["score"] > best["score"] if h["direction"] == "maximize" else h["score"] < best["score"]
            if better:
                best = h
        return best

    def route_after_rule_validation(self, state) -> str:
        if state.get("status") != "failed":
            return "critic"
        return "select_best_version" if self._best_version(state) else "failure"

    def route_after_revision_planning(self, state) -> str:
        if state.get("status") != "failed":
            if (state.get("revision") or {}).get("stalled"):
                # Planning produced nothing new: do not rerun an identical experiment, keep the best reviewed version.
                return self._leave_revision_loop(state, accept=False)
            return "revision_execution"
        return "select_best_version" if self._best_version(state) else "failure"

    def route_after_revision_execution(self, state) -> str:
        if state.get("status") != "failed":
            return "rule_validation"
        return "select_best_version" if self._best_version(state) else "failure"

    @guarded("select_best_version")
    def select_best_version(self, state):
        """Keep the best reviewed plan version (its plan, result and review) and continue to the final result."""
        best = self._best_version(state)
        if best is None:
            raise RuntimeError("No usable plan version to select.")
        history = sorted(state["revision"].get("history", []), key=lambda h: h["plan_version"])
        metric = best.get("primary_metric")
        score = lambda h: "no usable model" if not h.get("usable") else (
            f"validation {metric}={h['score']:.4f}" + ("" if (h.get("rule_report") or {}).get("passed") else ", failed rule validation"))
        others = "; ".join(f"v{h['plan_version']}: {score(h)}" for h in history if h["plan_version"] != best["plan_version"])
        note = f"Plan v{best['plan_version']} was kept as the best version ({score(best)})" + (f"; others: {others}." if others else ".")
        if state.get("status") == "failed":
            error = (state.get("workflow_error") or {}).get("message") or "; ".join(state.get("errors", [])[-1:])
            note += f" A later revision could not be completed or reviewed ({str(error)[:300]})."
        return {"status": "running", "failed_node": None, "workflow_error": None,
                "planning": _section(state, "planning", plan=best["plan"]),
                "execution": best["execution"],
                "validation": {"rule_report": best["rule_report"], "critic": best["critic"]},
                "revision": {**state["revision"], "restored_from_version": best["plan_version"], "restore_note": note}}

    @guarded("revision_planning")
    def revision_planning(self, state):
        """Planning (not the Critic) produces the revised plan. Task context stays frozen.

        Beyond producing the plan this node owns the *scope* of the re-execution:
        * the revised plan is compared with the current one, model by model;
        * the affected model IDs (retrain) and the reusable ones (keep) are decided and stored in `revision.scope`;
        * a revision that changes nothing, or repeats an earlier version, is never executed;
        * `revision.count` only grows when an executable, different plan was actually accepted.
        """
        critic = CriticResult.model_validate(state["validation"]["critic"])
        lines = [critic.feedback.summary] + [f"[{r.target}{':' + r.model_id if r.model_id else ''}] {r.requested_change}: {r.reason}"
                                             for r in critic.feedback.recommendations]
        base_feedback = "\n".join(lines)
        current_plan, rev = self._plan(state), state["revision"]
        previous_result = self._baseline_result(state)
        rule_failed = not (state["validation"].get("rule_report") or {}).get("passed", True)
        seen: dict[str, int] = {}
        for h in sorted(rev.get("history", []), key=lambda h: h["plan_version"]):
            seen.setdefault(plan_fingerprint(ExecutionPlan.model_validate(h["plan"])), h["plan_version"])
        seen.setdefault(plan_fingerprint(current_plan), current_plan.plan_version)

        feedback, revised, attempts, last_duplicate = base_feedback, None, 0, None
        for _ in range(MAX_REVISION_PLAN_ATTEMPTS):
            attempts += 1
            candidate = revise_execution_plan(
                planning=self.deps.planning,
                approved_excluded_columns=[e["column"] for e in state.get("task", {}).get("excluded_columns", [])],
                current_plan=current_plan, feedback=feedback, dataset_profile=self._profile(state),
                dataframe=load_cleaned_dataframe(state["dataset"]["cleaned_path"]), model_catalog=self.model_catalog,
                preprocessing_catalog=self.preprocessing_catalog, metrics_catalog=self.metrics_catalog,
                splits_catalog=self.splits_catalog, random_state=self.deps.random_state)
            if candidate.task_context != current_plan.task_context:
                raise ValueError("Revision changed the approved TaskContext; rejected.")
            if candidate.shared_configuration.data_split != current_plan.shared_configuration.data_split:
                raise ValueError("Revision cannot change the experiment's shared data split; all plan versions must use the baseline split.")
            duplicate_of = seen.get(plan_fingerprint(candidate))
            identical_to_current = plan_fingerprint(candidate) == plan_fingerprint(current_plan)
            if duplicate_of is None or (rule_failed and identical_to_current):
                # A plan identical to the CURRENT one is still worth executing after a Rule-Validation failure:
                # the fault is in the run (leakage, missing artifacts), not necessarily in the configuration.
                revised = candidate
                break
            last_duplicate = duplicate_of
            feedback = (base_feedback + f"\n\nIMPORTANT: your previous answer produced a plan identical to plan v{duplicate_of}. "
                        "Re-running it would repeat the same experiment. Change at least the settings the recommendations above refer to.")

        if revised is None:
            reason = (f"Revision Planning returned a plan identical to plan v{last_duplicate} in {attempts} attempt(s); "
                      "it was not executed and the revision budget was not consumed.")
            return {"revision": {**rev, "attempts": rev.get("attempts", 0) + attempts, "stalled": True,
                                 "stall_reason": reason, "scope": None, "feedback": feedback}}

        scope = determine_scope(previous_result=previous_result, revised_plan=revised, recommendations=critic.feedback.recommendations,
                                allow_identical_plan=rule_failed)
        return {"planning": _section(state, "planning", plan=revised.model_dump(mode="json"),
                                     plan_versions=[*state["planning"]["plan_versions"], revised.plan_version]),
                "revision": {**rev, "count": rev["count"] + 1, "attempts": rev.get("attempts", 0) + attempts, "stalled": False,
                             "stall_reason": None, "scope": scope.to_dict(), "feedback": feedback}}

    #  16-17 optimization gate
    @guarded("optimization_assessment", fatal=False)
    def optimization_assessment(self, state):
        a = assess_optimization(plan=self._plan(state), result=self._baseline_result(state),
                                critic_result=CriticResult.model_validate(state["validation"]["critic"]),
                                optimization_catalog=self.optimization_catalog, metrics_catalog=self.metrics_catalog,
                                budget=self.deps.optimization_max_trainings,
                                already_ran=state.get("optimization", {}).get("rounds_done", 0) > 0)
        return {"optimization": _section(state, "optimization", assessment=a.model_dump(mode="json"), budget=self.deps.optimization_max_trainings)}

    def route_after_optimization_assessment(self, state) -> str:
        if state.get("status") == "failed":
            return "failure"
        a = state["optimization"].get("assessment")
        return "user_optimization_approval" if a and a["should_optimize"] and not state["optimization"].get("error") else "final_result"

    def user_optimization_approval(self, state):
        a = state["optimization"]["assessment"]
        decision = interrupt({"kind": "optimization_approval", "eligible_models": a["eligible_models"], "evidence": a["evidence"],
                              "reasons": a["reasons"], "max_trainings": state["optimization"]["budget"]})
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        approvals = [*state["human"].get("approvals", []), {"stage": "optimization", "approved": approved}]
        return {"optimization": _section(state, "optimization", approved=approved), "human": _section(state, "human", approvals=approvals),
                "trace": [f"user_optimization_approval:{'approved' if approved else 'declined'}"]}

    def route_after_optimization_approval(self, state) -> str:
        return "optimization_planning" if state["optimization"].get("approved") else "final_result"

    #  18-20 optimization
    @guarded("optimization_planning", fatal=False, retries=1)
    def optimization_planning(self, state):
        a = OptimizationAssessmentResult.model_validate(state["optimization"]["assessment"])
        plan = self.deps.optimization_planner.run(
            baseline_plan=self._plan(state), eligible_models=a.eligible_models, evidence=a.evidence,
            optimization_catalog=self.optimization_catalog, max_trainings=state["optimization"]["budget"], seed=self.deps.random_state)
        return {"optimization": _section(state, "optimization", plan=plan.model_dump(mode="json"))}

    @guarded("candidate_generation", fatal=False)
    def candidate_generation(self, state):
        opt = state["optimization"]
        if not opt.get("plan"):
            return {}
        cands = generate_candidates(OptimizationPlan.model_validate(opt["plan"]), self._plan(state), max_trainings=opt["budget"])
        if not cands:
            raise ValueError("No candidate configurations could be generated from the search space.")
        round_id = f"opt-{opt.get('rounds_done', 0) + 1}"
        # rounds_done is bumped HERE so a repeat can never happen automatically, even if execution fails.
        return {"optimization": _section(state, "optimization", candidates=[c.model_dump(mode="json") for c in cands],
                                         round_id=round_id, rounds_done=opt.get("rounds_done", 0) + 1)}

    def route_after_candidates(self, state) -> str:
        opt = state["optimization"]
        return "optimization_execution" if opt.get("candidates") and not opt.get("error") else "final_result"

    @guarded("optimization_execution", fatal=False)
    def optimization_execution(self, state):
        opt = state["optimization"]
        out = self.exec_subgraph.invoke({
            "mode": "optimization", "plan": state["planning"]["plan"], "dataset_cleaned_path": state["dataset"]["cleaned_path"],
            "dataset_profile": state["dataset"]["profile"], "round_id": opt["round_id"], "candidates": opt["candidates"], "budget": opt["budget"]})
        return {"optimization": _section(state, "optimization", executions=out["executions"])}

    @guarded("candidate_comparison", fatal=False)
    def candidate_comparison(self, state):
        opt = state["optimization"]
        from core.contracts.execution_request import ModelExecution
        outcome = build_outcome(
            plan=self._plan(state), round_id=opt["round_id"], budget=opt["budget"],
            candidates=[Candidate.model_validate(c) for c in opt["candidates"]],
            executions=[ModelExecution.model_validate(e) for e in opt["executions"]],
            baseline=self._baseline_result(state), metrics_catalog=self.metrics_catalog)
        _write_json(self._exp_dir(state) / "optimization" / opt["round_id"] / "outcome.json", outcome.model_dump(mode="json"))
        return {"optimization": _section(state, "optimization", outcome=outcome.model_dump(mode="json"), executions=[])}

    #  21-22 final
    @guarded("final_result")
    def final_result(self, state):
        plan, baseline = self._plan(state), self._baseline_result(state)
        outcome = OptimizationOutcome.model_validate(state["optimization"]["outcome"]) if state.get("optimization", {}).get("outcome") else None
        final = build_final_result(plan=plan, baseline=baseline, outcome=outcome, metrics_catalog=self.metrics_catalog)
        # Only after all revisions and optional optimization are complete do we
        # evaluate the single validation-selected model on the protected test set.
        from services.execution.final_test_evaluator import evaluate_selected_model
        selected = next(m for m in final.models if m.model_id == final.best_model_id)
        test_evaluation = evaluate_selected_model(
            experiment_dir=self._exp_dir(state), plan=plan,
            selected_model=selected.model_dump(mode="json"),
        )
        final_models = [
            m.model_copy(update={
                "metrics": test_evaluation["metrics"],
                "diagnostics": test_evaluation["diagnostics"],
            }) if m.model_id == final.best_model_id else m
            for m in final.models
        ]
        primary = final.primary_metric
        critic = (state.get("validation") or {}).get("critic") or {}
        final = final.model_copy(update={
            "models": final_models,
            # best_metric_value stays the VALIDATION score the model was selected on;
            # the held-out test score is reported separately.
            "best_test_metric_value": test_evaluation["metrics"][primary],
            "critic_verdict": critic.get("verdict"),
            "critic_warning": self._critic_warning(state, critic),
        })
        _write_json(self._exp_dir(state) / "final_result.json", final.model_dump(mode="json"))
        return {"final_result": final.model_dump(mode="json"), "status": "waiting_human"}

    @staticmethod
    def _critic_warning(state, critic: dict) -> str | None:
        """A result can reach final approval although the Critic did not accept it (revisions exhausted)."""
        if not critic or critic.get("verdict") == "accept":
            return None
        feedback = critic.get("feedback") or {}
        revision = state.get("revision") or {}
        parts = [f"The Critic did NOT accept this result (verdict: {critic.get('verdict')}"
                 f"; revisions used: {revision.get('count', 0)}/{revision.get('max', 0)})."]
        if feedback.get("summary"):
            parts.append(str(feedback["summary"]).strip())
        changes = [f"[{r.get('target')}] {r.get('requested_change')}" for r in (feedback.get("recommendations") or [])[:3]]
        if changes:
            parts.append("Unresolved recommendations: " + "; ".join(changes))
        if revision.get("stall_reason"):
            parts.append(revision["stall_reason"])
        if revision.get("restore_note"):
            parts.append(revision["restore_note"])
        parts.append("Review these findings before approving or deploying this model.")
        return " ".join(parts)

    def final_user_approval(self, state):
        decision = interrupt({"kind": "final_approval", "final_result": state["final_result"],
                              "critic_verdict": state["validation"]["critic"]["verdict"],
                              "critic_warning": state["final_result"].get("critic_warning")})
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        approvals = [*state["human"].get("approvals", []), {"stage": "final", "approved": approved}]
        return {"reporting": {**state.get("reporting", {}), "approved": approved}, "human": _section(state, "human", approvals=approvals),
                "status": "running" if approved else "rejected", "trace": [f"final_user_approval:{'approved' if approved else 'declined'}"]}

    def route_after_final_approval(self, state) -> str:
        return "reporting" if state["reporting"].get("approved") else "end"

    #  23-24 reporting
    @guarded("reporting")
    def reporting(self, state):
        if not state["reporting"].get("approved"):
            raise PermissionError("Reporting requires explicit user approval.")
        final = state["final_result"]
        best = next(m for m in final["models"] if m["model_id"] == final["best_model_id"])
        records = self.deps.tracking.read_run(state["run_id"]) if self.deps.tracking else []
        if self.deps.reporting is None:
            return {"reporting": {**state["reporting"], "report": None}}
        profile = state.get("dataset", {}).get("profile", {})
        from services.registry.final_model_export import export_final_model
        final_model_export = export_final_model(
            experiment_dir=self._exp_dir(state), approved_model=best,
            report_context={"experiment_id": state["experiment_id"],
                            "task_type": state["task"]["task_context"]["task_type"],
                            "target_column": state["task"]["task_context"]["target_column"],
                            "primary_metric": final.get("primary_metric"),
                            "validation_score": final.get("best_metric_value"),
                            "critic_verdict": final.get("critic_verdict"),
                            "critic_warning": final.get("critic_warning")})
        report = self.deps.reporting.run(
            approved_model=best, tracking_records=records, registry_records=[],
            report_context={"run_id": state["run_id"], "session_id": state.get("session_id"),
                            "experiment_id": state["experiment_id"],
                            "experiment_dir": str(self._exp_dir(state)),
                            "final_model_export": final_model_export,
                            "final_models": final.get("models", []),
                            "metric_directions": self.metrics_catalog.get(state["task"]["task_context"]["task_type"], {}).get("directions", {}),
                            "critic_result": state.get("validation", {}).get("critic"),
                            "status": "completed",
                            "objective": state["task"]["task_context"]["objective"],
                            "task_type": state["task"]["task_context"]["task_type"],
                            "target_column": state["task"]["task_context"]["target_column"],
                            "dataset_hash": state["dataset"]["raw_sha256"],
                            "dataset_path": state["dataset"].get("csv_path"),
                            "row_count": profile.get("row_count"),
                            "columns": profile.get("columns", []),
                            "final_message": state.get("final_result", {}).get("decision_reason"),
                            "final_result_source": final.get("source"),
                            "critic_warning": final.get("critic_warning"),
                            "validation_score": final.get("best_metric_value"),
                            "final_result_reason": (
                                f"Selected as the top model by {final.get('primary_metric')} "
                                f"from {final.get('source')} results."
                            ),
                            "primary_metric": final.get("primary_metric"),
                            "optimization_outcome": state.get("optimization", {}).get("outcome")})
        return {"reporting": {**state["reporting"], "report": report}}

    @guarded("registry")
    def registry(self, state):
        if self.deps.registry is None:
            return {"status": "completed"}
        from core.contracts.schemas import Artifact, ModelResult
        final, plan = state["final_result"], self._plan(state)
        records = []
        # Only the explicitly selected and finally test-evaluated model is promoted.
        m = next(item for item in final["models"] if item["model_id"] == final["best_model_id"])
        artifacts = [Artifact.model_validate(a) for a in m["artifacts"]]
        result = ModelResult(model_id=m["model_id"], algorithm=m["algorithm"], model_name=m["model_name"], metrics=m["metrics"])
        records += self.deps.registry.register_successful_models(
            run_id=state["run_id"], experiment_id=state["experiment_id"], plan_version=plan.plan_version, results=[result], artifacts=artifacts)
        return {"reporting": {**state["reporting"], "registry": records}, "status": "completed"}

    def retry_router(self, state):
        """Entry point used by PipeMindRun.retry_failed(); the conditional edge sends the run to the failed node."""
        return {"trace": ["retry_router"]}

    def failure(self, state):
        """Central terminal Error Handler: normalize classification and preserve recovery guidance."""
        error = state.get("workflow_error") or {}
        if not error:
            error = {"error_code": "WORKFLOW_FAILED", "error_type": "application",
                     "source_node": state.get("failed_node", "unknown"),
                     "message": "; ".join(state.get("errors", [])) or "Workflow failed without a recorded error.",
                     "retryable": False, "retry_count": 0, "recovery_action": "inspect_error_and_stop", "fatal": True}
        with self.deps.tracer.span("error_handler", kind="chain", input=error) as span:
            span.update(output={"error_code": error.get("error_code"),
                                "source_node": error.get("source_node"),
                                "recovery_action": error.get("recovery_action"),
                                "fatal": error.get("fatal", True)})
        self.deps.tracer.flush()
        return {"status": "failed", "workflow_error": error, "trace": ["error_handler:classified"]}
