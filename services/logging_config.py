"""Structured, secret-redacting application logging for PipeMind."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import sys
from typing import Iterator

_EXPERIMENT_ID: ContextVar[str] = ContextVar("pipemind_experiment_id", default="-")
_THREAD_ID: ContextVar[str] = ContextVar("pipemind_thread_id", default="-")
_RUN_ID: ContextVar[str] = ContextVar("pipemind_run_id", default="-")

_SECRET_PATTERNS = (
    re.compile(r"(sk-or-v1-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(sk-lf-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(pk-lf-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(gsk_[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(e2b_[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9._\-]{8,})", re.IGNORECASE),
    re.compile(
        r"((?:API_KEY|SECRET_KEY|PASSWORD|TOKEN|AUTHORIZATION)\s*[=:]\s*)([^\s,;'\"]+)",
        re.IGNORECASE,
    ),
)


def redact_secrets(text: str) -> str:
    """Redact known API key/token patterns from log strings."""
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS[:-1]:
        out = pat.sub("<redacted>", out)
    out = _SECRET_PATTERNS[-1].sub(r"\1<redacted>", out)
    return out


class ContextAndRedactFilter(logging.Filter):
    """Attach experiment/thread/run context and redact secrets on every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.experiment_id = getattr(record, "experiment_id", _EXPERIMENT_ID.get())
        record.thread_id = getattr(record, "thread_id", _THREAD_ID.get())
        record.run_id = getattr(record, "run_id", _RUN_ID.get())
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (redact_secrets(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


class JsonFormatter(logging.Formatter):
    """Structured JSON lines formatter for Docker and log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "experiment_id": getattr(record, "experiment_id", "-"),
            "thread_id": getattr(record, "thread_id", "-"),
            "run_id": getattr(record, "run_id", "-"),
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    """Readable structured text formatter."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | exp=%(experiment_id)s thread=%(thread_id)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def configure_logging(
    *,
    level: str = "INFO",
    log_format: str = "text",
    log_dir: Path | str | None = Path("logs"),
    log_to_file: bool = True,
) -> logging.Logger:
    """Configure root logging once (idempotent when reconfigured)."""
    root = logging.getLogger()
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(numeric_level)

    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter: logging.Formatter = JsonFormatter() if log_format == "json" else TextFormatter()
    filt = ContextAndRedactFilter()

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(filt)
    root.addHandler(stream_handler)

    if log_to_file and log_dir is not None:
        try:
            target_dir = Path(log_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                target_dir / "pipemind.log",
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            file_handler.setLevel(numeric_level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(filt)
            root.addHandler(file_handler)
        except OSError as exc:
            root.warning("Could not initialize file logging in %s: %s", log_dir, exc)

    # Suppress noisy HTTP transport debug logs so API headers/payloads never leak.
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(max(numeric_level, logging.WARNING))

    return logging.getLogger("pipemind")


@contextmanager
def log_context(
    *,
    experiment_id: str | None = None,
    thread_id: str | None = None,
    run_id: str | None = None,
) -> Iterator[None]:
    """Bind experiment_id, thread_id, and run_id to logs within a block."""
    tokens = []
    if experiment_id is not None:
        tokens.append((_EXPERIMENT_ID, _EXPERIMENT_ID.set(experiment_id)))
    if thread_id is not None:
        tokens.append((_THREAD_ID, _THREAD_ID.set(thread_id)))
    if run_id is not None:
        tokens.append((_RUN_ID, _RUN_ID.set(run_id)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)
