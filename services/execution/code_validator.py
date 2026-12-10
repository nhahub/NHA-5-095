from __future__ import annotations

import ast
from dataclasses import dataclass


ALLOWED_IMPORT_ROOTS = {
    "__future__", "json", "math", "time", "pathlib", "statistics",
    "warnings", "typing", "datetime", "os", "sys", "collections",
    "itertools", "functools", "hashlib", "csv", "re",
    "pandas", "numpy", "scipy", "sklearn", "joblib",
}
FORBIDDEN_CALL_NAMES = {"eval", "exec", "compile", "__import__", "breakpoint"}
FORBIDDEN_ATTRIBUTE_CALLS = {
    ("os", "system"), ("os", "popen"), ("os", "spawn"),
    ("os", "execv"), ("os", "execve"), ("os", "remove"),
    ("os", "unlink"), ("os", "rename"), ("os", "replace"),
    ("os", "makedirs"), ("os", "mkdir"), ("os", "rmdir"),
    ("os", "chdir"), ("os", "getenv"),
    ("subprocess", "run"), ("subprocess", "Popen"),
}
FORBIDDEN_ATTRIBUTES = {("os", "environ"), ("sys", "path"), ("sys", "modules"), ("sys", "argv")}
@dataclass(frozen=True)
class CodeValidationReport:
    is_valid: bool
    errors: tuple[str, ...] = ()


class PythonCodeValidator:
    """Static validation for generated training scripts; not a sandbox substitute."""

    def validate(self, code: str) -> CodeValidationReport:
        errors: list[str] = []
        if not isinstance(code, str) or not code.strip():
            return CodeValidationReport(False, ("Generated script is empty.",))
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return CodeValidationReport(False, (f"Syntax error at line {exc.lineno}: {exc.msg}",))

        aliases: dict[str, str] = {}
        wrote_model = False
        wrote_results = False
        read_split_indices = False
        split_reader_helpers: set[str] = set()
        split_reader_calls: set[str] = set()
        uses_iloc = False
        string_literals: set[str] = set()
        # Recognize small JSON/file helper functions, e.g. load_json(path)
        # whose body opens the supplied path and parses it.
        for function in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
            has_file_read = any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "open"
                for child in ast.walk(function)
            )
            has_json_load = any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr == "load"
                for child in ast.walk(function)
            )
            if has_file_read and has_json_load:
                split_reader_helpers.add(function.name)

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                string_literals.add(node.value)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    if root not in ALLOWED_IMPORT_ROOTS:
                        errors.append(f"Import is not allowed: {alias.name}")
                    aliases[alias.asname or root] = root
            elif isinstance(node, ast.ImportFrom):
                module = (node.module or "").split(".", 1)[0]
                if module not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"Import is not allowed: {node.module}")
                if (node.module or "").startswith("sklearn.model_selection"):
                    errors.append("Independent split utilities are forbidden; use split_indices.json.")
                if node.level:
                    errors.append("Relative imports are not allowed.")
                aliases[node.module or ""] = module
                if module == "os" and any(alias.name in {"system", "popen", "spawn", "getenv", "environ", "remove", "unlink", "rename"} for alias in node.names):
                    errors.append("Restricted os APIs cannot be imported directly.")
                if module == "sys" and any(alias.name in {"path", "modules", "argv"} for alias in node.names):
                    errors.append("Restricted sys APIs cannot be imported directly.")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in split_reader_helpers:
                    if any(
                        isinstance(arg, ast.Constant) and arg.value == "split_indices.json"
                        for arg in [*node.args, *(kw.value for kw in node.keywords)]
                    ):
                        split_reader_calls.add(node.func.id)
                if isinstance(node.func, ast.Name) and node.func.id == "train_test_split":
                    errors.append("Independent train_test_split calls are forbidden; use split_indices.json.")
                if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_NAMES:
                    errors.append(f"Dynamic execution call is not allowed: {node.func.id}")
                if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    pair = (aliases.get(node.func.value.id, node.func.value.id), node.func.attr)
                    if pair in FORBIDDEN_ATTRIBUTE_CALLS:
                        errors.append(f"System/process execution is not allowed: {pair[0]}.{pair[1]}")
                if isinstance(node.func, ast.Name) and node.func.id == "open":
                    literals = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
                    if "results.json" in literals and any(flag in literals for flag in ("w", "wb", "a", "a+", "w+")):
                        wrote_results = True
                    if "split_indices.json" in literals and not any(flag in literals for flag in ("w", "wb", "a", "a+", "w+")):
                        read_split_indices = True
                if isinstance(node.func, ast.Attribute) and node.func.attr == "dump":
                    literals = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
                    if "model.pkl" in literals:
                        wrote_model = True
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.attr == "iloc":
                    uses_iloc = True
                pair = (aliases.get(node.value.id, node.value.id), node.attr)
                if pair in FORBIDDEN_ATTRIBUTES:
                    errors.append(f"Restricted environment/file access is not allowed: {pair[0]}.{pair[1]}")
            elif isinstance(node, ast.Name) and node.id in {"__builtins__"}:
                errors.append("Direct access to __builtins__ is not allowed.")

        if not wrote_model:
            errors.append("Script must call a model serializer with the literal output path 'model.pkl'.")
        if not wrote_results:
            errors.append("Script must open 'results.json' in a write mode.")
        if not read_split_indices and not split_reader_calls:
            errors.append("Script must read the shared split_indices.json file, directly or through a JSON/file-reading helper.")
        if not uses_iloc:
            errors.append("Script must apply shared row indices with pandas iloc.")
        if not {"model_id", "metrics", "test_index_hash"}.issubset(string_literals):
            errors.append("Script must write model_id, metrics, and test_index_hash to results.json.")
        return CodeValidationReport(not errors, tuple(dict.fromkeys(errors)))

    def validate_or_raise(self, code: str) -> None:
        report = self.validate(code)
        if not report.is_valid:
            raise ValueError("Generated code validation failed: " + "; ".join(report.errors))
