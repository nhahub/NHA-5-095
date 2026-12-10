from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from typing import Any

from pydantic import BaseModel, Field

from core.contracts.workflow_error import (
    is_configuration_problem, is_daily_limit, is_infrastructure_problem, missing_sandbox_library,
)

from core.contracts.execution_request import ExecutionRequest
from core.contracts.schemas import ModelResult
from services.execution.code_policy import ModelCodeValidator
from services.execution.sandbox_session import SandboxSession, RunOutcome, safe_relative_path

WRITABLE_FILES = {"train.py"}
OUTPUT_FILES = ("model.pkl", "results.json")
MAX_READ_CHARS = 8000


def is_infrastructure_error(text: str, exc: BaseException | None = None, *, from_script: bool = False) -> bool:
    """Transient sandbox/provider failure. Tracebacks of the generated script (`from_script=True`) never carry HTTP
    statuses, so a script bug mentioning "500" or a `timeout=` argument is NOT infrastructure."""
    return is_infrastructure_problem(text, exc, from_script=from_script)


def is_non_retryable_provider_limit(text: str) -> bool:
    return is_daily_limit(text)


def is_non_retryable_configuration_error(text: str, exc: BaseException | None = None) -> bool:
    return is_configuration_problem(text, exc)


class _NoArgs(BaseModel):
    pass


class _WriteArgs(BaseModel):
    path: str = Field(description="Only 'train.py' is writable.")
    content: str = Field(description="Complete file content.")


class _PathArgs(BaseModel):
    path: str


class _RunArgs(BaseModel):
    path: str = Field(default="train.py")


class _ArtifactArgs(BaseModel):
    name: str = Field(description="'results.json' or 'model.pkl'")


TOOL_SPECS: dict[str, tuple[str, type[BaseModel]]] = {
    "create_sandbox": ("Create the isolated sandbox and upload the read-only input files.", _NoArgs),
    "write_file": ("Write train.py (the only writable file).", _WriteArgs),
    "read_file": ("Read a text file from the sandbox (inputs or train.py).", _PathArgs),
    "run_code": ("Validate then run train.py. Returns SUCCESS or a precise error.", _RunArgs),
    "read_logs": ("Return stdout/stderr/error of the last run.", _NoArgs),
    "list_artifacts": ("List files currently in the sandbox and which expected outputs exist.", _NoArgs),
    "read_artifact": ("Read an output artifact: results.json (text) or model.pkl (size/sha only).", _ArtifactArgs),
}


class ExecutionToolbox:
    def __init__(self, *, session: SandboxSession, request: ExecutionRequest, input_files: dict[str, str | bytes],
                 validator: ModelCodeValidator, max_repairs: int):
        self.session, self.request, self.input_files = session, request, input_files
        self.validator, self.max_repairs = validator, max_repairs
        self._validate_development_inputs(input_files)
        self.created = False
        self.script: str | None = None
        self.failures = 0               # validation + runtime + contract failures
        self.last_run: RunOutcome | None = None
        self.last_error_stage: str | None = None
        self.last_error: str | None = None
        self.succeeded = False
        self.training_started = False
        self.model_result: ModelResult | None = None
        self.outputs: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.log_text = ""

    @staticmethod
    def _validate_development_inputs(input_files: dict[str, str | bytes]) -> None:
        split_raw = input_files.get("split_indices.json")
        dataset_raw = input_files.get("dataset.csv")
        if split_raw is None or dataset_raw is None:
            return  # small isolated toolbox tests may omit the full input contract
        split_text = split_raw.decode("utf-8") if isinstance(split_raw, bytes) else split_raw
        split = json.loads(split_text)
        if "test_indices" in split:
            raise ValueError("Development sandbox input must not contain test_indices.")
        train = split.get("train_indices")
        validation = split.get("validation_indices")
        if not isinstance(train, list) or not isinstance(validation, list):
            raise ValueError("Development split must contain train_indices and validation_indices.")
        combined = [*train, *validation]
        if len(combined) != len(set(combined)) or set(combined) != set(range(len(combined))):
            raise ValueError("Development split indices must be disjoint and cover only the reduced development dataset.")
        raw = dataset_raw if isinstance(dataset_raw, bytes) else dataset_raw.encode("utf-8")
        row_count = max(0, sum(1 for _ in csv.reader(io.StringIO(raw.decode("utf-8")))) - 1)
        if row_count != len(combined):
            raise ValueError("Sandbox dataset must contain exactly train + validation rows; held-out test rows must be absent.")

    # state
    @property
    def exhausted(self) -> bool:
        return self.failures > self.max_repairs

    @property
    def repairs_used(self) -> int:
        # A repair = a re-attempt after a failure. The first failure of a run that never succeeds is not yet a repair.
        return max(0, self.failures - (0 if self.succeeded else 1))

    def dispatch(self, name: str, args: dict[str, Any]) -> str:
        self.calls.append(name)
        if name not in TOOL_SPECS:
            return f"ERROR: unknown tool '{name}'."
        try:
            args = TOOL_SPECS[name][1].model_validate(args or {}).model_dump()
            return getattr(self, name)(**args)
        except Exception as exc:  # tool errors are returned to the model, never raised into the graph
            text = f"{type(exc).__name__}: {exc}"
            infra = is_infrastructure_error(text, exc) or is_configuration_problem(text, exc)
            if name == "create_sandbox":
                self.last_error_stage, self.last_error = ("infrastructure" if infra else "sandbox_execution"), text
            elif infra:
                self.last_error_stage, self.last_error = "infrastructure", text
            return f"TOOL_ERROR: {text}"

    # tools
    def create_sandbox(self) -> str:
        self.session.create()
        for path, content in self.input_files.items():
            self.session.write_file(path, content)
        for path, content in self.input_files.items():  # read-back verification (as in the E2B adapter)
            expected = content if isinstance(content, bytes) else content.encode("utf-8")
            if self.session.read_file(path) != expected:
                raise RuntimeError(f"Sandbox upload verification failed for '{path}'.")
        self.created = True
        return "Sandbox ready. Files: " + ", ".join(sorted(self.input_files))

    def write_file(self, path: str, content: str) -> str:
        path = safe_relative_path(path)
        if path not in WRITABLE_FILES:
            return f"REFUSED: '{path}' is read-only. Writable files: {sorted(WRITABLE_FILES)}."
        if not self.created:
            return "REFUSED: call create_sandbox first."
        self.session.write_file(path, content)
        self.script = content
        return f"Wrote {path} ({len(content)} chars)."

    def read_file(self, path: str) -> str:
        path = safe_relative_path(path)
        if path in OUTPUT_FILES[:1]:
            return "model.pkl is binary; use read_artifact."
        data = self.session.read_file(path).decode("utf-8", errors="replace")
        return data[:MAX_READ_CHARS] + ("\n…<truncated>" if len(data) > MAX_READ_CHARS else "")

    def run_code(self, path: str = "train.py") -> str:
        path = safe_relative_path(path)
        if path != "train.py":
            return "REFUSED: only train.py can be executed."
        if self.exhausted:
            return "REPAIR LIMIT REACHED: no further runs are allowed."
        if not self.created or self.script is None:
            return "REFUSED: create_sandbox and write_file('train.py') first."

        report = self.validator.validate(self.script, self.request)
        if not report.is_valid:
            return self._fail("code_validation", "VALIDATION FAILED (script not executed): " + "; ".join(report.errors))

        outcome = self.session.run_file(path)
        self.last_run = outcome
        # A returned non-infrastructure execution outcome means the script actually
        # started; an E2B channel/service failure does not consume a training slot.
        script_error = outcome.error or ""
        self.training_started = bool(outcome.ok or not is_infrastructure_error(script_error, from_script=True))
        self.log_text = (outcome.stdout + ("\n" + outcome.stderr if outcome.stderr else "")).strip()[-4000:]
        if not outcome.ok:
            missing = missing_sandbox_library(script_error)
            if missing:
                # The E2B template lacks a library the pipeline requires; no edit to train.py can fix that.
                self.training_started = False
                self.last_error_stage = "infrastructure"
                self.last_error = (f"SANDBOX ENVIRONMENT ERROR: library '{missing}' is not installed in the E2B template "
                                   f"(template not found/incomplete). Rebuild the template with the required libraries "
                                   f"(see docs/E2B_TEMPLATE.md; run `python check_sandbox.py`). Original error: {script_error[:600]}")
                return "INFRASTRUCTURE ERROR: " + self.last_error[:1500]
            stage = "infrastructure" if is_infrastructure_error(script_error, from_script=True) else "sandbox_execution"
            if stage == "infrastructure":
                self.last_error_stage, self.last_error = stage, outcome.error
                return "INFRASTRUCTURE ERROR: " + (outcome.error or "")[:1500]
            return self._fail(stage, "RUN FAILED: " + (outcome.error or "")[:2500])

        try:
            outputs = {name: self.session.read_file(name) for name in OUTPUT_FILES}
        except Exception as exc:
            return self._fail("artifact_collection", f"Expected outputs missing ({exc}). Write model.pkl and results.json.")
        problem = self._contract_problem(outputs["results.json"])
        if problem:
            return self._fail("artifact_collection", "OUTPUT CONTRACT FAILED: " + problem)
        # Persist the canonicalized result payload too, so the local artifact and
        # the verified in-memory contract cannot disagree.
        if self.model_result is not None:
            outputs["results.json"] = json.dumps(self.model_result.model_dump(mode="json"), ensure_ascii=False, indent=2).encode("utf-8")
        self.outputs, self.succeeded = outputs, True
        return "SUCCESS: train.py ran and results.json satisfies the ExecutionResult contract."

    def read_logs(self) -> str:
        if self.last_run is None:
            return "No run yet."
        return (f"ok={self.last_run.ok}\nstdout:\n{self.last_run.stdout[-3000:]}\nstderr:\n"
                f"{self.last_run.stderr[-3000:]}\nerror:\n{(self.last_run.error or '')[-3000:]}")

    def list_artifacts(self) -> str:
        files = self.session.list_files()
        present = {n: n in files for n in OUTPUT_FILES}
        return json.dumps({"files": files, "expected_outputs": present})

    def read_artifact(self, name: str) -> str:
        if name not in OUTPUT_FILES:
            return f"REFUSED: artifact must be one of {list(OUTPUT_FILES)}."
        data = self.session.read_file(name)
        if name == "model.pkl":
            return json.dumps({"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        return data.decode("utf-8", errors="replace")[:MAX_READ_CHARS]

    #  internal
    def _fail(self, stage: str, message: str) -> str:
        self.failures += 1
        self.last_error_stage, self.last_error = stage, message
        if self.exhausted:
            return message + "\nREPAIR LIMIT REACHED: stopping."
        return message + f"\n(repair attempts left: {self.max_repairs - self.failures + 1})"

    def _contract_problem(self, raw: bytes) -> str | None:
        req = self.request
        try:
            result = ModelResult.model_validate(json.loads(raw.decode("utf-8")))
        except Exception as exc:
            return f"results.json is not a valid ModelResult: {exc}"
        if (result.model_id, result.algorithm, result.model_name) != (req.model.model_id, req.model.algorithm, req.model.model_name):
            return "results.json model identity differs from the approved plan."
        expected = {req.primary_metric, *req.secondary_metrics}
        if result.metrics:
            return "metrics must be empty during development; held-out test metrics are calculated only after final model selection."
        train_metrics = self._normalize_metric_keys(result.train_metrics, expected, ("train_",))
        validation_metrics = self._normalize_metric_keys(result.validation_metrics, expected, ("validation_", "val_"))
        if set(train_metrics) != expected:
            return f"train_metrics must contain exactly the configured metric names {sorted(expected)} (without train_ prefixes)."
        if set(validation_metrics) != expected:
            return f"validation_metrics must contain exactly the configured metric names {sorted(expected)} (without validation_/val_ prefixes)."
        if result.test_index_hash != req.test_index_hash:
            return "test_index_hash must equal the approved shared split hash."
        if result.validation_index_hash != req.validation_index_hash:
            return "validation_index_hash must equal the approved shared validation split hash."
        if result.diagnostics:
            return "diagnostics must be empty during development; held-out diagnostics are calculated only after final model selection."
        if train_metrics != result.train_metrics or validation_metrics != result.validation_metrics:
            result = result.model_copy(update={"train_metrics": train_metrics, "validation_metrics": validation_metrics})
        self.model_result = result
        return None

    @staticmethod
    def _normalize_metric_keys(values: dict[str, float], expected: set[str], prefixes: tuple[str, ...]) -> dict[str, float]:
        if set(values) == expected:
            return values
        normalized: dict[str, float] = {}
        for key, value in values.items():
            metric = next((key[len(prefix):] for prefix in prefixes if key.startswith(prefix)), key)
            if metric not in expected or metric in normalized:
                return values
            normalized[metric] = value
        return normalized
