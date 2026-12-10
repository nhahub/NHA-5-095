
import hashlib
from pathlib import Path

import pandas as pd

from core.contracts.schemas import (
    CategoricalSummary,
    ColumnProfile,
    DatasetProfile,
    NumericalSummary,
    TargetProfile,
    TaskType,
)


def compute_dataset_hash(path: str | Path) -> str:
    """Calculate SHA-256 hash of the dataset file."""
    path = Path(path)

    if not path.is_file():
        raise FileNotFoundError(path)

    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _semantic_type(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "boolean"

    if pd.api.types.is_numeric_dtype(series):
        unique_values = set(series.dropna().unique())

        if unique_values.issubset({0, 1}) and len(unique_values) <= 2:
            return "boolean"

        return "numerical"

    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"

    if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
        unique_ratio = (
            series.nunique(dropna=True) / max(len(series), 1)
        )

        return "text" if unique_ratio > 0.8 else "categorical"

    return "other"

def _build_numerical_summary(series: pd.Series) -> NumericalSummary:
    values = pd.to_numeric(series, errors="coerce")
    values = values.dropna()

    if values.empty:
        return NumericalSummary()

    return NumericalSummary(
        mean=float(values.mean()),
        median=float(values.median()),
        std=None if pd.isna(values.std()) else float(values.std()),
        min=float(values.min()),
        max=float(values.max()),
        q25=float(values.quantile(0.25)),
        q50=float(values.quantile(0.50)),
        q75=float(values.quantile(0.75)),
    )


def _build_categorical_summary(series: pd.Series) -> CategoricalSummary:
    counts = series.value_counts(dropna=True).head(10)

    if counts.empty:
        return CategoricalSummary()

    return CategoricalSummary(
        most_frequent=str(counts.index[0]),
        frequency=int(counts.iloc[0]),
        top_values={
            str(value): int(count)
            for value, count in counts.items()
        },
    )


def profile_dataset(
    path: str | Path,
) -> tuple[pd.DataFrame, DatasetProfile]:
    path = Path(path)

    if not path.is_file():
        raise FileNotFoundError(path)

    raw_df = pd.read_csv(path)
    # Clean deterministic row-level noise before any profiling or planning.
    # Keep the first copy to preserve source ordering and stable row identity.
    all_null_rows_removed = int(raw_df.isna().all(axis=1).sum())
    df = raw_df.dropna(how="all").copy()
    duplicate_rows_removed = int(df.duplicated().sum())
    df = df.drop_duplicates(keep="first").reset_index(drop=True)

    columns = []

    for name in df.columns:
        series = df[name]

        semantic_type = _semantic_type(series)

        missing_count = int(series.isna().sum())
        unique_count = int(series.nunique(dropna=True))

        row_count = len(df)

        column_profile = ColumnProfile(
            name=str(name),
            dtype=str(series.dtype),
            semantic_type=semantic_type,
            missing_count=missing_count,
            missing_percentage=(
                missing_count / row_count * 100
                if row_count > 0 else 0.0
            ),
            unique_count=unique_count,
            unique_percentage=(
                unique_count / row_count * 100
                if row_count > 0 else 0.0
            ),
            numerical_summary=(
                _build_numerical_summary(series)
                if semantic_type == "numerical"
                else None
            ),
            categorical_summary=(
                _build_categorical_summary(series)
                if semantic_type == "categorical"
                else None
            ),
        )

        columns.append(column_profile)

    profile = DatasetProfile(
        row_count=len(df),
        column_count=len(df.columns),
        memory_usage=int(df.memory_usage(deep=True).sum()),
        file_format=path.suffix.lstrip(".").lower() or "csv",
        duplicate_rows_count=duplicate_rows_removed,
        duplicate_rows_removed_count=duplicate_rows_removed,
        remaining_duplicate_rows_count=int(df.duplicated().sum()),
        all_null_rows_count=all_null_rows_removed,
        columns=columns,
    )

    return df, profile


def profile_target(
    df: pd.DataFrame,
    target: str,
    task_type: TaskType,
) -> TargetProfile:
    if target not in df.columns:
        raise ValueError(f"Target column not found: {target}")

    if task_type == TaskType.CLUSTERING:
        raise ValueError(
            "Clustering does not require a target profile."
        )

    series = df[target]
    missing_count = int(series.isna().sum())

    if task_type == TaskType.CLASSIFICATION:
        counts = series.value_counts(dropna=True)

        values = counts.tolist()

        imbalance_ratio = (
            max(values) / min(values)
            if values else None
        )

        return TargetProfile(
            target_column=target,
            task_type=task_type,
            missing_count=missing_count,
            class_distribution={
                str(value): int(count)
                for value, count in counts.items()
            },
            class_imbalance_ratio=imbalance_ratio,
        )

    if task_type == TaskType.REGRESSION:
        if not pd.api.types.is_numeric_dtype(series):
            raise ValueError(
                f"Regression target '{target}' must be numeric."
            )

        skewness = series.skew()

        return TargetProfile(
            target_column=target,
            task_type=task_type,
            missing_count=missing_count,
            skewness=(
                None if pd.isna(skewness)
                else float(skewness)
            ),
        )

    raise ValueError(f"Unsupported task type: {task_type}")
