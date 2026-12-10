"""Security and input validation tests: CSV checks, path containment, AST policy."""
from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import DatasetLimitsConfig
from core.contracts.execution_request import ExecutionRequest
from core.contracts.schemas import ModelPlan, ModelPlanningRationale
from core.graph.deps import GraphDeps
from services.execution.code_policy import ModelCodeValidator
from services.execution.code_validator import PythonCodeValidator
from services.execution.sandbox_session import safe_relative_path
from services.validation.input_validator import (
    ensure_within_directory,
    sanitize_identifier,
    validate_csv_input,
)


def test_sanitize_identifier_blocks_traversal():
    assert sanitize_identifier("exp-abc_123.v1") == "exp-abc_123.v1"
    for bad in ("", "../etc", "a/b", "a\\b", "exp..1", ".hidden", "bad\x00id"):
        with pytest.raises(ValueError):
            sanitize_identifier(bad, "experiment_id")


def test_ensure_within_directory_blocks_escape(tmp_path):
    root = tmp_path / "outputs"
    root.mkdir()
    inside = ensure_within_directory(root / "exp-1" / "model.pkl", root)
    assert root.resolve() in inside.parents
    with pytest.raises(ValueError):
        ensure_within_directory(tmp_path / "secret.txt", root)


def test_graph_deps_experiment_dir_rejects_traversal(tmp_path):
    deps = GraphDeps(
        assessment=None,
        planning=None,
        execution=None,
        critic=None,
        optimization_planner=None,
        catalogs={},
        output_dir=tmp_path,
    )
    with pytest.raises(ValueError):
        deps.experiment_dir("../outside")


def test_validate_csv_input_handles_good_and_bad_files(tmp_path):
    limits = DatasetLimitsConfig(max_file_size_mb=1, max_rows=50, max_columns=10)

    # Good sample dataset
    iris = Path("examples/Iris.csv")
    if iris.is_file():
        res = validate_csv_input(iris, limits=DatasetLimitsConfig())
        assert res.row_count == 150
        assert res.column_count == 6

    # Non-CSV extension
    txt = tmp_path / "data.txt"
    txt.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="extension"):
        validate_csv_input(txt, limits=limits)

    # Empty 0-byte CSV
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        validate_csv_input(empty, limits=limits)

    # Header-only CSV
    header_only = tmp_path / "headers.csv"
    header_only.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="0 data rows"):
        validate_csv_input(header_only, limits=limits)

    # Too many rows
    many_rows = tmp_path / "many.csv"
    many_rows.write_text("a,b\n" + "\n".join(f"{i},{i}" for i in range(60)), encoding="utf-8")
    with pytest.raises(ValueError, match="MAX_DATASET_ROWS"):
        validate_csv_input(many_rows, limits=limits)

    # Single column
    one_col = tmp_path / "onecol.csv"
    one_col.write_text("a\n1\n2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="at least 2 columns"):
        validate_csv_input(one_col, limits=limits)


def test_sandbox_safe_relative_path():
    assert safe_relative_path("train.py") == "train.py"
    for bad in ("/etc/passwd", "../secret.py", ".env", "sub/.hidden"):
        with pytest.raises(ValueError):
            safe_relative_path(bad)


def test_code_validators_block_unsafe_and_leaky_scripts():
    base = PythonCodeValidator()
    bad_script = """
import subprocess
import json
with open("split_indices.json") as f:
    s = json.load(f)
subprocess.run(["whoami"])
"""
    report = base.validate(bad_script)
    assert not report.is_valid
    assert any("subprocess" in e for e in report.errors)

    req = ExecutionRequest(
        mode="baseline",
        experiment_id="exp-1",
        plan_version=1,
        model=ModelPlan(
            model_id="model_001",
            algorithm="LogisticRegression",
            model_name="logistic_regression",
            selected_features=["x1"],
            hyperparameters={"C": 1.0},
            preprocessing={},
            planning_rationale=ModelPlanningRationale(
                model_selection="baseline",
                feature_selection="all",
                preprocessing="none",
            ),
        ),
        task_type="classification",
        target_column="y",
        test_index_hash="t_hash",
        validation_index_hash="v_hash",
        primary_metric="f1",
        secondary_metrics=[],
        relative_model_dir="models/model_001",
    )
    leaky = """
import json
import joblib
import pandas as pd
from sklearn.linear_model import LogisticRegression
df = pd.read_csv("dataset.csv")
with open("split_indices.json") as f:
    split = json.load(f)
with open("model_config.json") as f:
    cfg = json.load(f)
hp = cfg["hyperparameters"]
_ = split["test_indices"]
X = df.iloc[split["train_indices"]][["x1"]]
clf = LogisticRegression(C=2.0)
clf.fit(X, df.iloc[split["train_indices"]]["y"])
joblib.dump(clf, "model.pkl")
with open("results.json", "w") as f:
    json.dump({"model_id": "model_001", "metrics": {}, "test_index_hash": "t_hash", "f1": 1.0}, f)
"""
    policy_report = ModelCodeValidator().validate(leaky, req)
    assert not policy_report.is_valid
    assert any("test indices" in e.lower() for e in policy_report.errors)
    assert any("Hyperparameter 'C'" in e for e in policy_report.errors)
