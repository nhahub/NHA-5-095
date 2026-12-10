from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any


@dataclass(frozen=True)
class WorkflowError:
    error_code: str
    error_type: str
    source_node: str
    message: str
    retryable: bool
    retry_count: int = 0
    recovery_action: str = "stop"
    fatal: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


INTERNAL_ERROR_TYPES = (ValueError, TypeError, KeyError, IndexError, AttributeError, AssertionError)
_KNOWN_STATUSES = {400, 401, 402, 403, 404, 408, 409, 413, 424, 429, 500, 502, 503, 504}
_STATUS_IN_TEXT = re.compile(
    r"(?:\b(?:error code|status code|status|http|code)[:= ]+"          # "Error code: 429", "HTTP 503", "status=502"
    r"|^(?:[\w.\- ]{1,60}: ){0,2})"                                     # "RuntimeError: 429 ...", "failed to create sandbox: 404 ..."
    r"(\d{3})(?=\s|[:\-\u2013.,;)]|$)")
_DAILY_LIMIT_PHRASES = ("free-models-per-day", "free models per day", "daily limit", "daily quota",
                        "per-day request limit", "limit of free requests per day")
_TIMEOUT_PHRASES = ("timed out", "timeoutexception", "timeouterror", "deadline exceeded", "read timeout",
                    "connect timeout", "request timeout", "sandbox timeout", "gateway timeout")
_INFRA_PHRASES = ("sandbox channel", "channel closed", "failed to create sandbox", "e2b api error", "service unavailable",
                  "connection reset", "connection error", "temporarily unavailable", "sdk is not installed",
                  "rate limit", "too many requests", "quota", "sandbox was not found", "kernel died", "kernel restarted")
_REQUIRED_SANDBOX_LIBS = {"pandas", "numpy", "scipy", "sklearn", "joblib"}
_TEMPLATE_NOT_FOUND = re.compile(r"template\W.{0,80}not found|not found.{0,40}template")


def http_status(exc: BaseException | None = None, text: str = "", *, trust_text: bool = True) -> int | None:
    """HTTP status of an error: from the exception first, then (optionally) an unmistakable position in its text."""
    for obj in (exc, getattr(exc, "response", None)):
        for attr in ("status_code", "http_status", "status"):
            value = getattr(obj, attr, None)
            if isinstance(value, int) and 100 <= value <= 599:
                return value
    if not trust_text or isinstance(exc, INTERNAL_ERROR_TYPES):
        return None
    match = _STATUS_IN_TEXT.search((text or "").lower())
    return int(match.group(1)) if match and int(match.group(1)) in _KNOWN_STATUSES else None


def is_daily_limit(text: str) -> bool:
    low = (text or "").lower()
    return any(x in low for x in _DAILY_LIMIT_PHRASES)


def missing_sandbox_library(text: str) -> str | None:
    """Name of a REQUIRED library that is absent from the sandbox template, else None.

    `No module named 'sklearn.foo'` (a submodule) is a script bug the agent can repair; a missing top-level
    required library means the E2B template itself is incomplete, which no script change can fix."""
    match = re.search(r"no module named ['\"]([\w.]+)['\"]", (text or "").lower())
    if match and match.group(1) in _REQUIRED_SANDBOX_LIBS:
        return match.group(1)
    return None


def is_configuration_problem(text: str, exc: BaseException | None = None) -> bool:
    """Template missing / SDK missing / bad credentials / incomplete template: retrying cannot help."""
    low = (text or "").lower()
    status = http_status(exc, text)
    return (status in {401, 403, 404} or bool(_TEMPLATE_NOT_FOUND.search(low)) or "sdk is not installed" in low
            or missing_sandbox_library(text) is not None
            or any(x in low for x in ("unauthorized", "forbidden", "invalid api key")))


def is_infrastructure_problem(text: str, exc: BaseException | None = None, *, from_script: bool = False) -> bool:
    """Transient sandbox/provider trouble. `from_script=True` is for tracebacks of the generated train.py:
    a script never receives an HTTP status, so only sandbox/kernel failure phrases count there."""
    low = (text or "").lower()
    if missing_sandbox_library(text) is not None or is_daily_limit(text):
        return False
    phrases = _INFRA_PHRASES + _TIMEOUT_PHRASES
    if from_script:
        phrases = ("sandbox channel", "channel closed", "failed to create sandbox", "e2b api error", "connection reset",
                   "kernel died", "kernel restarted", "sandbox was not found", "timed out", "timeoutexception", "deadline exceeded")
        return any(x in low for x in phrases)
    status = http_status(exc, text)
    return status in {408, 424, 429, 500, 502, 503, 504} or any(x in low for x in phrases)


def classify_workflow_error(source_node: str, exc: BaseException, *, retry_count: int = 0, trust_text: bool = True) -> WorkflowError:
    message = f"{type(exc).__name__}: {exc}"
    lower = message.lower()
    status = http_status(exc, message, trust_text=trust_text)
    daily_limit = is_daily_limit(lower)
    missing_lib = missing_sandbox_library(lower)
    if missing_lib:
        return WorkflowError("SANDBOX_ENVIRONMENT", "configuration", source_node, message, False, retry_count,
                             "rebuild_e2b_template_with_required_libraries", True)
    if daily_limit:
        return WorkflowError("DAILY_PROVIDER_LIMIT", "provider_quota", source_node, message, False,
                             retry_count, "wait_for_provider_quota_reset_or_change_model", True)
    if "lengthfinishreasonerror" in lower or "length limit was reached" in lower or "finish_reason=length" in lower:
        return WorkflowError("OUTPUT_TRUNCATED", "provider_request", source_node, message, False, retry_count,
                             "raise_<AGENT>_LLM_MAX_TOKENS_or_use_a_non_reasoning_model", True)
    if status == 413 or any(x in lower for x in ("context length exceeded", "prompt is too long", "request too large", "payload too large")):
        return WorkflowError("REQUEST_TOO_LARGE", "provider_request", source_node, message, False,
                             retry_count, "reduce_prompt_or_output_tokens", True)
    if status == 404 or _TEMPLATE_NOT_FOUND.search(lower):
        return WorkflowError("RESOURCE_NOT_FOUND", "configuration", source_node, message, False,
                             retry_count, "verify_resource_or_template_id", True)
    if "sdk is not installed" in lower or "e2b sdk is not installed" in lower:
        return WorkflowError("SANDBOX_NOT_CONFIGURED", "configuration", source_node, message, False,
                             retry_count, "install_or_configure_e2b_sdk", True)
    if status == 429 or any(x in lower for x in ("rate limit", "too many requests")):
        return WorkflowError("RATE_LIMIT", "provider", source_node, message, True, retry_count, "retry_with_backoff", True)
    if status in {500, 502, 503, 504} or any(x in lower for x in _TIMEOUT_PHRASES + ("connection reset", "temporarily unavailable")):
        return WorkflowError("TRANSIENT_SERVICE", "infrastructure", source_node, message, True, retry_count, "retry_with_backoff", True)
    if status == 402 or any(x in lower for x in ("insufficient_quota", "insufficient credits", "payment required", "credits exhausted")):
        return WorkflowError("BILLING_OR_CREDITS", "account", source_node, message, False, retry_count, "request_account_action", True)
    if status in {401, 403} or any(x in lower for x in ("unauthorized", "forbidden", "invalid api key", "authentication")):
        return WorkflowError("AUTH_OR_PERMISSION", "configuration", source_node, message, False, retry_count, "request_credentials_or_permission_fix", True)
    if status == 424:
        return WorkflowError("DEPENDENCY_FAILURE", "infrastructure", source_node, message, True, retry_count, "inspect_dependency_then_retry_if_transient", True)
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return WorkflowError("VALIDATION_OR_CONTRACT", "validation", source_node, message, False, retry_count, "correct_input_or_contract", True)
    return WorkflowError("UNCLASSIFIED", "application", source_node, message, False, retry_count, "inspect_error_and_stop", True)


_SCRIPT_STAGES = {"sandbox_execution", "training", "evaluation", "artifact_collection", "code_validation", "pipeline_building"}


def classify_model_failures(failed_models: list[Any]) -> WorkflowError | None:
    """Choose the most actionable structured error when every planned model failed."""
    if not failed_models:
        return None
    priority = {
        "DAILY_PROVIDER_LIMIT": 0,
        "AUTH_OR_PERMISSION": 1,
        "BILLING_OR_CREDITS": 2,
        "REQUEST_TOO_LARGE": 3,
        "OUTPUT_TRUNCATED": 3,
        "RESOURCE_NOT_FOUND": 4,
        "RATE_LIMIT": 5,
        "TRANSIENT_SERVICE": 6,
        "SANDBOX_ENVIRONMENT": 4,
        "VALIDATION_OR_CONTRACT": 7,
        "DEPENDENCY_FAILURE": 8,
        "MODEL_EXECUTION_FAILED": 9,
        "UNCLASSIFIED": 10,
    }
    classified = []
    for failed in failed_models:
        message = getattr(failed, "error", None) or (failed.get("error") if isinstance(failed, dict) else "Unknown model failure")
        attempts = getattr(failed, "attempts", 1) if not isinstance(failed, dict) else failed.get("attempts", 1)
        stage = getattr(failed, "failure_stage", None) if not isinstance(failed, dict) else failed.get("failure_stage")
        retries = max(0, int(attempts or 1) - 1)
        if stage in _SCRIPT_STAGES and not is_daily_limit(str(message)) and missing_sandbox_library(str(message)) is None:
            # The text is the generated script's own traceback: numbers in it are data, not HTTP statuses.
            error = WorkflowError("MODEL_EXECUTION_FAILED", "model_execution", "execution_agent", str(message), False, retries,
                                  "inspect_model_logs_or_revise_the_plan", True)
        else:
            error = classify_workflow_error("execution_agent", RuntimeError(str(message)), retry_count=retries)
        classified.append(error)
    return min(classified, key=lambda item: priority.get(item.error_code, 99))


_AGENT_FOR_NODE = (("assessment", "ASSESSMENT"), ("planning", "PLANNING"), ("critic", "CRITIC"), ("reporting", "REPORTING"),
                   ("optimization_planning", "OPTIMIZATION"), ("execution", "EXECUTION"))


def recovery_hint(error: dict) -> str:
    """Plain-language next step for a structured workflow error (shown by the CLI)."""
    code, node = error.get("error_code"), error.get("source_node") or ""
    agent = next((a for prefix, a in _AGENT_FOR_NODE if node.startswith(prefix)), "<AGENT>")
    hints = {
        "DAILY_PROVIDER_LIMIT": "The provider's daily free quota is exhausted. Wait for the reset, add credits, or point that agent "
                                f"to another model/provider in .env ({agent}_LLM_PROVIDER / {agent}_LLM_MODEL).",
        "RATE_LIMIT": "Temporary rate limit. Wait a minute, then continue.",
        "TRANSIENT_SERVICE": "Temporary provider/sandbox trouble. Wait a little, then continue.",
        "BILLING_OR_CREDITS": "The provider account has no credits. Top up or switch provider/model in .env.",
        "AUTH_OR_PERMISSION": "A credential is wrong or lacks permission. Check the provider API key and E2B_API_KEY in .env.",
        "REQUEST_TOO_LARGE": f"The request is too large for the model. Use a model with a larger context or lower {agent}_LLM_MAX_TOKENS.",
        "OUTPUT_TRUNCATED": f"The model ran out of output tokens (reasoning models spend them on thinking). Set {agent}_LLM_MAX_TOKENS higher "
                            "(e.g. 32000) or use a non-reasoning model for this agent.",
        "RESOURCE_NOT_FOUND": "A model name or the E2B template was not found. Check the *_LLM_MODEL values and E2B_TEMPLATE_ID, "
                              "then run `python check_sandbox.py`.",
        "SANDBOX_NOT_CONFIGURED": "The E2B SDK/credentials are missing. Run `pip install -r requirements.txt` and set E2B_API_KEY.",
        "SANDBOX_ENVIRONMENT": "The E2B template is missing a required library. Rebuild it (docs/E2B_TEMPLATE.md) and run `python check_sandbox.py`.",
        "MODEL_EXECUTION_FAILED": "The generated training code failed for every model even after repairs. Check the logs under the "
                                  "experiment's models/ folder or use a stronger EXECUTION model.",
        "VALIDATION_OR_CONTRACT": "An input or an LLM output violated the contract. See the message; a different model usually fixes it.",
        "DEPENDENCY_FAILURE": "An upstream dependency failed. Inspect it, then continue.",
    }
    return hints.get(code, "Inspect the error message above.")
