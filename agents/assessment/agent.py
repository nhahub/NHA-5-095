import json
from agents.base import Agent
from agents.assessment.prompts import ASSESSMENT_SYSTEM_PROMPT
from core.contracts.schemas import (
    AssessmentResult,
    ClarificationHistory,
    DatasetProfile,
    TaskType,
)
from services.validation.assessment_validator import (
    AssessmentValidationStatus,
    AssessmentValidator,
)
from services.tracking.tracing import llm_callbacks

class AssessmentAgent(Agent):
    """Assess a user's ML objective against a profiled CSV dataset."""

    def __init__(self, llm=None):
        self.llm = llm

    def run(
        self,
        *,
        user_objective: str,
        dataset_profile: DatasetProfile | dict,
        clarification_history: ClarificationHistory | dict | None = None,
    ) -> AssessmentResult:
        if self.llm is None:
            raise RuntimeError("Assessment LLM is not configured.")

        if not isinstance(user_objective, str) or not user_objective.strip():
            raise ValueError("user_objective must be a non-empty string.")

        dataset = DatasetProfile.model_validate(dataset_profile)
        history = ClarificationHistory.model_validate(
            clarification_history or {}
        )

        payload = {
            "user_objective": user_objective.strip(),
            "dataset_profile": dataset.model_dump(mode="json"),
            "previous_assessment_clarifications": [
                item.model_dump(mode="json") for item in history.assessment
            ],
        }

        structured_llm = self.llm.with_structured_output(AssessmentResult)
        response = structured_llm.invoke([
            ("system", ASSESSMENT_SYSTEM_PROMPT),
            ("human", json.dumps(payload, ensure_ascii=False, default=str)),
        ], **llm_callbacks("assessment"))

        response_data = (
            response.model_dump(mode="python")
            if isinstance(response, AssessmentResult)
            else dict(response) if isinstance(response, dict)
            else response
        )
        normalized = False
        if isinstance(response_data, dict):
            if response_data.get("questions") is None and not response_data.get("clarification_needed", False):
                response_data["questions"] = []
                normalized = True
            if response_data.get("excluded_columns") is None:
                response_data["excluded_columns"] = []
                normalized = True

        result = (response if isinstance(response, AssessmentResult) and not normalized
                  else AssessmentResult.model_validate(response_data))

        validation = AssessmentValidator().validate(result, dataset)
        if validation.status == AssessmentValidationStatus.INVALID:
            details = "\n".join(f"- {error}" for error in validation.errors)
            raise ValueError(f"Assessment output failed validation:\n{details}")

        if validation.status == AssessmentValidationStatus.CLARIFICATION_REQUIRED:
            # Convert semantic conflicts into an explicit user clarification.
            # The validator never changes the task type or target.
            merged_questions = list(dict.fromkeys([
                *(result.questions or []),
                *(validation.questions or []),
            ]))
            result = AssessmentResult.model_validate({
                **result.model_dump(mode="python"),
                "clarification_needed": True,
                "questions": merged_questions,
            })

        return result

    @staticmethod
    def _validate_result(
        result: AssessmentResult,
        dataset: DatasetProfile,
    ) -> None:
        """Backward-compatible strict validation helper."""
        validation = AssessmentValidator().validate(result, dataset)
        if validation.status == AssessmentValidationStatus.INVALID:
            details = "\n".join(f"- {error}" for error in validation.errors)
            raise ValueError(f"Assessment output failed validation:\n{details}")
