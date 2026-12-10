from __future__ import annotations

from core.contracts.schemas import TaskType
from services.plan_builder.builder import build_execution_plan
from services.profiling.dataset_profiler import profile_target
from services.validation.validator import validate_execution_plan


def revise_execution_plan(*, planning, approved_excluded_columns: list[str], current_plan,
                           feedback: str, dataset_profile, dataframe, model_catalog: dict,
                           preprocessing_catalog: dict, metrics_catalog: dict,
                           splits_catalog: dict, random_state: int = 42):
    if planning is None:
        raise RuntimeError("Planning Agent is not configured.")
    task_context = current_plan.task_context
    task_type = task_context.task_type
    target_profile = None if task_type == TaskType.CLUSTERING else profile_target(
        dataframe, target=task_context.target_column, task_type=task_type
    )
    phase1 = planning.run_phase1(
        task_context=task_context, dataset_profile=dataset_profile,
        target_profile=target_profile, model_catalog=model_catalog,
        preprocessing_catalog=preprocessing_catalog, revision_feedback=feedback,
        previous_plan=current_plan, excluded_columns=approved_excluded_columns or [],
    )
    if phase1.clarification_needed:
        raise RuntimeError("Planning requested human clarification during an automatic Critic revision.")
    phase2 = planning.run_phase2(
        task_context=task_context, dataset_profile=dataset_profile,
        target_profile=target_profile, phase1_output=phase1,
        metrics_catalog=metrics_catalog, splits_catalog=splits_catalog,
    )
    revised = build_execution_plan(
        experiment_id=current_plan.experiment_id, plan_version=current_plan.plan_version + 1,
        dataset_hash=current_plan.dataset_hash, task_context=task_context.model_dump(mode="json"),
        phase1=phase1, phase2=phase2, model_catalog=model_catalog, random_state=random_state,
    )
    validation = validate_execution_plan(revised, columns={c.name for c in dataset_profile.columns})
    if not validation.is_valid:
        details = "\n".join(f"- [{i.code}] {i.field}: {i.message}" for i in validation.errors)
        raise ValueError(f"Revised ExecutionPlan validation failed:\n{details}")
    return revised
