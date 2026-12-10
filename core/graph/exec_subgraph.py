from __future__ import annotations

from langgraph.graph import END, StateGraph

from core.contracts.execution_request import ExecutionRequest, ModelExecution
from core.contracts.optimization import Candidate
from core.contracts.schemas import Artifact, CriticRecommendation, DatasetProfile, ExecutionPlan
from core.graph.data import load_cleaned_dataframe
from core.graph.deps import GraphDeps
from core.graph.state import ExecSubState
from services.optimization.candidates import BudgetExceeded


def build_execution_subgraph(deps: GraphDeps):
    ea = deps.execution

    def _plan(state) -> ExecutionPlan:
        return ExecutionPlan.model_validate(state["plan"])

    def prepare(state: ExecSubState) -> dict:
        plan, mode = _plan(state), state["mode"]
        profile = DatasetProfile.model_validate(state["dataset_profile"])
        df = load_cleaned_dataframe(state["dataset_cleaned_path"])
        if mode in ("baseline", "revision"):
            base = ea.prepare_plan_run(plan=plan, dataframe=df, dataset_profile=profile, mode=mode)
            shared = ea.load_shared(plan)
            reused, only, scope = [], None, None
            if mode == "revision" and state.get("previous_result_ref"):
                # Selective retraining: unaffected models keep their (validated) previous results and files.
                previous = ea.load_previous_result(plan, state["previous_result_ref"])
                recs = [CriticRecommendation.model_validate(r) for r in state.get("critic_recommendations") or []]
                reused, only, scope = ea.plan_revision_run(plan=plan, previous=previous, shared=shared, recommendations=recs,
                                                           rerun_model_ids=state.get("rerun_model_ids"))
            requests = ea.build_plan_requests(plan, mode, shared, state.get("revision_context"), only_model_ids=only)
            return {"base_artifacts": [a.model_dump(mode="json") for a in base],
                    "requests": [r.model_dump(mode="json") for r in requests], "cursor": 0, "attempt": 1,
                    "executions": [e.model_dump(mode="json") for e in reused], "revision_scope": scope}
        if mode == "optimization":
            candidates = [Candidate.model_validate(c) for c in state["candidates"]]
            if len(candidates) > state["budget"]:
                raise BudgetExceeded(f"{len(candidates)} candidates exceed the budget of {state['budget']} trainings.")
            shared = ea.load_shared(plan, df)   # re-loads the BASELINE split; proves the data is unchanged
            requests = ea.build_candidate_requests(plan, candidates, shared, state["round_id"])
            if {r.test_index_hash for r in requests} != {shared.test_index_hash}:
                raise ValueError("Candidate requests do not share the baseline split.")
            return {"requests": [r.model_dump(mode="json") for r in requests], "cursor": 0, "attempt": 1, "executions": []}
        raise ValueError(f"Unknown execution mode: {mode!r}")

    def execute_model(state: ExecSubState) -> dict:
        plan = _plan(state)
        profile = DatasetProfile.model_validate(state["dataset_profile"])
        request = ExecutionRequest.model_validate(state["requests"][state["cursor"]])
        shared = ea.load_shared(plan)
        execution = ea.execute_request(request=request, plan=plan, dataset_profile=profile, shared=shared,
                                       attempt=state.get("attempt", 1))
        # Optimization never auto-retries: its training count is a hard budget.
        if state["mode"] != "optimization" and ea.should_retry(execution):
            return {"attempt": state.get("attempt", 1) + 1}
        return {"executions": [*state.get("executions", []), execution.model_dump(mode="json")],
                "cursor": state["cursor"] + 1, "attempt": 1}

    def route(state: ExecSubState) -> str:
        return "collect" if state["cursor"] >= len(state["requests"]) else "execute_model"

    def collect(state: ExecSubState) -> dict:
        if state["mode"] == "optimization":
            return {"result": None}
        executions = [ModelExecution.model_validate(e) for e in state["executions"]]
        base = [Artifact.model_validate(a) for a in state["base_artifacts"]]
        result = ea.assemble_result(plan=_plan(state), executions=executions, base_artifacts=base)
        return {"result": result.model_dump(mode="json")}

    g = StateGraph(ExecSubState)
    g.add_node("prepare", prepare)
    g.add_node("execute_model", execute_model)
    g.add_node("collect", collect)
    g.set_entry_point("prepare")
    g.add_conditional_edges("prepare", route, {"execute_model": "execute_model", "collect": "collect"})
    g.add_conditional_edges("execute_model", route, {"execute_model": "execute_model", "collect": "collect"})
    g.add_edge("collect", END)
    return g.compile()
