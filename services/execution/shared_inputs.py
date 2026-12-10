from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from core.contracts.schemas import ExecutionPlan

CLEANED_CSV = "cleaned_dataset.csv"
SPLIT_FILE = "split_indices.json"
MANIFEST = "data_manifest.json"
VALIDATION_FRACTION = 0.20   # of the FULL dataset, reserved for model selection
MIN_TRAIN_FRACTION = 0.20    # of the FULL dataset, what must remain for training


def validation_fraction_of_train_val(test_size: float) -> float:
    """Validation share of the train+validation pool, rejecting splits that leave too little to train on."""
    if test_size is None or not 0 < test_size < 1:
        raise ValueError(f"test_size must be strictly between 0 and 1; received {test_size!r}.")
    train_share = 1.0 - test_size - VALIDATION_FRACTION
    if train_share < MIN_TRAIN_FRACTION - 1e-9:
        max_test = 1.0 - VALIDATION_FRACTION - MIN_TRAIN_FRACTION
        raise ValueError(
            f"test_size={test_size} leaves only {max(train_share, 0):.0%} of the data for training "
            f"({VALIDATION_FRACTION:.0%} is reserved for validation). Use test_size <= {max_test:.2f}.")
    return VALIDATION_FRACTION / (1.0 - test_size)


@dataclass(frozen=True)
class SharedInputs:
    dataset_csv: bytes
    split_payload: dict
    test_index_hash: str
    validation_index_hash: str
    execution_config: dict
    cleaned_sha256: str
    n_rows: int


def build_development_payload(shared: SharedInputs) -> tuple[bytes, dict]:
    """Return a dataset/split containing train + validation rows only.

    Rows are ordered by their original cleaned-dataset index and split indices
    are remapped to that development-only frame. Test labels are not present in
    the sandbox dataset, so the test partition cannot be reconstructed by taking
    the complement of the visible indices.
    """
    frame = pd.read_csv(io.BytesIO(shared.dataset_csv))
    train = list(map(int, shared.split_payload["train_indices"]))
    validation = list(map(int, shared.split_payload["validation_indices"]))
    if set(train) & set(validation):
        raise ValueError("Train and validation indices overlap.")
    test = list(map(int, shared.split_payload["test_indices"]))
    if set(test) & (set(train) | set(validation)):
        raise ValueError("Held-out test indices overlap the development split.")
    if set([*train, *validation, *test]) != set(range(len(frame))):
        raise ValueError("Train, validation and test indices do not partition the cleaned dataset.")
    dev_original = sorted([*train, *validation])
    remap = {old: new for new, old in enumerate(dev_original)}
    dev_frame = frame.iloc[dev_original].reset_index(drop=True)
    payload = {
        "train_indices": [remap[i] for i in train],
        "validation_indices": [remap[i] for i in validation],
        "test_index_hash": shared.test_index_hash,
        "validation_index_hash": shared.validation_index_hash,
    }
    if len(dev_frame) != len(payload["train_indices"]) + len(payload["validation_indices"]):
        raise ValueError("Development-only dataset row count does not match its split indices.")
    return dev_frame.to_csv(index=False).encode("utf-8"), payload


def _target_complete(plan: ExecutionPlan, dataframe: pd.DataFrame) -> pd.DataFrame:
    target = plan.task_context.target_column
    if not target or target not in dataframe.columns:
        raise ValueError(f"Target column '{target}' is missing from the dataset.")
    clean_df = dataframe.dropna(subset=[target]).reset_index(drop=True)
    if clean_df.duplicated().any():
        raise ValueError("Execution input contains duplicate rows after initial dataset cleaning.")
    return clean_df


def build_shared_inputs(plan: ExecutionPlan, dataframe: pd.DataFrame) -> SharedInputs:
    """Create the one-and-only split (same rules as AgenticExecutionRunner)."""
    clean_df = _target_complete(plan, dataframe)
    split = plan.shared_configuration.data_split
    if split.strategy not in {"stratified", "random"}:
        raise ValueError(f"Execution currently supports stratified/random splits only; received '{split.strategy}'.")
    task_type = getattr(plan.task_context.task_type, "value", plan.task_context.task_type)
    target = plan.task_context.target_column
    stratify = clean_df[target] if split.strategy == "stratified" and task_type == "classification" else None
    validation_fraction = validation_fraction_of_train_val(split.test_size)
    try:
        train_val_idx, test_idx = train_test_split(np.arange(len(clean_df)), test_size=split.test_size,
                                                    random_state=split.random_state, stratify=stratify)
        stratify_train_val = clean_df.iloc[train_val_idx][target] if stratify is not None else None
        # Reserve 20% of the full dataset for validation; the test set remains untouched
        # until the final, one-time evaluation of the selected model.
        train_idx, validation_idx = train_test_split(
            train_val_idx, test_size=validation_fraction,
            random_state=split.random_state, stratify=stratify_train_val)
    except ValueError as exc:
        detail = ""
        if stratify is not None:
            counts = clean_df[target].value_counts().to_dict()
            detail = f" Class counts: {counts}. Every class needs enough rows to appear in train, validation and test."
        raise ValueError(f"Could not create the shared train/validation/test split: {exc}{detail}") from exc
    test_hash = hashlib.sha256(json.dumps(sorted(map(int, test_idx))).encode("utf-8")).hexdigest()
    validation_hash = hashlib.sha256(json.dumps(sorted(map(int, validation_idx))).encode("utf-8")).hexdigest()
    payload = {"train_indices": list(map(int, train_idx)), "validation_indices": list(map(int, validation_idx)),
               "test_indices": list(map(int, test_idx)), "test_index_hash": test_hash,
               "validation_index_hash": validation_hash}
    csv_bytes = clean_df.to_csv(index=False).encode("utf-8")
    return SharedInputs(
        dataset_csv=csv_bytes, split_payload=payload, test_index_hash=test_hash, validation_index_hash=validation_hash,
        execution_config={"data_split": split.model_dump(mode="json"),
                          "evaluation": plan.shared_configuration.evaluation.model_dump(mode="json"),
                          "test_index_hash": test_hash, "validation_index_hash": validation_hash},
        cleaned_sha256=hashlib.sha256(csv_bytes).hexdigest(), n_rows=len(clean_df))


def persist_shared_inputs(shared: SharedInputs, experiment_dir: Path) -> None:
    experiment_dir.mkdir(parents=True, exist_ok=True)
    (experiment_dir / CLEANED_CSV).write_bytes(shared.dataset_csv)
    (experiment_dir / SPLIT_FILE).write_text(json.dumps(shared.split_payload, indent=2), encoding="utf-8")
    (experiment_dir / MANIFEST).write_text(json.dumps({
        "cleaned_dataset_sha256": shared.cleaned_sha256, "rows": shared.n_rows,
        "test_index_hash": shared.test_index_hash, "validation_index_hash": shared.validation_index_hash, "execution_config": shared.execution_config,
    }, indent=2), encoding="utf-8")


def load_shared_inputs(plan: ExecutionPlan, experiment_dir: Path, dataframe: pd.DataFrame | None = None) -> SharedInputs:
    """Re-load the baseline's split (never recompute) and prove it still matches the data."""
    manifest = json.loads((experiment_dir / MANIFEST).read_text(encoding="utf-8"))
    csv_bytes = (experiment_dir / CLEANED_CSV).read_bytes()
    payload = json.loads((experiment_dir / SPLIT_FILE).read_text(encoding="utf-8"))
    sha = hashlib.sha256(csv_bytes).hexdigest()
    if sha != manifest["cleaned_dataset_sha256"]:
        raise ValueError("Cleaned dataset file changed since the baseline run.")
    if "validation_index_hash" not in payload or "validation_index_hash" not in manifest:
        raise ValueError("This baseline predates the train/validation/test split contract; rerun baseline execution before optimization.")
    if payload["test_index_hash"] != manifest["test_index_hash"] or payload.get("validation_index_hash") != manifest.get("validation_index_hash"):
        raise ValueError("Split indices changed since the baseline run.")
    baseline_config = manifest["execution_config"]
    requested_split = plan.shared_configuration.data_split.model_dump(mode="json")
    if baseline_config.get("data_split") != requested_split:
        raise ValueError("Data split configuration cannot change after baseline creation; all plan versions must reuse the experiment's shared split.")
    if dataframe is not None:
        fresh = _target_complete(plan, dataframe).to_csv(index=False).encode("utf-8")
        if hashlib.sha256(fresh).hexdigest() != sha:
            raise ValueError("Provided dataframe differs from the cleaned dataset used by the baseline.")
    execution_config = {**baseline_config,
                        "evaluation": plan.shared_configuration.evaluation.model_dump(mode="json")}
    return SharedInputs(csv_bytes, payload, payload["test_index_hash"], payload["validation_index_hash"], execution_config, sha, manifest["rows"])
