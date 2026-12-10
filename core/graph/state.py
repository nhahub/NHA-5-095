from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

Status = Literal["running", "waiting_human", "completed", "failed", "rejected"]


class DatasetContext(TypedDict, total=False):
    csv_path: str            # raw upload (used ONLY by load/clean)
    raw_sha256: str          # == ExecutionPlan.dataset_hash
    cleaned_path: str        # cleaned CSV all later stages use
    rows: int
    columns: int
    rows_removed_duplicates: int
    rows_removed_all_null: int
    profile: dict            # DatasetProfile (JSON)


class TaskState(TypedDict, total=False):
    assessment: dict         # AssessmentResult (JSON), after user approval
    task_context: dict       # frozen TaskContext (JSON) - Planning can never change it
    target_profile: dict | None
    excluded_columns: list[dict]


class HumanState(TypedDict, total=False):
    clarification_history: dict      # ClarificationHistory (JSON)
    pending_questions: list[str]
    assessment_rounds: int
    planning_rounds: int
    approvals: list[dict]            # audit log of approvals (assessment / optimization / final)


class PlanningState(TypedDict, total=False):
    phase1: dict | None
    phase2: dict | None
    build_attempt: int
    validation_feedback: str | None
    plan: dict | None                # CURRENT ExecutionPlan (single source of truth)
    plan_versions: list[int]


class ExecutionState(TypedDict, total=False):
    mode: Literal["baseline", "revision", "optimization"]
    status: str                      # completed | partial | failed
    plan_version: int
    result_ref: str                  # path (relative to experiment dir) of execution_result.json
    succeeded: list[str]
    failed: list[str]
    rerun: list[str]                 # revision only: models actually (re)trained in this run
    reused: list[str]                # revision only: models carried over unchanged from the previous version


class ValidationState(TypedDict, total=False):
    rule_report: dict | None         # RuleValidationReport (JSON)
    critic: dict | None              # CriticResult (JSON)


class RevisionState(TypedDict, total=False):
    count: int
    max: int
    feedback: str | None
    history: list[dict]                 # one snapshot per reviewed plan version (plan, result ref, rule report, critic)
    attempts: int                       # revision-planning attempts (count only counts revisions that became an executable plan)
    scope: dict | None                  # affected / reused / removed model IDs of the CURRENT revision (+ reasons, diff, warnings)
    stalled: bool                       # Planning could not produce a plan that differs from every earlier version
    stall_reason: str | None
    restored_from_version: int | None   # set when an earlier plan version was kept instead of the latest one
    restore_note: str | None            # human-readable why (revision did not improve / could not be completed)


class OptimizationState(TypedDict, total=False):
    assessment: dict | None          # OptimizationAssessmentResult
    approved: bool | None
    rounds_done: int                 # hard stop for automatic repeats
    plan: dict | None                # OptimizationPlan
    budget: int
    round_id: str | None
    candidates: list[dict]
    executions: list[dict]           # ModelExecution (transient, small: <= budget)
    outcome: dict | None             # OptimizationOutcome
    error: str | None


class ReportingState(TypedDict, total=False):
    approved: bool | None
    report: dict | None
    registry: list[dict]


class PipeMindState(TypedDict, total=False):
    run_id: str
    session_id: str
    experiment_id: str
    user_objective: str
    status: Status
    failed_node: str | None
    dataset: DatasetContext
    task: TaskState
    human: HumanState
    planning: PlanningState
    execution: ExecutionState
    validation: ValidationState
    revision: RevisionState
    optimization: OptimizationState
    final_result: dict | None
    reporting: ReportingState
    trace: Annotated[list[str], operator.add]     # ordered node log (audit + tests)
    errors: Annotated[list[str], operator.add]
    workflow_error: dict | None
    retry_target: str | None         # set by PipeMindRun.retry_failed(); consumed by the retry_router edge


class ExecSubState(TypedDict, total=False):
    """Execution Subgraph state (baseline / revision / optimization)."""
    mode: str
    plan: dict
    dataset_cleaned_path: str
    dataset_profile: dict
    round_id: str | None
    candidates: list[dict]
    budget: int
    revision_context: str | None
    previous_result_ref: str | None     # revision only: execution_result.json of the plan version being revised
    critic_recommendations: list[dict]  # revision only: scope signal for selective retraining
    rerun_model_ids: list[str] | None   # revision only: affected models decided by Revision Planning
    revision_scope: dict | None
    base_artifacts: list[dict]
    requests: list[dict]
    cursor: int
    attempt: int
    executions: list[dict]
    result: dict | None
    error: str | None
