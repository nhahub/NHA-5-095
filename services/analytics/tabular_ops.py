"""Deterministic tabular analytics operations aligned with TheAnalyst.API and ZAnalyst contracts."""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from config.settings import settings


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(f) or math.isinf(f)) else f


def load_tabular_bytes(content: bytes, filename: str, *, max_bytes: int | None = None) -> pd.DataFrame:
    """Parse CSV or Excel bytes into a DataFrame while enforcing size and structure checks."""
    limit = max_bytes or settings.dataset_limits.max_file_size_bytes
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > limit:
        raise ValueError(f"Uploaded file exceeds maximum allowed size ({limit // (1024 * 1024)} MB).")

    ext = Path(filename or "dataset.csv").suffix.lower()
    buf = io.BytesIO(content)
    if ext in {".xlsx", ".xls"}:
        df = pd.read_excel(buf)
    elif ext in {".csv", ""}:
        try:
            df = pd.read_csv(buf)
        except UnicodeDecodeError:
            buf.seek(0)
            df = pd.read_csv(buf, encoding="latin-1")
    else:
        raise ValueError(f"Unsupported file format '{ext}'. Supported: .csv, .xlsx, .xls.")

    if df.empty or len(df.columns) == 0:
        raise ValueError("Dataset contains no usable columns or rows.")
    if len(df) > settings.dataset_limits.max_rows:
        raise ValueError(f"Dataset row count ({len(df)}) exceeds limit ({settings.dataset_limits.max_rows}).")
    if len(df.columns) > settings.dataset_limits.max_columns:
        raise ValueError(f"Dataset column count ({len(df.columns)}) exceeds limit ({settings.dataset_limits.max_columns}).")

    df.columns = [str(c) for c in df.columns]
    return df


def _infer_col_type(series: pd.Series, col_name: str) -> tuple[str, str | None]:
    if pd.api.types.is_bool_dtype(series):
        return "boolean", "flag"
    if pd.api.types.is_numeric_dtype(series):
        lower = col_name.lower()
        role = None
        if any(tok in lower for tok in ("id", "_no", "number")) and series.nunique(dropna=True) > len(series) * 0.7:
            role = "identifier"
        elif any(tok in lower for tok in ("price", "amount", "revenue", "cost", "spend", "salary")):
            role = "currency"
        return "numeric", role
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime", "datetime"

    non_null = series.dropna()
    if not non_null.empty and len(non_null) <= 5000:
        sample = non_null.astype(str).head(50)
        parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.8:
            return "categorical", "datetime"

    lower = col_name.lower()
    unique_ratio = series.nunique(dropna=True) / max(len(series), 1)
    if any(tok in lower for tok in ("date", "time", "created", "updated")):
        return "categorical", "datetime"
    if any(tok in lower for tok in ("id", "_no", "code")) and unique_ratio > 0.5:
        return "categorical", "identifier"
    return "categorical", None


def profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    """Build exact DatasetProfile JSON consumed by TheAnalyst.API and Flutter."""
    row_count = int(len(df))
    col_count = int(len(df.columns))
    dup_rows = int(df.duplicated().sum())
    columns: dict[str, Any] = {}

    for col in df.columns:
        s = df[col]
        col_type, semantic_role = _infer_col_type(s, col)
        missing_count = int(s.isna().sum())
        missing_pct = round((missing_count / row_count) * 100.0, 2) if row_count else 0.0
        unique_count = int(s.nunique(dropna=True))

        entry: dict[str, Any] = {
            "name": col,
            "type": col_type,
            "semantic_role": semantic_role,
            "missing_count": missing_count,
            "missing_percentage": missing_pct,
            "unique_count": unique_count,
            "min": None,
            "max": None,
            "mean": None,
            "median": None,
            "std": None,
            "top_categories": {},
            "is_constant": unique_count <= 1,
            "is_high_cardinality": col_type == "categorical" and row_count > 20 and unique_count / max(row_count, 1) > 0.8,
        }

        if col_type == "numeric":
            num = pd.to_numeric(s, errors="coerce").dropna()
            if not num.empty:
                entry["min"] = _clean_float(num.min())
                entry["max"] = _clean_float(num.max())
                entry["mean"] = _clean_float(num.mean())
                entry["median"] = _clean_float(num.median())
                entry["std"] = _clean_float(num.std())
        else:
            vc = s.dropna().astype(str).value_counts().head(10)
            entry["top_categories"] = {str(k): int(v) for k, v in vc.items()}

        columns[col] = entry

    return {
        "row_count": row_count,
        "column_count": col_count,
        "duplicate_rows": dup_rows,
        "columns": columns,
    }


def assess_quality(df: pd.DataFrame) -> dict[str, Any]:
    """Compute a deterministic data-quality score (0-100) and actionable issues."""
    issues: list[dict[str, Any]] = []
    penalty = 0.0
    rows = max(len(df), 1)

    dup_count = int(df.duplicated().sum())
    if dup_count > 0:
        dup_pct = round(dup_count / rows * 100.0, 1)
        severity = "warning" if dup_pct >= 1.0 else "info"
        penalty += min(15.0, dup_pct * 1.5 + 2.0)
        issues.append({
            "severity": severity,
            "column": None,
            "issue": f"Dataset has {dup_count} duplicate rows ({dup_pct}%).",
            "recommendation": "Remove exact duplicate rows before training or reporting.",
        })

    for col in df.columns:
        s = df[col]
        miss = int(s.isna().sum())
        if miss > 0:
            miss_pct = round(miss / rows * 100.0, 1)
            severity = "error" if miss_pct >= 25.0 else ("warning" if miss_pct >= 5.0 else "info")
            penalty += min(12.0, miss_pct * 0.4)
            issues.append({
                "severity": severity,
                "column": col,
                "issue": f"Column has {miss} missing values ({miss_pct}%).",
                "recommendation": "Impute missing values (mean/median/mode) or drop rows.",
            })

        if s.nunique(dropna=True) <= 1:
            penalty += 5.0
            issues.append({
                "severity": "warning",
                "column": col,
                "issue": "Column has a constant value (zero variance).",
                "recommendation": "Exclude constant columns from ML features.",
            })

        if pd.api.types.is_object_dtype(s):
            non_null = s.dropna()
            if not non_null.empty:
                as_num = pd.to_numeric(non_null, errors="coerce")
                num_ratio = float(as_num.notna().mean())
                if 0.15 < num_ratio < 0.95:
                    penalty += 4.0
                    issues.append({
                        "severity": "warning",
                        "column": col,
                        "issue": f"Column contains mixed numeric/text values ({round(num_ratio * 100)}% numeric).",
                        "recommendation": "Standardize types or clean non-numeric tokens.",
                    })

    score = max(0, min(100, int(round(100.0 - penalty))))
    return {"score": score, "issues": issues}


def compute_metrics(df: pd.DataFrame, req: dict[str, Any]) -> dict[str, Any]:
    """Compute numeric_summary, group_aggregation, group_counts, and correlation."""
    metric_types = req.get("metric_types") or req.get("metricTypes") or []
    group_by = req.get("group_by") or req.get("groupBy")
    value_cols = req.get("value_columns") or req.get("valueColumns") or []
    top_n = int(req.get("top_n") or req.get("topN") or 10)

    out: dict[str, Any] = {}
    if not value_cols:
        value_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]

    if "numeric_summary" in metric_types:
        summary: dict[str, Any] = {}
        for col in value_cols:
            if col not in df.columns:
                continue
            num = pd.to_numeric(df[col], errors="coerce").dropna()
            if num.empty:
                continue
            summary[col] = {
                "count": int(len(num)),
                "sum": _clean_float(num.sum()),
                "mean": _clean_float(num.mean()),
                "median": _clean_float(num.median()),
                "std": _clean_float(num.std()),
                "min": _clean_float(num.min()),
                "max": _clean_float(num.max()),
            }
        out["numeric_summary"] = summary

    if "group_aggregation" in metric_types and group_by and group_by in df.columns:
        grouped_out: dict[str, Any] = {}
        work = df.copy()
        work[group_by] = work[group_by].fillna("(Missing)").astype(str)
        for col in value_cols:
            if col not in work.columns or col == group_by:
                continue
            work[col] = pd.to_numeric(work[col], errors="coerce")
            agg = (
                work.groupby(group_by, dropna=False)[col]
                .agg(["sum", "mean", "count"])
                .dropna(subset=["sum"])
                .sort_values("sum", ascending=False)
                .head(top_n)
            )
            grouped_out[col] = {
                "labels": [str(idx) for idx in agg.index],
                "sum": [_clean_float(v) for v in agg["sum"].tolist()],
                "mean": [_clean_float(v) for v in agg["mean"].tolist()],
                "count": [int(v) for v in agg["count"].tolist()],
            }
        out["group_aggregation"] = grouped_out

    if "group_counts" in metric_types and group_by and group_by in df.columns:
        counts = df[group_by].fillna("(Missing)").astype(str).value_counts().head(top_n)
        out["group_counts"] = {
            "labels": [str(k) for k in counts.index],
            "counts": [int(v) for v in counts.values],
        }

    if "correlation" in metric_types:
        numeric_cols = [c for c in value_cols if c in df.columns]
        if len(numeric_cols) >= 2:
            corr = df[numeric_cols].apply(pd.to_numeric, errors="coerce").corr()
            out["correlation"] = {
                str(r): {str(c): _clean_float(corr.loc[r, c]) for c in corr.columns}
                for r in corr.index
            }
        else:
            out["correlation"] = {}

    return out


def detect_anomalies(df: pd.DataFrame, req: dict[str, Any]) -> dict[str, Any]:
    """Detect outliers via IQR or z-score."""
    method = str(req.get("method") or "iqr").lower()
    threshold = float(req.get("threshold") or (1.5 if method == "iqr" else 3.0))
    req_cols = req.get("columns")
    target_cols = (
        [c for c in req_cols if c in df.columns]
        if isinstance(req_cols, list) and req_cols
        else [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    )

    items: list[dict[str, Any]] = []
    total = 0
    for col in target_cols:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(s) < 4:
            continue
        if method == "zscore":
            mean = float(s.mean())
            std = float(s.std())
            if std == 0 or math.isnan(std):
                continue
            lower = mean - threshold * std
            upper = mean + threshold * std
            count = int(((s < lower) | (s > upper)).sum())
            atype = "zscore_outlier"
        else:
            q1 = float(s.quantile(0.25))
            q3 = float(s.quantile(0.75))
            iqr = q3 - q1
            if iqr == 0:
                continue
            lower = q1 - threshold * iqr
            upper = q3 + threshold * iqr
            count = int(((s < lower) | (s > upper)).sum())
            atype = "iqr_outlier"

        if count > 0:
            total += count
            items.append({
                "column": col,
                "anomaly_type": atype,
                "count": count,
                "details": {
                    "method": method,
                    "threshold": threshold,
                    "lower_bound": round(lower, 4),
                    "upper_bound": round(upper, 4),
                },
            })

    return {"total_anomalies": total, "anomalies": items}


def _apply_cleaning_ops(df: pd.DataFrame, operations: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, Any]]:
    work = df.copy()
    applied: list[str] = []
    for item in operations:
        op = str(item.get("operation") or item.get("type") or "").strip().lower()
        params = item.get("params") or item

        if op == "remove_duplicates":
            subset = params.get("subset_columns") or params.get("subsetColumns")
            valid_sub = [c for c in subset if c in work.columns] if isinstance(subset, list) and subset else None
            before = len(work)
            work = work.drop_duplicates(subset=valid_sub)
            applied.append(f"Removed {before - len(work)} duplicate row(s)")

        elif op in {"handle_missing_values", "fill_missing", "drop_missing"}:
            strategy = str(params.get("strategy") or ("drop" if op == "drop_missing" else "drop")).lower()
            cols = params.get("columns") or ([params["column"]] if params.get("column") else list(work.columns))
            cols = [c for c in cols if c in work.columns]
            if not cols:
                continue
            if strategy == "drop":
                before = len(work)
                work = work.dropna(subset=cols)
                applied.append(f"Dropped {before - len(work)} row(s) with missing values")
            elif strategy in {"mean", "fill_mean"}:
                for c in cols:
                    num = pd.to_numeric(work[c], errors="coerce")
                    if num.notna().any():
                        work[c] = num.fillna(num.mean())
                applied.append(f"Filled missing values with column mean in {', '.join(cols)}")
            elif strategy in {"median", "fill_median"}:
                for c in cols:
                    num = pd.to_numeric(work[c], errors="coerce")
                    if num.notna().any():
                        work[c] = num.fillna(num.median())
                applied.append(f"Filled missing values with column median in {', '.join(cols)}")
            elif strategy in {"mode", "fill_mode"}:
                for c in cols:
                    mode_vals = work[c].dropna().mode()
                    if not mode_vals.empty:
                        work[c] = work[c].fillna(mode_vals.iloc[0])
                applied.append(f"Filled missing values with mode in {', '.join(cols)}")
            elif strategy in {"fill_value", "value"}:
                fill_val = params.get("value", "")
                for c in cols:
                    work[c] = work[c].fillna(fill_val)
                applied.append(f"Filled missing values with constant in {', '.join(cols)}")

        elif op == "normalize_whitespace":
            cols = params.get("columns") or ([params["column"]] if params.get("column") else [])
            target = [c for c in (cols or work.select_dtypes(include="object").columns) if c in work.columns]
            for c in target:
                work[c] = work[c].astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
            applied.append("Normalized whitespace")

        elif op == "convert_types":
            col = params.get("column")
            target_type = str(params.get("target_type") or params.get("targetType") or "").lower()
            if col in work.columns and target_type:
                if target_type in {"numeric", "float"}:
                    work[col] = pd.to_numeric(work[col], errors="coerce")
                elif target_type in {"int", "integer"}:
                    work[col] = pd.to_numeric(work[col], errors="coerce").round().astype("Int64")
                elif target_type == "datetime":
                    work[col] = pd.to_datetime(work[col], errors="coerce")
                elif target_type in {"string", "str", "text"}:
                    work[col] = work[col].astype(str)
                applied.append(f"Converted {col} to {target_type}")

    meta = {
        "rows_before": int(len(df)),
        "rows_after": int(len(work)),
        "rows_removed": int(max(0, len(df) - len(work))),
        "affected_rows": int(max(0, len(df) - len(work))),
        "final_rows": int(len(work)),
        "operations_applied": applied,
    }
    return work, meta


def preview_cleaning(df: pd.DataFrame, req: dict[str, Any]) -> dict[str, Any]:
    operations = req.get("operations") if isinstance(req, dict) else req
    if not isinstance(operations, list):
        raise ValueError("Cleaning operations must be a JSON array.")
    _, meta = _apply_cleaning_ops(df, operations)
    return meta


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_formula_injection(df: pd.DataFrame) -> pd.DataFrame:
    """Prefix leading spreadsheet-formula characters in string cells before CSV export."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_object_dtype(out[col]) or pd.api.types.is_string_dtype(out[col]):
            out[col] = out[col].map(
                lambda v: (
                    f"'{v}"
                    if isinstance(v, str) and v.startswith(_FORMULA_PREFIXES)
                    else v
                )
            )
    return out


def execute_cleaning(df: pd.DataFrame, req: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    operations = req.get("operations") if isinstance(req, dict) else req
    if not isinstance(operations, list):
        raise ValueError("Cleaning operations must be a JSON array.")
    cleaned, meta = _apply_cleaning_ops(df, operations)
    safe_export = _neutralize_formula_injection(cleaned)
    return safe_export.to_csv(index=False).encode("utf-8"), meta


def forecast_monthly(df: pd.DataFrame, req: dict[str, Any]) -> dict[str, Any]:
    """Monthly time-series aggregation, rolling-origin backtest, and 90% nominal intervals."""
    date_col = req.get("date_column") or req.get("dateColumn")
    target_col = req.get("target_column") or req.get("targetColumn")
    horizon = max(1, min(24, int(req.get("horizon_months") or req.get("horizonMonths") or 6)))
    agg_fn = str(req.get("aggregation") or "sum").lower()
    if date_col not in df.columns or target_col not in df.columns:
        raise ValueError("Selected date or target column was not found in dataset.")
    if agg_fn not in {"sum", "mean"}:
        agg_fn = "sum"

    work = df[[date_col, target_col]].copy()
    work["_dt"] = pd.to_datetime(work[date_col], errors="coerce")
    work["_y"] = pd.to_numeric(work[target_col], errors="coerce")
    work = work.dropna(subset=["_dt", "_y"])
    if work.empty:
        raise ValueError("No valid date/numeric rows found for forecasting.")

    work["_month"] = work["_dt"].dt.to_period("M").dt.to_timestamp()
    monthly = work.groupby("_month")["_y"].agg(agg_fn).sort_index()
    # Reindex missing intermediate months cleanly to preserve timeline spacing
    full_idx = pd.date_range(monthly.index.min(), monthly.index.max(), freq="MS")
    monthly = monthly.reindex(full_idx).ffill()

    y = monthly.to_numpy(dtype=float)
    n = len(y)
    warnings: list[str] = []
    if n < 4:
        raise ValueError("At least 4 distinct months of history are required for forecasting.")
    if n < 12:
        warnings.append(f"Short history ({n} months); prediction intervals and trend estimates carry higher uncertainty.")

    def _fit_linear(vals: np.ndarray, steps: int) -> np.ndarray:
        x = np.arange(len(vals), dtype=float)
        slope, intercept = np.polyfit(x, vals, 1) if len(vals) >= 2 else (0.0, float(vals[-1]))
        fx = np.arange(len(vals), len(vals) + steps, dtype=float)
        return intercept + slope * fx

    def _fit_naive(vals: np.ndarray, steps: int) -> np.ndarray:
        return np.full(steps, float(vals[-1]), dtype=float)

    def _fit_damped(vals: np.ndarray, steps: int) -> np.ndarray:
        # Exponentially weighted level + 0.5-damped recent slope
        alpha = 0.45
        level = float(vals[0])
        for v in vals[1:]:
            level = alpha * float(v) + (1 - alpha) * level
        slope = float(vals[-1] - vals[-2]) * 0.5 if len(vals) >= 2 else 0.0
        return np.array([level + slope * sum(0.8 ** k for k in range(1, s + 1)) for s in range(1, steps + 1)])

    models = {
        "linear_trend": _fit_linear,
        "naive_last": _fit_naive,
        "damped_trend": _fit_damped,
    }

    backtest: list[dict[str, Any]] = []
    min_train = max(3, n // 2)
    model_errors: dict[str, list[float]] = {m: [] for m in models}
    model_covered: dict[str, list[bool]] = {m: [] for m in models}

    for model_name, fn in models.items():
        if n > min_train:
            for origin in range(min_train, n):
                train = y[:origin]
                test_slice = y[origin : min(n, origin + horizon)]
                preds = fn(train, len(test_slice))
                # Residual std on in-sample 1-step changes as conservative scale
                diffs = np.diff(train)
                sigma = float(np.std(diffs)) if len(diffs) >= 2 else max(float(np.std(train)), 1e-6)
                for h_idx, (actual, pred) in enumerate(zip(test_slice, preds), start=1):
                    err = abs(float(actual - pred))
                    half_width = 1.645 * sigma * math.sqrt(h_idx)
                    model_errors[model_name].append(err)
                    model_covered[model_name].append((pred - half_width) <= actual <= (pred + half_width))

        errs = model_errors[model_name]
        covs = model_covered[model_name]
        backtest.append({
            "model": model_name,
            "lead_months": horizon,
            "mae": round(float(np.mean(errs)), 4) if errs else None,
            "covered": int(sum(1 for c in covs if c)),
            "origins": int(len(covs)),
        })

    valid_scores = [row for row in backtest if row["mae"] is not None]
    selected_model = min(valid_scores, key=lambda r: r["mae"])["model"] if valid_scores else "linear_trend"
    preds = models[selected_model](y, horizon)

    in_sample_diffs = np.diff(y)
    sigma = float(np.std(in_sample_diffs)) if len(in_sample_diffs) >= 2 else max(float(np.std(y)) * 0.25, 1e-6)
    last_month = monthly.index.max()
    forecast_rows: list[dict[str, Any]] = []
    for step in range(1, horizon + 1):
        target_month = (last_month + pd.DateOffset(months=step)).strftime("%Y-%m")
        half = 1.645 * sigma * math.sqrt(step)
        val = float(preds[step - 1])
        forecast_rows.append({
            "month": target_month,
            "value": round(val, 2),
            "lower": round(val - half, 2),
            "upper": round(val + half, 2),
        })

    patterns: list[dict[str, Any]] = []
    if n >= 4:
        slope, _ = np.polyfit(np.arange(n, dtype=float), y, 1)
        if abs(slope) > max(sigma * 0.1, 1e-6):
            patterns.append({"kind": "linear_trend", "effect": round(float(slope), 2)})
        if n >= 6:
            diffs = np.abs(np.diff(y))
            jump_idx = int(np.argmax(diffs))
            if diffs[jump_idx] > 2.0 * max(sigma, 1e-6):
                patterns.append({
                    "kind": "level_shift",
                    "month": monthly.index[jump_idx + 1].strftime("%Y-%m"),
                    "effect": round(float(y[jump_idx + 1] - y[jump_idx]), 2),
                })

    return {
        "selected_model": selected_model,
        "forecast": forecast_rows,
        "backtest": backtest,
        "patterns": patterns,
        "warnings": warnings,
    }


def _clean_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (bool, np.bool_)):
        return bool(val)
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(val, pd.Timestamp):
        return None if pd.isna(val) else val.isoformat()
    if pd.isna(val):
        return None
    return str(val)


def preview_dataframe(df: pd.DataFrame, *, page: int = 1, page_size: int = 25) -> dict[str, Any]:
    """Return paginated, JSON-safe sample rows and dtypes for any tabular dataset."""
    safe_page = max(1, int(page))
    safe_size = max(1, min(100, int(page_size)))
    total_rows = int(len(df))
    start = (safe_page - 1) * safe_size
    end = start + safe_size
    slice_df = df.iloc[start:end]

    cols = [str(c) for c in df.columns]
    dtypes = {str(c): str(df[c].dtype) for c in df.columns}
    rows: list[dict[str, Any]] = []
    for _, row in slice_df.iterrows():
        rows.append({c: _clean_cell(row[c]) for c in cols})

    return {
        "total_rows": total_rows,
        "total_columns": len(cols),
        "page": safe_page,
        "page_size": safe_size,
        "has_next": end < total_rows,
        "column_names": cols,
        "dtypes": dtypes,
        "rows": rows,
    }


def compute_distributions(df: pd.DataFrame, req: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute numeric histograms + quantiles and categorical frequencies for any dataset."""
    req = req or {}
    bins = max(3, min(25, int(req.get("bins") or 10)))
    req_cols = req.get("columns")
    target_cols = (
        [c for c in req_cols if c in df.columns]
        if isinstance(req_cols, list) and req_cols
        else list(df.columns)
    )

    numeric_dists: list[dict[str, Any]] = []
    categorical_dists: list[dict[str, Any]] = []

    for col in target_cols:
        s = df[col]
        col_type, _ = _infer_col_type(s, col)
        if col_type == "numeric" and len(numeric_dists) < 12:
            num = pd.to_numeric(s, errors="coerce").dropna()
            if num.empty:
                continue
            arr = num.to_numpy(dtype=float)
            counts, edges = np.histogram(arr, bins=bins)
            hist_bins = [
                {
                    "start": round(float(edges[i]), 4),
                    "end": round(float(edges[i + 1]), 4),
                    "count": int(counts[i]),
                }
                for i in range(len(counts))
            ]
            numeric_dists.append({
                "column": col,
                "count": int(len(num)),
                "missing_count": int(s.isna().sum()),
                "min": _clean_float(num.min()),
                "q25": _clean_float(num.quantile(0.25)),
                "median": _clean_float(num.median()),
                "q75": _clean_float(num.quantile(0.75)),
                "max": _clean_float(num.max()),
                "mean": _clean_float(num.mean()),
                "std": _clean_float(num.std()),
                "skewness": _clean_float(num.skew()) if len(num) >= 3 else None,
                "bins": hist_bins,
            })
        elif col_type != "numeric" and len(categorical_dists) < 12:
            total = max(len(s), 1)
            vc = s.dropna().astype(str).value_counts().head(12)
            categorical_dists.append({
                "column": col,
                "type": col_type,
                "unique_count": int(s.nunique(dropna=True)),
                "missing_count": int(s.isna().sum()),
                "top_values": [
                    {
                        "label": str(k),
                        "count": int(v),
                        "percentage": round(float(v) / total * 100.0, 2),
                    }
                    for k, v in vc.items()
                ],
            })

    return {
        "numeric": numeric_dists,
        "categorical": categorical_dists,
    }


def analyze_dataset_recommendations(
    df: pd.DataFrame,
    profile: dict[str, Any] | None = None,
    quality: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate domain-independent analytical operation & ML target recommendations from schema."""
    prof = profile or profile_dataframe(df)
    qual = quality or assess_quality(df)
    cols_meta = prof.get("columns") or {}
    row_count = int(prof.get("row_count") or len(df))

    numeric_cols: list[str] = []
    categorical_cols: list[str] = []
    datetime_cols: list[str] = []
    boolean_cols: list[str] = []
    identifier_cols: list[str] = []
    candidate_targets: list[dict[str, Any]] = []

    for cname, cdata in cols_meta.items():
        ctype = str(cdata.get("type") or "unknown")
        role = cdata.get("semantic_role")
        is_const = bool(cdata.get("is_constant"))
        unique_cnt = int(cdata.get("unique_count") or 0)

        if role == "identifier":
            identifier_cols.append(cname)
        elif role == "datetime" or ctype == "datetime":
            datetime_cols.append(cname)
        elif ctype == "boolean":
            boolean_cols.append(cname)
        elif ctype == "numeric":
            numeric_cols.append(cname)
        else:
            categorical_cols.append(cname)

        if is_const or role == "identifier" or role == "datetime" or ctype == "datetime":
            continue
        if ctype == "boolean" or (ctype == "categorical" and 2 <= unique_cnt <= 20):
            candidate_targets.append({
                "column": cname,
                "task_type": "classification",
                "recommended_metric": "roc_auc" if unique_cnt == 2 else "f1_macro",
                "reason": f"{unique_cnt} distinct classes with no identifier role",
            })
        elif ctype == "numeric" and unique_cnt > 10:
            candidate_targets.append({
                "column": cname,
                "task_type": "regression",
                "recommended_metric": "rmse",
                "reason": f"Continuous numeric column ({unique_cnt} unique values)",
            })
        elif ctype == "numeric" and 2 <= unique_cnt <= 10:
            candidate_targets.append({
                "column": cname,
                "task_type": "classification",
                "recommended_metric": "roc_auc" if unique_cnt == 2 else "f1_macro",
                "reason": f"Discrete numeric target with {unique_cnt} classes",
            })

    ops: list[dict[str, Any]] = [
        {
            "capability_id": "profiling_quality",
            "title": "Profile & Data Quality Audit",
            "available": True,
            "reason": f"Quality score {qual.get('score', 'N/A')}/100 with {len(qual.get('issues') or [])} issue(s).",
        },
        {
            "capability_id": "distributions",
            "title": "Distribution Analysis",
            "available": len(numeric_cols) + len(categorical_cols) > 0,
            "reason": f"Analyze histograms and value frequencies across {len(numeric_cols)} numeric and {len(categorical_cols)} categorical columns.",
        },
    ]

    if len(numeric_cols) >= 2:
        ops.append({
            "capability_id": "correlation",
            "title": "Correlation Matrix",
            "available": True,
            "reason": f"{len(numeric_cols)} numeric columns available for pairwise correlation.",
        })
    if numeric_cols:
        ops.append({
            "capability_id": "anomalies",
            "title": "Outlier & Anomaly Detection",
            "available": True,
            "reason": f"Detect IQR or z-score outliers across {len(numeric_cols)} numeric columns.",
        })
    if datetime_cols and numeric_cols and row_count >= 4:
        ops.append({
            "capability_id": "forecasting",
            "title": "Monthly Time-Series Forecasting",
            "available": True,
            "reason": f"Date column '{datetime_cols[0]}' and numeric target '{numeric_cols[0]}' detected.",
        })
    if qual.get("issues"):
        ops.append({
            "capability_id": "cleaning",
            "title": "Data Cleaning Plan",
            "available": True,
            "reason": f"{len(qual['issues'])} quality issue(s) can be reviewed and cleaned safely.",
        })
    if candidate_targets and row_count >= 20:
        ops.append({
            "capability_id": "automl",
            "title": "AutoML Model Training",
            "available": True,
            "reason": f"{len(candidate_targets)} candidate target column(s) suitable for supervised ML.",
        })

    return {
        "row_count": row_count,
        "column_count": int(prof.get("column_count") or len(df.columns)),
        "quality_score": qual.get("score"),
        "column_roles": {
            "numeric": numeric_cols,
            "categorical": categorical_cols,
            "datetime": datetime_cols,
            "boolean": boolean_cols,
            "identifier": identifier_cols,
        },
        "suggested_defaults": {
            "date_column": datetime_cols[0] if datetime_cols else None,
            "group_by": categorical_cols[0] if categorical_cols else (boolean_cols[0] if boolean_cols else None),
            "value_columns": numeric_cols[:5],
        },
        "candidate_targets": candidate_targets[:8],
        "recommended_operations": ops,
    }
