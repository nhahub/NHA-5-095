from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from typing import Iterable

import pandas as pd

from config.settings import DatasetLimitsConfig

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def sanitize_identifier(value: str, label: str = "identifier") -> str:
    """Validate an experiment/run/thread identifier to prevent path traversal."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    cleaned = value.strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise ValueError(f"{label} contains unsafe path characters: {value!r}")
    if not _SAFE_ID_RE.match(cleaned):
        raise ValueError(
            f"{label} must contain only letters, digits, '.', '_', or '-' (got {value!r})."
        )
    return cleaned


def ensure_within_directory(path: Path, root: Path, label: str = "path") -> Path:
    """Resolve `path` and guarantee it resides strictly inside `root`."""
    resolved_root = Path(root).resolve()
    resolved_path = Path(path).resolve()
    if resolved_path != resolved_root and resolved_root not in resolved_path.parents:
        raise ValueError(
            f"{label} escapes allowed directory '{resolved_root}': '{resolved_path}'"
        )
    return resolved_path


@dataclass(frozen=True)
class CsvValidationResult:
    path: Path
    file_size_bytes: int
    row_count: int
    column_count: int
    columns: tuple[str, ...]


def validate_csv_input(
    csv_path: str | Path,
    *,
    limits: DatasetLimitsConfig | None = None,
    allowed_roots: Iterable[Path] | None = None,
) -> CsvValidationResult:
    """Validate existence, extension, size, encoding, structure, and row/column limits of a CSV file."""
    cfg = limits or DatasetLimitsConfig()
    raw_path = Path(csv_path)
    if not str(csv_path).strip():
        raise ValueError("CSV path must not be empty.")

    resolved = raw_path.resolve()
    if allowed_roots is not None:
        roots = [Path(r).resolve() for r in allowed_roots]
        if not any(r == resolved or r in resolved.parents for r in roots):
            raise ValueError(f"CSV path '{resolved}' is outside allowed directories.")

    if not resolved.exists():
        raise FileNotFoundError(f"CSV file not found: {resolved}")
    if not resolved.is_file():
        raise ValueError(f"Dataset path is not a regular file: {resolved}")
    if resolved.suffix.lower() != ".csv":
        raise ValueError(
            f"Unsupported dataset extension '{resolved.suffix or '<none>'}'. Only .csv files are supported."
        )

    size_bytes = resolved.stat().st_size
    if size_bytes == 0:
        raise ValueError(f"CSV file is empty (0 bytes): {resolved}")
    if size_bytes > cfg.max_file_size_bytes:
        size_mb = size_bytes / (1024 * 1024)
        raise ValueError(
            f"CSV file size ({size_mb:.2f} MB) exceeds MAX_DATASET_SIZE_MB={cfg.max_file_size_mb} MB."
        )

    try:
        df = pd.read_csv(resolved, nrows=cfg.max_rows + 1)
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"CSV file '{resolved}' is not valid UTF-8/text: {exc}"
        ) from exc
    except pd.errors.EmptyDataError as exc:
        raise ValueError(f"CSV file '{resolved}' contains no data or headers.") from exc
    except pd.errors.ParserError as exc:
        raise ValueError(f"Malformed CSV file '{resolved}': {exc}") from exc
    except Exception as exc:
        raise ValueError(f"Could not read CSV file '{resolved}': {exc}") from exc

    if len(df.columns) < 2:
        raise ValueError(
            f"CSV dataset must contain at least 2 columns (features + target); found {len(df.columns)}."
        )
    if len(df.columns) > cfg.max_columns:
        raise ValueError(
            f"CSV column count ({len(df.columns)}) exceeds MAX_DATASET_COLUMNS={cfg.max_columns}."
        )
    if len(df) == 0:
        raise ValueError(f"CSV file '{resolved}' has headers but 0 data rows.")
    if len(df) > cfg.max_rows:
        raise ValueError(
            f"CSV row count exceeds MAX_DATASET_ROWS={cfg.max_rows}."
        )

    return CsvValidationResult(
        path=resolved,
        file_size_bytes=size_bytes,
        row_count=len(df),
        column_count=len(df.columns),
        columns=tuple(str(c) for c in df.columns),
    )


def stage_uploaded_csv(
    source_path: str | Path,
    *,
    uploads_dir: Path,
    experiment_id: str,
    limits: DatasetLimitsConfig | None = None,
) -> Path:
    """Validate a CSV file and copy it safely into `uploads_dir/<experiment_id>_<filename>`."""
    validation = validate_csv_input(source_path, limits=limits)
    safe_exp = sanitize_identifier(experiment_id, "experiment_id")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", validation.path.name)
    if not safe_name.lower().endswith(".csv"):
        safe_name += ".csv"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    dest = ensure_within_directory(uploads_dir / f"{safe_exp}_{safe_name}", uploads_dir, "staged CSV")
    shutil.copy2(validation.path, dest)
    return dest
