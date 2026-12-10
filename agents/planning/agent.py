import json
from typing import Any

from agents.base import Agent
from services.validation import validate_phase1, validate_phase2
from core.contracts.schemas import (
    ClarificationHistory,
    DatasetProfile,
    Phase1Output,
    Phase2Output,
    TargetProfile,
    TaskContext,
    TaskType,
)
from services.tracking.tracing import llm_callbacks

def _to_jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


MAX_PHASE1_VALIDATION_RETRIES = 2

PHASE1_SYSTEM_PROMPT = """
You are PipeMind's Planning Phase 1 agent.
Your task is to create the model-level plan for an approved CSV machine-learning task.

Return only the requested Phase1Output structured response.

NON-NEGOTIABLE RULES
1. The approved objective, task_type, and target_column are fixed. Never change,
   reinterpret, or replace them.
2. Select algorithms only from the supplied task-specific Model Catalog. Do not
   invent algorithms or catalog entries.
3. Select features only from DatasetProfile.columns. Never select the target column
   as a feature for classification or regression. Never select an excluded column.
4. Use only numerical and categorical features supported by the supplied
   preprocessing catalog. Treat boolean columns as categorical. Do not silently
   use text, datetime, or other unsupported columns as model features.
5. Select preprocessing independently for each model and each selected column.
   The preprocessing dictionary keys must be selected feature names.
6. Use only operations and parameters permitted by Preprocessing Catalog. Preserve
   its required operation order: imputation, encoding, scaling.
7. Categorical and boolean features must be encoded. Use one_hot by default for
   nominal categories. Use ordinal only when a meaningful order is explicitly
   supported by the provided information; never invent category ordering. If ordinal
   is justified, include parameters.categories as explicit ordered category lists.
   Otherwise choose one_hot.
8. If a selected feature has missing values and its model does not support missing
   values, include imputation. Choose the catalog default unless the column profile
   gives a clear reason for another allowed strategy. Constant imputation requires
   fill_value.
9. Scaling is recommended for models listed in scaling.recommended_for and is
   generally unnecessary for models listed in scaling.not_required_for. Do not
   scale one-hot encoded columns.
10. For an initial plan, leave hyperparameters as null so Plan Builder uses Model
    Catalog defaults. Only provide hyperparameters when revision_feedback asks
    for a specific tuning change.
11. For an initial plan, select no more than 3 diverse, defensible models. Do not
    select every catalog model. Keep each rationale to one short sentence (about
    8-15 words); avoid repeating dataset facts already present in the profile.
12. If a decision genuinely requires user knowledge (for example, the meaning of
    an ambiguous column or whether a potentially important feature should be
    excluded), request clarification. In that case return clarification_needed=true,
    questions with the precise question(s), and models=[]. Do not guess.
    For ordinary technical choices that can be made from the profiles and catalogs,
    choose a reasonable catalog-supported default and continue.
13. If no useful supported feature/model plan can be made, request clarification
    instead of fabricating a plan.
14. When previous_plan is supplied, this is a REVISION, not a fresh plan:
    - Treat previous_plan as the baseline and preserve valid model IDs, algorithms,
      selected features, preprocessing, and hyperparameters unless feedback requires
      a specific change.
    - Change only the parts necessary to address revision_feedback. Do not redesign
      unrelated parts of the experiment.
    - Never copy invalid settings from previous_plan; dataset_profile and the
      preprocessing catalog remain authoritative.
    - Respect semantic_type exactly. A numerical feature stays numerical even if it
      has few unique values. A boolean feature is categorical under this project's
      preprocessing policy and must be encoded, not scaled.
    - Do not infer feature types from cardinality or column names when the profile
      provides semantic_type.
    - If feedback concerns execution/code-generation/infrastructure failure, do not
      change model or preprocessing choices unless the feedback identifies them as
      the cause. Preserve the previous choices and address only the relevant issue.
15. If validation_feedback is supplied, correct every listed validation issue while
    preserving all other valid decisions from previous_plan.

OUTPUT DETAILS
- model_id values must be unique and sequential: model_001, model_002, ...
- algorithm must exactly match a key in the supplied task-specific Model Catalog.
- selected_features must contain unique column names.
- preprocessing values are ordered lists of {operation, parameters} steps.
- For imputation, use operation='imputation' and parameters such as
  {"strategy": "median"} or {"strategy": "most_frequent"}.
- For encoding, use operation='encoding' and parameters must include strategy,
  e.g. {"strategy": "one_hot", "handle_unknown": "ignore"}.
- For scaling, use operation='scaling' and parameters must include strategy,
  e.g. {"strategy": "standard"}.
- When clarification_needed=false, questions must be empty and at least one model
  must be returned. Return at most 3 models for the initial plan. Keep all rationale
  strings concise (one sentence, preferably under 15 words). Do not include
  commentary or duplicate explanations in any field.
""".strip()


PHASE2_SYSTEM_PROMPT = """
You are PipeMind's Planning Phase 2 agent. Configure evaluation and data splitting
for one experiment containing all models selected by Phase 1.

Return only a Phase2Output structured response.

RULES
1. The approved task type and objective are fixed. Do not select or modify models,
   features, or preprocessing; Phase 1 has already decided those.
2. Choose the primary and secondary metrics only from the supplied task-specific
   Metrics Catalog. The primary metric must be one of primary_candidates. Do not
   repeat a metric.
3. Use TargetProfile to account for class balance in classification and target
   skewness in regression. For clustering, TargetProfile is null.
4. Choose a data-split strategy only from the supplied task-specific Splits Catalog.
   Use the supplied default_test_size for random/stratified splitting unless the
   dataset profile gives a clear reason to choose another valid value.
5. Classification uses stratified splitting when it is available. Regression may
   use random or kfold as allowed by the catalog. Clustering uses full_dataset when
   allowed by the catalog.
6. Keep the same metrics and data split for every model in this experiment so model
   comparisons remain fair.
7. Use kfold only when row_count can support n_splits. Never choose more folds than
   rows. For train/test strategies, both resulting partitions must contain rows.
8. Do not output random_state; Python adds it later. Do not invent catalog entries.
9. Provide concise metric_selection and data_split_selection rationales.
10. Do not select averaging parameters for metrics. Metric calculation
    behavior is fixed and handled by Python during execution.""".strip()

class PlanningAgent(Agent):
    def __init__(self, phase1_llm=None, phase2_llm=None):
        self.phase1_llm = phase1_llm
        self.phase2_llm = phase2_llm

    def run(self, *, task_context, dataset_profile, target_profile,
            model_catalog, preprocessing_catalog, clarification_history=None,
            excluded_columns=None, revision_feedback=None, previous_plan=None, **context):
        """Run the currently requested Planning stage (Phase 1 by default)."""
        return self.run_phase1(
            task_context=task_context,
            dataset_profile=dataset_profile,
            target_profile=target_profile,
            model_catalog=model_catalog,
            preprocessing_catalog=preprocessing_catalog,
            clarification_history=clarification_history,
            excluded_columns=excluded_columns,
            revision_feedback=revision_feedback,
            previous_plan=previous_plan,
        )

    def run_phase1(
        self,
        *,
        task_context: TaskContext | dict[str, Any],
        dataset_profile: DatasetProfile | dict[str, Any],
        target_profile: TargetProfile | dict[str, Any] | None,
        model_catalog: dict[str, Any],
        preprocessing_catalog: dict[str, Any],
        clarification_history: ClarificationHistory | dict[str, Any] | None = None,
        excluded_columns: list[dict[str, str]] | None = None,
        revision_feedback: Any = None,
        previous_plan: Any = None,
    ) -> Phase1Output:
        if self.phase1_llm is None:
            raise RuntimeError("Planning Phase 1 LLM is not configured.")

        task = TaskContext.model_validate(task_context)
        dataset = DatasetProfile.model_validate(dataset_profile)
        target = (
            TargetProfile.model_validate(target_profile)
            if target_profile is not None
            else None
        )

        task_type = (
            task.task_type.value
            if isinstance(task.task_type, TaskType)
            else task.task_type
        )

        if task_type == TaskType.CLUSTERING.value:
            if target is not None:
                raise ValueError("Clustering must not receive a TargetProfile.")
        else:
            if target is None:
                raise ValueError(
                    "Classification and regression require a confirmed TargetProfile."
                )
            if target.target_column != task.target_column:
                raise ValueError(
                    "TargetProfile target_column must match the approved TaskContext."
                )
            if target.task_type != task.task_type:
                raise ValueError(
                    "TargetProfile task_type must match the approved TaskContext."
                )

        task_models = model_catalog.get(task_type)
        execution_support = model_catalog.get("_execution_support", {})
        if execution_support.get(task_type) is False:
            raise ValueError(
                f"Task type '{task_type}' is listed in the catalog but has no execution adapter yet. "
                "Planning is blocked to prevent an execution plan that cannot run."
            )
        if not isinstance(task_models, dict) or not task_models:
            raise ValueError(
                f"Model Catalog has no models for task type '{task_type}'."
            )
        if not isinstance(preprocessing_catalog, dict) or not preprocessing_catalog:
            raise ValueError("Preprocessing Catalog is missing or invalid.")

        history = ClarificationHistory.model_validate(
            clarification_history or {}
        )

        payload = {
            "approved_task_context": task.model_dump(mode="json"),
            "dataset_profile": dataset.model_dump(mode="json"),
            "target_profile": (
                target.model_dump(mode="json") if target is not None else None
            ),
            "task_specific_model_catalog": task_models,
            "preprocessing_catalog": preprocessing_catalog,
            "previous_planning_clarifications": [
                item.model_dump(mode="json") for item in history.planning
            ],
            "excluded_columns": _to_jsonable(excluded_columns or []),
            "revision_feedback": _to_jsonable(revision_feedback),
            "previous_plan": _to_jsonable(previous_plan),
        }

        structured_llm = self.phase1_llm.with_structured_output(Phase1Output)
        validation_feedback = None
        phase1_output = None
        last_details = ""
        for attempt in range(MAX_PHASE1_VALIDATION_RETRIES + 1):
            request_payload = dict(payload)
            if validation_feedback:
                request_payload["validation_feedback"] = validation_feedback
                request_payload["previous_invalid_output"] = _to_jsonable(phase1_output)
                print(
                    f"[Planning Phase 1] Validation repair attempt "
                    f"{attempt}/{MAX_PHASE1_VALIDATION_RETRIES}..."
                )

            response = structured_llm.invoke([
                ("system", PHASE1_SYSTEM_PROMPT),
                ("human", json.dumps(request_payload, ensure_ascii=False, default=str)),
            ], **llm_callbacks("planning_phase1"))

            phase1_output = (
                response
                if isinstance(response, Phase1Output)
                else Phase1Output.model_validate(response)
            )

            validation = validate_phase1(
                output=phase1_output,
                columns={column.name for column in dataset.columns},
                task_type=task.task_type,
                target_column=task.target_column,
                excluded_columns=excluded_columns,
                dataset_profile=dataset,
                model_catalog=model_catalog,
                preprocessing_catalog=preprocessing_catalog,
            )
            if validation.is_valid:
                return phase1_output

            last_details = "\n".join(
                f"- [{issue.code}] {issue.field}: {issue.message}"
                for issue in validation.errors
            )
            validation_feedback = (
                "Your previous Phase 1 output failed deterministic validation. "
                "Fix every issue below. Preserve all valid decisions and obey the "
                "semantic types and preprocessing catalog.\n" + last_details
            )

        raise ValueError(
            f"Planning Phase 1 output failed validation after "
            f"{MAX_PHASE1_VALIDATION_RETRIES + 1} attempts:\n{last_details}"
        )

    def run_phase2(
        self,
        *,
        task_context: TaskContext | dict[str, Any],
        dataset_profile: DatasetProfile | dict[str, Any],
        target_profile: TargetProfile | dict[str, Any] | None,
        phase1_output: Phase1Output | dict[str, Any],
        metrics_catalog: dict[str, Any],
        splits_catalog: dict[str, Any],
    ) -> Phase2Output:
        """Create the experiment-wide evaluation and data-split configuration."""
        if self.phase2_llm is None:
            raise RuntimeError("Planning Phase 2 LLM is not configured.")

        task = TaskContext.model_validate(task_context)
        dataset = DatasetProfile.model_validate(dataset_profile)
        phase1 = Phase1Output.model_validate(phase1_output)
        target = (
            TargetProfile.model_validate(target_profile)
            if target_profile is not None
            else None
        )

        task_type = (
            task.task_type.value
            if isinstance(task.task_type, TaskType)
            else task.task_type
        )
        if phase1.clarification_needed:
            raise ValueError(
                "Planning Phase 2 cannot run while Phase 1 clarification is pending."
            )
        if not phase1.models:
            raise ValueError("Planning Phase 2 requires at least one Phase 1 model.")

        if task.task_type == TaskType.CLUSTERING:
            if target is not None:
                raise ValueError("Clustering must not receive a TargetProfile.")
        else:
            if target is None:
                raise ValueError(
                    "Classification and regression require a confirmed TargetProfile."
                )
            if target.target_column != task.target_column:
                raise ValueError(
                    "TargetProfile target_column must match the approved TaskContext."
                )
            if target.task_type != task.task_type:
                raise ValueError(
                    "TargetProfile task_type must match the approved TaskContext."
                )

        metric_options = metrics_catalog.get(task_type)
        split_options = splits_catalog.get(task_type)
        if not isinstance(metric_options, dict) or not metric_options.get("directions"):
            raise ValueError(f"Metrics Catalog has no valid entries for '{task_type}'.")
        if not isinstance(split_options, list) or not split_options:
            raise ValueError(f"Splits Catalog has no strategies for '{task_type}'.")

        payload = {
            "approved_task_context": task.model_dump(mode="json"),
            "dataset_profile": dataset.model_dump(mode="json"),
            "target_profile": target.model_dump(mode="json") if target else None,
            "phase1_selected_models": [
                model.model_dump(mode="json") for model in phase1.models
            ],
            "task_specific_metrics_catalog": metric_options,
            "task_specific_split_strategies": split_options,
            "default_test_size": splits_catalog.get("default_test_size", 0.2),
        }

        structured_llm = self.phase2_llm.with_structured_output(Phase2Output)
        response = structured_llm.invoke([
            ("system", PHASE2_SYSTEM_PROMPT),
            ("human", json.dumps(payload, ensure_ascii=False, default=str)),
        ], **llm_callbacks("planning_phase2"))
        result = (
            response
            if isinstance(response, Phase2Output)
            else Phase2Output.model_validate(response)
        )

        validation = validate_phase2(output=result, task_type=task.task_type)
        if not validation.is_valid:
            details = "\n".join(
                f"- [{issue.code}] {issue.field}: {issue.message}"
                for issue in validation.errors
            )
            raise ValueError(f"Planning Phase 2 output failed validation:\n{details}")

        shared = result.shared_configuration
        evaluation = shared.evaluation
        allowed_metrics = set(metric_options["directions"])
        selected_metrics = [evaluation.primary_metric, *evaluation.secondary_metrics]
        if evaluation.primary_metric not in metric_options.get("primary_candidates", []):
            raise ValueError(
                f"Primary metric '{evaluation.primary_metric}' is not an allowed primary candidate."
            )
        if any(metric not in allowed_metrics for metric in selected_metrics):
            invalid = sorted(set(selected_metrics) - allowed_metrics)
            raise ValueError(f"Metrics are not present in Metrics Catalog: {invalid}")
        if len(selected_metrics) != len(set(selected_metrics)):
            raise ValueError("Primary and secondary metrics must be unique.")
        split = shared.data_split
        if split.strategy not in split_options:
            raise ValueError(
                f"Data split strategy '{split.strategy}' is not allowed for '{task_type}'."
            )
        if split.strategy in ("stratified", "random"):
            if split.test_size is None:
                raise ValueError(f"{split.strategy} requires test_size.")
            if split.test_size * dataset.row_count < 1 or (1 - split.test_size) * dataset.row_count < 1:
                raise ValueError("Data split test_size leaves an empty train or test set.")
        elif split.strategy == "kfold":
            if split.n_splits is None or split.n_splits > dataset.row_count:
                raise ValueError("kfold n_splits must be between 2 and dataset row_count.")

        return result

    def run_revision(self, **context):
        return self.run_phase1(**context)
