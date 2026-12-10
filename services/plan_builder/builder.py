
from typing import Any

from core.contracts.schemas import (
    Phase1Output,
    Phase2Output,
    ExecutionPlan,
    ModelPlan,
    TaskContext,
    SharedConfiguration,
    DataSplitConfiguration,
    SharedPlanningRationale,
)


DEFAULT_RANDOM_STATE = 42


def build_execution_plan(
    *,
    experiment_id: str,
    plan_version: int,
    dataset_hash: str,
    task_context: dict[str, Any],
    phase1: Phase1Output,
    phase2: Phase2Output,
    model_catalog: dict[str, Any],
    random_state: int = DEFAULT_RANDOM_STATE,
) -> ExecutionPlan:

    task_type = task_context["task_type"]

    if hasattr(task_type, "value"):
        task_type = task_type.value

    execution_support = model_catalog.get("_execution_support", {})
    if execution_support.get(task_type) is False:
        raise ValueError(f"Task type '{task_type}' has no execution adapter and cannot be planned.")

    # Resolve task-specific model catalog.
    task_models = model_catalog.get(task_type)

    if task_models is None:
        raise ValueError(
            f"No model catalog found for task type: {task_type}"
        )

    # Build model plans.
    models = []

    for selected in phase1.models:

        catalog_entry = task_models.get(selected.algorithm)

        if catalog_entry is None:
            raise ValueError(
                f"Model '{selected.algorithm}' is not available "
                f"in the '{task_type}' catalog."
            )

        default_params = catalog_entry.get(
            "default_hyperparameters",
            {},
        )

        selected_params = selected.hyperparameters or {}
        params = {**default_params, **selected_params}
        from services.execution.runner import _estimator_for
        from core.contracts.schemas import ModelPlan
        validation_model = ModelPlan(
            model_id=selected.model_id, algorithm=selected.algorithm,
            model_name=catalog_entry["model_name"],
            selected_features=selected.selected_features,
            hyperparameters=params, preprocessing=selected.preprocessing,
            planning_rationale=selected.planning_rationale,
        )
        _estimator_for(validation_model, task_type, random_state=None)

        model_name = catalog_entry["model_name"]

        models.append(
            ModelPlan(
                model_id=selected.model_id,
                algorithm=selected.algorithm,
                model_name=model_name,
                selected_features=selected.selected_features,
                hyperparameters=params,
                preprocessing=selected.preprocessing,
                planning_rationale=selected.planning_rationale,
            )
        )

    # Build data split configuration.
    proposal = phase2.shared_configuration.data_split

    random_state = (
        None
        if proposal.strategy == "full_dataset"
        else random_state
    )

    data_split = DataSplitConfiguration(
        strategy=proposal.strategy,
        test_size=proposal.test_size,
        n_splits=proposal.n_splits,
        random_state=random_state,
    )

    shared_configuration = SharedConfiguration(
        data_split=data_split,
        evaluation=phase2.shared_configuration.evaluation,
    )

    # Build task context.
    resolved_task_context = TaskContext(
        objective=task_context["objective"],
        task_type=task_type,
        target_column=task_context.get("target_column"),
    )

    return ExecutionPlan(
        experiment_id=experiment_id,
        plan_version=plan_version,
        dataset_hash=dataset_hash,
        task_context=resolved_task_context,
        shared_configuration=shared_configuration,
        shared_planning_rationale=phase2.planning_rationale,
        models=models,
    )
