from dataclasses import dataclass, field
import json
from typing import Any, Callable

from core.workflow_limits import MAX_ASSESSMENT_ROUNDS, MAX_PLANNING_CLARIFICATION_ROUNDS, MAX_PLAN_BUILD_ATTEMPTS

@dataclass
class Orchestrator:
    assessment: Any = None
    planning: Any = None
    execution: Any = None
    critic: Any = None
    tracking: Any = None
    registry: Any = None
    reporting: Any = None
    approved_excluded_columns: list[str] = field(default_factory=list)


    def create_execution_plan(
        self,
        *,
        user_objective: str,
        dataframe,
        dataset_profile,
        dataset_hash: str,
        model_catalog: dict,
        preprocessing_catalog: dict,
        metrics_catalog: dict,
        splits_catalog: dict,
        experiment_id: str,
        request_clarification: Callable[[str], str],
        approve_assessment: Callable[[Any], bool],
        request_assessment_revision: Callable[[Any], str],
        clarification_history=None,
        plan_version: int = 1,
        random_state: int = 42,
    ):
        """Run Assessment through validated ExecutionPlan creation.

        User interaction is injected through callbacks so the Orchestrator owns
        workflow order without depending on a specific CLI or UI. Execution is
        deliberately not started by this method.
        """
        from core.contracts.schemas import (
            Clarification, ClarificationHistory, TaskContext, TaskType,
        )
        from services.profiling.dataset_profiler import profile_target
        from services.plan_builder.builder import build_execution_plan
        from services.validation.assessment_validator import (
            AssessmentValidationStatus, AssessmentValidator,
        )
        from services.validation.validator import validate_execution_plan

        if self.assessment is None:
            raise RuntimeError("Assessment Agent is not configured.")
        if self.planning is None:
            raise RuntimeError("Planning Agent is not configured.")
        if not callable(request_clarification):
            raise TypeError("request_clarification callback is required.")
        if not callable(approve_assessment):
            raise TypeError("approve_assessment callback is required.")
        if not callable(request_assessment_revision):
            raise TypeError("request_assessment_revision callback is required.")

        history = ClarificationHistory.model_validate(clarification_history or {})
        current_objective = user_objective
        validator = AssessmentValidator()

        # Assessment + clarification loop. No TargetProfile is created here.
        for assessment_round in range(MAX_ASSESSMENT_ROUNDS):
            print("\n[Assessment] Calling Assessment Agent...")
            assessment = self.assessment.run(
                user_objective=current_objective,
                dataset_profile=dataset_profile,
                clarification_history=history,
            )
            checked = validator.validate(assessment, dataset_profile)
            if checked.status == AssessmentValidationStatus.INVALID:
                raise ValueError(
                    "Assessment validation failed: " + "; ".join(checked.errors)
                )
            if assessment.clarification_needed or checked.status == AssessmentValidationStatus.CLARIFICATION_REQUIRED:
                questions = assessment.questions or checked.questions
                if not questions:
                    raise ValueError("Assessment requires clarification but returned no questions.")
                for question in questions:
                    answer = request_clarification(question)
                    if not isinstance(answer, str) or not answer.strip():
                        raise ValueError("Clarification answers must not be empty.")
                    history.assessment.append(Clarification(question=question, answer=answer.strip()))
                continue

            # Objective, task type, and target are approved as one unit.
            if approve_assessment(assessment):
                break
            correction = request_assessment_revision(assessment)
            if not isinstance(correction, str) or not correction.strip():
                raise ValueError("An assessment correction is required when approval is declined.")
            history.assessment.append(Clarification(
                question="User correction after reviewing Objective, Task Type, and Target",
                answer=correction.strip(),
            ))
            current_objective = (
                current_objective
                + "\nUser correction after reviewing the assessment: "
                + correction.strip()
            )
        else:
            raise RuntimeError(f"Assessment exceeded {MAX_ASSESSMENT_ROUNDS} interaction rounds.")

        self.approved_excluded_columns = [item.column for item in assessment.excluded_columns]
        task_type = TaskType(assessment.task_type)
        target_profile = None
        if task_type != TaskType.CLUSTERING:
            # Target profiling is intentionally gated by explicit user approval.
            target_profile = profile_target(
                dataframe, target=assessment.target_column, task_type=task_type
            )

        task_context = TaskContext(
            objective=assessment.objective,
            task_type=task_type,
            target_column=assessment.target_column,
        )

        # Planning Phase 1 + its own clarification loop.
        for planning_round in range(MAX_PLANNING_CLARIFICATION_ROUNDS):
            print("\n[Planning Phase 1] Calling Planning Agent...")
            phase1 = self.planning.run_phase1(
                task_context=task_context,
                dataset_profile=dataset_profile,
                target_profile=target_profile,
                model_catalog=model_catalog,
                preprocessing_catalog=preprocessing_catalog,
                clarification_history=history,
                excluded_columns=[
                    item.model_dump(mode="json") for item in assessment.excluded_columns
                ],
            )
            if not phase1.clarification_needed:
                break
            for question in phase1.questions:
                answer = request_clarification(question)
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("Planning clarification answers must not be empty.")
                history.planning.append(Clarification(question=question, answer=answer.strip()))
        else:
            raise RuntimeError(f"Planning Phase 1 exceeded {MAX_PLANNING_CLARIFICATION_ROUNDS} clarification rounds.")

        validation_feedback = None
        for plan_attempt in range(MAX_PLAN_BUILD_ATTEMPTS):
            if plan_attempt > 0:
                print("\n[Planning Phase 1] Retrying after ExecutionPlan validation feedback...")
                phase1 = self.planning.run_phase1(
                    task_context=task_context, dataset_profile=dataset_profile,
                    target_profile=target_profile, model_catalog=model_catalog,
                    preprocessing_catalog=preprocessing_catalog,
                    clarification_history=history,
                    excluded_columns=[item.model_dump(mode="json") for item in assessment.excluded_columns],
                    revision_feedback=validation_feedback,
                )
                if phase1.clarification_needed:
                    raise RuntimeError("Planning requested clarification during the bounded validation-repair attempt.")

            print("\n[Planning Phase 2] Calling Planning Agent...")
            phase2 = self.planning.run_phase2(
                task_context=task_context, dataset_profile=dataset_profile,
                target_profile=target_profile, phase1_output=phase1,
                metrics_catalog=metrics_catalog, splits_catalog=splits_catalog,
            )

            print("\n[Plan Builder] Building ExecutionPlan...")
            plan = build_execution_plan(
                experiment_id=experiment_id, plan_version=plan_version,
                dataset_hash=dataset_hash, task_context=task_context.model_dump(mode="json"),
                phase1=phase1, phase2=phase2, model_catalog=model_catalog,
                random_state=random_state,
            )
            print("\n[ExecutionPlan Validation] Validating final plan...")
            validation = validate_execution_plan(
                plan, columns={column.name for column in dataset_profile.columns}
            )
            if validation.is_valid:
                return plan
            validation_feedback = "ExecutionPlan validation failed. Correct only these issues and preserve approved task context:\n" + "\n".join(
                f"- [{issue.code}] {issue.field}: {issue.message}"
                for issue in validation.errors
            )

        raise ValueError(
            f"ExecutionPlan validation failed after {MAX_PLAN_BUILD_ATTEMPTS} bounded attempts:\n{validation_feedback}"
        )

    def revise_execution_plan(self, *, current_plan, feedback: str, dataset_profile, dataframe,
                              model_catalog: dict, preprocessing_catalog: dict, metrics_catalog: dict,
                              splits_catalog: dict, random_state: int = 42):
        from services.plan_builder.revision import revise_execution_plan
        return revise_execution_plan(
            planning=self.planning, approved_excluded_columns=self.approved_excluded_columns,
            current_plan=current_plan, feedback=feedback, dataset_profile=dataset_profile,
            dataframe=dataframe, model_catalog=model_catalog,
            preprocessing_catalog=preprocessing_catalog, metrics_catalog=metrics_catalog,
            splits_catalog=splits_catalog, random_state=random_state,
        )

    def create_optimization_plan(
        self, *, current_plan, suggestions, dataset_profile, dataframe,
        model_catalog: dict, preprocessing_catalog: dict, optimization_catalog: dict,
    ):
        """Create one bounded optimization plan while preserving all baseline decisions."""
        from core.contracts.schemas import TaskType, ExecutionPlan
        from services.profiling.dataset_profiler import profile_target

        if self.planning is None:
            raise RuntimeError("Planning Agent is not configured.")
        if not suggestions:
            raise ValueError("At least one validated optimization suggestion is required.")

        task_type = current_plan.task_context.task_type
        target_profile = None if task_type == TaskType.CLUSTERING else profile_target(
            dataframe, target=current_plan.task_context.target_column, task_type=task_type
        )
        suggestion_by_id = {item.model_id: item for item in suggestions}
        feedback_lines = [
            "Create an optimization-only revision of the previous plan.",
            "Do not change model algorithms, model IDs, features, preprocessing, metrics, or data split.",
            "For each listed hyperparameter, choose exactly ONE scalar value from its candidate list.",
            "Never copy the candidate list itself into hyperparameters. Do not return arrays/lists as values.",
            "Do not add or remove models. Preserve all other decisions exactly.",
        ]
        for item in suggestions:
            feedback_lines.append(
                f"Model {item.model_id}: tune only these parameters using these candidate values: "
                + json.dumps(item.search_space, ensure_ascii=False)
                + f". Reason: {item.reason}"
            )
        phase1 = self.planning.run_phase1(
            task_context=current_plan.task_context, dataset_profile=dataset_profile,
            target_profile=target_profile, model_catalog=model_catalog,
            preprocessing_catalog=preprocessing_catalog,
            revision_feedback="\n".join(feedback_lines), previous_plan=current_plan,
            excluded_columns=self.approved_excluded_columns or [],
        )
        if phase1.clarification_needed:
            raise RuntimeError("Optimization Planning requested clarification; no optimization was executed.")
        phase1_by_id = {item.model_id: item for item in phase1.models}
        updated_models = []
        changed_any = False
        task_name = getattr(task_type, "value", task_type)
        for baseline_model in current_plan.models:
            suggestion = suggestion_by_id.get(baseline_model.model_id)
            if suggestion is None:
                updated_models.append(baseline_model)
                continue
            planned = phase1_by_id.get(baseline_model.model_id)
            if planned is None or planned.algorithm != baseline_model.algorithm:
                raise ValueError(f"Optimization Planning changed or omitted model {baseline_model.model_id}.")
            allowed_params = optimization_catalog.get(task_name, {}).get(baseline_model.algorithm, {}).get("hyperparameters", {})
            selected = dict(baseline_model.hyperparameters)
            proposed = planned.hyperparameters or {}
            for parameter, candidates in suggestion.search_space.items():
                if parameter not in allowed_params or not candidates:
                    continue
                value = proposed.get(parameter)
                if value is None and parameter not in proposed:
                    continue
                if isinstance(value, (list, tuple, dict, set)):
                    raise ValueError(
                        f"Optimization Planning must select one scalar value for "
                        f"{baseline_model.model_id}.{parameter}; received a candidate collection."
                    )
                if value not in candidates or value not in allowed_params[parameter]:
                    raise ValueError(
                        f"Optimization Planning selected unsupported value {value!r} for "
                        f"{baseline_model.model_id}.{parameter}. Allowed: {candidates}."
                    )
                if selected.get(parameter) != value:
                    selected[parameter] = value
                    changed_any = True
            updated_models.append(baseline_model.model_copy(update={"hyperparameters": selected}))
        if not changed_any:
            raise ValueError("Optimization Planning did not select any new catalog-approved hyperparameter values.")
        optimized = current_plan.model_copy(update={
            "plan_version": current_plan.plan_version + 1,
            "models": updated_models,
        })
        return ExecutionPlan.model_validate(optimized.model_dump(mode="python"))

    def execute_plan(self, *, execution_plan, dataframe, dataset_profile, dataset_bytes=None):
        """Execute an already validated and approved immutable ExecutionPlan."""
        if self.execution is None:
            raise RuntimeError("Execution Agent is not configured.")
        result = self.execution.run(
            execution_plan=execution_plan,
            dataframe=dataframe,
            dataset_profile=dataset_profile,
            **({"dataset_bytes": dataset_bytes} if dataset_bytes is not None else {}),
        )
        if result.execution_plan != execution_plan:
            raise ValueError("Execution Agent returned a result for a different plan.")
        return result

    def review_execution(self, *, execution_plan, execution_result, dataset_profile=None, metrics_catalog=None, optimization_catalog=None, model_catalog=None, preprocessing_catalog=None, allow_optimization=True):
        """Review one completed execution; the Critic may recommend revisions but never edits the plan."""
        if self.critic is None:
            raise RuntimeError("Critic Agent is not configured.")
        critic_result = self.critic.run(
            execution_plan=execution_plan,
            execution_result=execution_result,
            dataset_profile=dataset_profile,
            metrics_catalog=metrics_catalog,
            optimization_catalog=optimization_catalog,
            model_catalog=model_catalog,
            preprocessing_catalog=preprocessing_catalog,
            allow_optimization=allow_optimization,
        )
        if critic_result.experiment_id != execution_plan.experiment_id:
            raise ValueError("Critic returned a result for a different experiment.")
        if critic_result.plan_version != execution_plan.plan_version:
            raise ValueError("Critic returned a result for a different plan version.")
        return critic_result

    def record_execution(self, *, run_id, plan, result, report_context, revision_scope=None):
        if self.tracking:
            self.tracking.record_execution(run_id=run_id, plan=plan, result=result,
                                           report_context=report_context, revision_scope=revision_scope)

    def record_critic(self, *, run_id, experiment_id, plan_version, critic_result):
        if self.tracking:
            self.tracking.record_critic(run_id=run_id, experiment_id=experiment_id,
                                        plan_version=plan_version, critic_result=critic_result)

    def generate_report(self, *, user_approved: bool, **context):
        if not user_approved: raise PermissionError("Reporting requires explicit user approval")
        if self.reporting is None: raise RuntimeError("Reporting Agent is not configured")
        return self.reporting.run(**context)
