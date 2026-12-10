
from dataclasses import dataclass, field
from enum import Enum

from core.contracts.schemas import AssessmentResult, DatasetProfile, TaskType


class AssessmentValidationStatus(str, Enum):
    VALID = "valid"
    CLARIFICATION_REQUIRED = "clarification_required"
    INVALID = "invalid"


@dataclass(frozen=True)
class AssessmentValidationResult:
    status: AssessmentValidationStatus
    assessment: AssessmentResult
    errors: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.status == AssessmentValidationStatus.VALID


class AssessmentValidator:
    """Validate AssessmentResult against DatasetProfile and task semantics."""

    CONTINUOUS_UNIQUE_COUNT_THRESHOLD = 20
    CONTINUOUS_UNIQUE_PERCENTAGE_THRESHOLD = 10.0

    def validate(
        self,
        assessment: AssessmentResult | dict,
        dataset_profile: DatasetProfile | dict,
    ) -> AssessmentValidationResult:
        result = AssessmentResult.model_validate(assessment)
        dataset = DatasetProfile.model_validate(dataset_profile)
        columns = {column.name: column for column in dataset.columns}
        errors: list[str] = []
        questions: list[str] = []

        if not result.objective.strip():
            errors.append("Assessment objective must not be empty.")

        target = result.target_column
        if target is not None and target not in columns:
            errors.append(
                f"Target column {target!r} does not exist in DatasetProfile."
            )

        excluded_names = [item.column for item in result.excluded_columns]
        if len(excluded_names) != len(set(excluded_names)):
            errors.append("Excluded columns contain duplicates.")

        unknown_excluded = sorted(set(excluded_names) - set(columns))
        if unknown_excluded:
            errors.append(
                "Excluded columns contain unknown dataset columns: "
                + ", ".join(unknown_excluded)
            )

        if target is not None and target in set(excluded_names):
            errors.append("Target column cannot also be excluded.")

        if result.task_type == TaskType.CLUSTERING:
            if target is not None or result.target_source is not None:
                errors.append("Clustering must not define a target or target source.")
        elif not result.clarification_needed:
            if target is None or result.target_source is None:
                errors.append(
                    "A completed supervised assessment requires a target and target source."
                )

        if errors:
            return AssessmentValidationResult(
                status=AssessmentValidationStatus.INVALID,
                assessment=result,
                errors=errors,
            )

        if result.clarification_needed:
            return AssessmentValidationResult(
                status=AssessmentValidationStatus.CLARIFICATION_REQUIRED,
                assessment=result,
                questions=list(result.questions or []),
            )

        if result.task_type != TaskType.CLUSTERING and target is not None:
            target_profile = columns[target]
            semantic_type = target_profile.semantic_type

            if result.task_type == TaskType.REGRESSION and semantic_type != "numerical":
                questions.append(
                    f"The selected target '{target}' is profiled as {semantic_type}, "
                    "not numerical. Do you intend to predict a numeric value, or "
                    "should the target/task definition be clarified?"
                )

            elif result.task_type == TaskType.CLASSIFICATION:
                if semantic_type in {"text", "datetime", "other"}:
                    questions.append(
                        f"The selected classification target '{target}' is profiled "
                        f"as {semantic_type}. Please clarify how its values should "
                        "represent classes."
                    )
                elif semantic_type == "numerical":
                    unique_count = target_profile.unique_count
                    unique_percentage = target_profile.unique_percentage
                    if (
                        unique_count > self.CONTINUOUS_UNIQUE_COUNT_THRESHOLD
                        and unique_percentage > self.CONTINUOUS_UNIQUE_PERCENTAGE_THRESHOLD
                    ):
                        questions.append(
                            f"The selected classification target '{target}' is numeric "
                            f"with {unique_count} unique values ({unique_percentage:.1f}% "
                            "unique), which may indicate a continuous value. Do you "
                            "intend classification with defined classes, or numeric "
                            "prediction?"
                        )

        if questions:
            return AssessmentValidationResult(
                status=AssessmentValidationStatus.CLARIFICATION_REQUIRED,
                assessment=result,
                questions=questions,
            )

        return AssessmentValidationResult(
            status=AssessmentValidationStatus.VALID,
            assessment=result,
        )


def validate_assessment(
    assessment: AssessmentResult | dict,
    dataset_profile: DatasetProfile | dict,
) -> AssessmentValidationResult:
    return AssessmentValidator().validate(assessment, dataset_profile)
