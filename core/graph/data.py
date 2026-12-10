from __future__ import annotations

from pathlib import Path

import pandas as pd

from core.contracts.schemas import DatasetProfile


def load_cleaned_dataframe(path: str | Path) -> pd.DataFrame:
    """The ONLY way later stages obtain data: the cleaned CSV written by the cleaning node."""
    return pd.read_csv(path)


def load_profile(state_dataset: dict) -> DatasetProfile:
    return DatasetProfile.model_validate(state_dataset["profile"])
