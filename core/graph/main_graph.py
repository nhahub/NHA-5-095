from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command

from core.graph.deps import GraphDeps
from core.graph.exec_subgraph import build_execution_subgraph
from core.graph.nodes import GraphNodes, retry_target
from core.graph.state import PipeMindState
from services.monitoring.metrics import workflow_started, workflow_finished
import time

LINEAR = [("load_dataset", "data_cleaning"), ("data_cleaning", "data_profiling"), ("data_profiling", "assessment"),
          ("target_profiling", "planning_phase1"), ("planning_phase2", "plan_builder"), ("plan_builder", "plan_validation"),
          ("baseline_execution", "rule_validation"), 
          ("optimization_planning", "candidate_generation"),
          ("optimization_execution", "candidate_comparison"), ("candidate_comparison", "final_result"),
          ("final_result", "final_user_approval"), ("reporting", "registry"), ("registry", END), ("failure", END)]


def build_main_graph(deps: GraphDeps, checkpointer=None):
    nodes = GraphNodes(deps, build_execution_subgraph(deps))
    g = StateGraph(PipeMindState)
    names = ["load_dataset", "data_cleaning", "data_profiling", "assessment", "human_clarification", "human_approval",
             "target_profiling", "planning_phase1", "planning_clarification", "planning_phase2", "plan_builder", "plan_validation",
             "baseline_execution", "rule_validation", "critic", "revision_planning", "revision_execution", "select_best_version",
             "optimization_assessment", "user_optimization_approval", "optimization_planning", "candidate_generation",
             "optimization_execution", "candidate_comparison", "final_result", "final_user_approval", "reporting", "registry", "failure", "retry_router"]
    for n in names:
        g.add_node(n, getattr(nodes, n))
    g.set_entry_point("load_dataset")

    for a, b in LINEAR:
        if a == "failure":
            g.add_edge("failure", END)
        else:
            g.add_conditional_edges(a, lambda st: "failure" if st.get("status") == "failed" else "next", {"next": b, "failure": "failure"})

    g.add_conditional_edges("assessment", nodes.route_after_assessment,
                            {"human_clarification": "human_clarification", "human_approval": "human_approval", "failure": "failure"})
    g.add_conditional_edges("human_clarification", nodes.route_after_human_clarification, {"assessment": "assessment", "failure": "failure"})
    g.add_conditional_edges("human_approval", nodes.route_after_approval,
                            {"target_profiling": "target_profiling", "assessment": "assessment", "failure": "failure"})
    g.add_conditional_edges("planning_phase1", nodes.route_after_phase1,
                            {"planning_clarification": "planning_clarification", "planning_phase2": "planning_phase2", "failure": "failure"})
    g.add_conditional_edges("planning_clarification", nodes.route_after_planning_clarification, {"planning_phase1": "planning_phase1", "failure": "failure"})
    g.add_conditional_edges("plan_validation", nodes.route_after_plan_validation,
                            {"baseline_execution": "baseline_execution", "planning_phase1": "planning_phase1", "failure": "failure"})
    g.add_conditional_edges("critic", nodes.route_after_critic,
                            {"optimization_assessment": "optimization_assessment", "revision_planning": "revision_planning",
                             "final_result": "final_result", "select_best_version": "select_best_version", "failure": "failure"})
    g.add_conditional_edges("rule_validation", nodes.route_after_rule_validation,
                            {"critic": "critic", "select_best_version": "select_best_version", "failure": "failure"})
    g.add_conditional_edges("revision_planning", nodes.route_after_revision_planning,
                            {"revision_execution": "revision_execution", "select_best_version": "select_best_version",
                             "final_result": "final_result", "optimization_assessment": "optimization_assessment", "failure": "failure"})
    g.add_conditional_edges("revision_execution", nodes.route_after_revision_execution,
                            {"rule_validation": "rule_validation", "select_best_version": "select_best_version", "failure": "failure"})
    g.add_edge("select_best_version", "final_result")
    g.add_conditional_edges("optimization_assessment", nodes.route_after_optimization_assessment,
                            {"user_optimization_approval": "user_optimization_approval", "final_result": "final_result", "failure": "failure"})
    g.add_conditional_edges("user_optimization_approval", nodes.route_after_optimization_approval,
                            {"optimization_planning": "optimization_planning", "final_result": "final_result"})
    g.add_conditional_edges("candidate_generation", nodes.route_after_candidates,
                            {"optimization_execution": "optimization_execution", "final_result": "final_result"})
    g.add_conditional_edges("final_user_approval", nodes.route_after_final_approval, {"reporting": "reporting", "end": END})
    retryable = [n for n in names if n not in ("failure", "retry_router")]
    g.add_conditional_edges("retry_router", lambda st: st.get("retry_target") or "failure",
                            {**{n: n for n in retryable}, "failure": "failure"})
    return g.compile(checkpointer=checkpointer or MemorySaver())


class PipeMindRun:
    """Small driver: start / resume a thread. All state lives in the checkpointer, so a new process can resume."""

    def __init__(self, graph, thread_id: str, tracer=None):
        self.graph, self.config, self.tracer = graph, {"configurable": {"thread_id": thread_id}, "recursion_limit": 100}, tracer

    def _invoke(self, payload):
        started = time.perf_counter()
        workflow_started()
        try:
            if self.tracer is None:
                result = self.graph.invoke(payload, self.config)
            else:
                with self.tracer.span("experiment_workflow_invocation", kind="chain",
                                      input={"thread_id": self.config["configurable"]["thread_id"]},
                                      metadata={"stage": "main_graph"}) as span:
                    result = self.graph.invoke(payload, self.config)
                    span.update(output={"status": result.get("status"), "failed_node": result.get("failed_node")})
            workflow_finished(result.get("status", "running"), time.perf_counter() - started)
            return result
        except BaseException:
            workflow_finished("failed", time.perf_counter() - started)
            raise

    def start(self, *, run_id: str, experiment_id: str, csv_path: str, objective: str, session_id: str | None = None) -> dict:
        return self._invoke({"run_id": run_id, "session_id": session_id or run_id,
                             "experiment_id": experiment_id, "user_objective": objective,
                             "dataset": {"csv_path": csv_path}, "status": "running", "trace": [], "errors": []})

    def resume(self, value) -> dict:
        return self._invoke(Command(resume=value))

    def pending(self) -> dict | None:
        """The payload of the interrupt the graph is currently waiting on (None if not waiting)."""
        snap = self.graph.get_state(self.config)
        for t in snap.tasks:
            for i in t.interrupts:
                return i.value
        return None

    def state(self) -> dict:
        return self.graph.get_state(self.config).values

    def can_retry(self) -> bool:
        return retry_target(self.state()) is not None

    def retry_failed(self) -> dict | None:
        """Re-enter a failed run at the step that failed, keeping everything completed before it.

        Typical use: a provider daily limit / rate limit / wrong model name. Fix the cause (or wait), then call this;
        a new process re-reads .env, so a changed model/provider/key is picked up."""
        state = self.state()
        target = retry_target(state)
        if target is None:
            return None
        self.graph.update_state(self.config, {"status": "running", "failed_node": None, "workflow_error": None,
                                               "retry_target": target, "trace": [f"retry:{target}"]}, as_node="retry_router")
        return self._invoke(None)
