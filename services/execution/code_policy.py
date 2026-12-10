from __future__ import annotations

import ast

from core.contracts.execution_request import ExecutionRequest
from services.execution.code_validator import CodeValidationReport, PythonCodeValidator

ALLOWED_WRITE_TARGETS = {"results.json", "model.pkl"}
# Names that conventionally hold the full (un-split) data. Fitting on them leaks test rows.
FULL_DATA_NAMES = {"X", "y", "df", "data", "X_all", "y_all", "X_full", "y_full", "dataset", "features"}
FIT_METHODS = {"fit", "fit_transform"}


class ModelCodeValidator:
    def __init__(self, base: PythonCodeValidator | None = None):
        self.base = base or PythonCodeValidator()

    def validate(self, code: str, request: ExecutionRequest) -> CodeValidationReport:
        report = self.base.validate(code)
        errors = list(report.errors)
        if not report.is_valid and any(e.startswith("Syntax error") for e in errors):
            return CodeValidationReport(False, tuple(errors))
        tree = ast.parse(code)
        literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
            n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}

        if "test_indices" in literals or "test_indices" in names:
            errors.append("Held-out test indices are forbidden in development scripts; test rows are available only to the final evaluator.")
        if "model_config.json" not in literals:
            errors.append("Script must read model_config.json.")
        if "hyperparameters" not in literals:
            errors.append("Script must take hyperparameters from model_config['hyperparameters'].")
        if request.model.algorithm not in names | literals:
            errors.append(f"Script does not reference the planned algorithm '{request.model.algorithm}'.")
        for metric in [request.primary_metric, *request.secondary_metrics]:
            if metric not in literals and metric not in names:
                errors.append(f"Script does not compute planned metric '{metric}'.")

        errors += self._write_targets(tree)
        errors += self._literal_hyperparameter_fidelity(tree, request)
        errors += self._leakage(tree)
        return CodeValidationReport(not errors, tuple(dict.fromkeys(errors)))

    @staticmethod
    def _write_targets(tree) -> list[str]:
        errors = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                lits = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                lits += [k.value.value for k in node.keywords if isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)]
                if any(m in lits for m in ("w", "wb", "a", "a+", "w+", "x")):
                    target = lits[0] if lits else None
                    if target not in ALLOWED_WRITE_TARGETS:
                        errors.append(f"Writing to '{target}' is not allowed; only {sorted(ALLOWED_WRITE_TARGETS)}.")
        return errors

    @staticmethod
    def _literal_hyperparameter_fidelity(tree, request: ExecutionRequest) -> list[str]:
        """A hard-coded keyword whose name is a planned hyperparameter must equal the plan value."""
        planned = request.model.hyperparameters
        errors = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg in planned and isinstance(kw.value, ast.Constant) and kw.value.value != planned[kw.arg]:
                        errors.append(
                            f"Hyperparameter '{kw.arg}' is hard-coded as {kw.value.value!r} but the plan "
                            f"({request.mode}) requires {planned[kw.arg]!r}. Read it from model_config.json.")
        return errors

    @staticmethod
    def _leakage(tree) -> list[str]:
        errors = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in FIT_METHODS and node.args:
                first = node.args[0]
                if isinstance(first, ast.Name) and first.id in FULL_DATA_NAMES:
                    errors.append(
                        f"Possible data leakage: '.{node.func.attr}({first.id})' fits on un-split data; "
                        "fit only on the train rows from split_indices.json.")
        return errors
