from __future__ import annotations

import os
import re
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

_SECRET_KEY = re.compile(r"(api[_-]?key|secret|token|password|authorization|credential)", re.I)
_SECRET_VALUE = re.compile(
    r"(sk-or-v1-[A-Za-z0-9_\-]{8,}|sk-lf-[A-Za-z0-9_\-]{8,}|pk-lf-[A-Za-z0-9_\-]{8,}"
    r"|sk-[A-Za-z0-9_\-]{8,}|gsk_[A-Za-z0-9_\-]{8,}|e2b_[A-Za-z0-9_\-]{8,}"
    r"|Bearer\s+[A-Za-z0-9._\-]{8,})",
    re.I,
)
MAX_STR = 2000


def sanitize(value: Any, _depth: int = 0) -> Any:
    if _depth > 6:
        return "<truncated>"
    if isinstance(value, dict):
        return {str(k): ("<redacted>" if _SECRET_KEY.search(str(k)) else sanitize(v, _depth + 1)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [sanitize(v, _depth + 1) for v in items[:50]]
        if len(items) > 50:
            out.append(f"<{len(items) - 50} more>")
        return out
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, str):
        value = _SECRET_VALUE.sub("<redacted>", value)
        return value if len(value) <= MAX_STR else value[:MAX_STR] + "…<truncated>"
    if hasattr(value, "model_dump"):
        return sanitize(value.model_dump(mode="json"), _depth + 1)
    if hasattr(value, "shape") and hasattr(value, "columns"):  # DataFrame: never log contents
        return f"<DataFrame {value.shape}>"
    return value if isinstance(value, (int, float, bool, type(None))) else str(value)[:MAX_STR]


class SpanHandle:
    def __init__(self, record: dict, lf_span: Any = None):
        self._record, self._lf = record, lf_span

    def update(self, *, output: Any = None, metadata: dict | None = None, model: str | None = None,
               provider: str | None = None, usage: dict | None = None, error: str | None = None) -> None:
        r = self._record
        if output is not None:
            r["output"] = sanitize(output)
        if metadata:
            r["metadata"].update(sanitize(metadata))
        if model:
            r["metadata"]["model"] = model
        if provider:
            r["metadata"]["provider"] = provider
        if usage:
            r["metadata"]["usage"] = sanitize(usage)
        if error:
            r["status"], r["error"] = "error", sanitize(error)
        if self._lf is not None:
            try:
                kw: dict[str, Any] = {}
                if output is not None: kw["output"] = r["output"]
                if metadata or model or provider: kw["metadata"] = r["metadata"]
                if model: kw["model"] = model
                if usage: kw["usage_details"] = {k: int(v) for k, v in usage.items() if isinstance(v, (int, float))}
                if error: kw.update(level="ERROR", status_message=r["error"])
                if kw: self._lf.update(**kw)
            except Exception:
                pass


class Tracer:
    def __init__(self, *, experiment_id: str, run_id: str | None = None, session_id: str | None = None, use_langfuse: bool | None = None):
        self.experiment_id = experiment_id
        self.run_id = run_id or experiment_id
        self.session_id = session_id or self.run_id
        self.records: list[dict] = []
        self._stack: list[str] = []
        self._lf = None
        if use_langfuse is None:
            use_langfuse = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
        if use_langfuse:
            try:
                from langfuse import get_client
                self._lf = get_client()
            except Exception:
                self._lf = None

    @contextmanager
    def span(self, name: str, *, kind: str = "span", input: Any = None, metadata: dict | None = None) -> Iterator[SpanHandle]:
        rec = {
            "id": uuid.uuid4().hex[:12], "parent_id": self._stack[-1] if self._stack else None,
            "name": name, "kind": kind, "status": "ok", "error": None,
            "metadata": {"experiment_id": self.experiment_id, "run_id": self.run_id,
                         "session_id": self.session_id, **sanitize(metadata or {})},
            "input": sanitize(input) if input is not None else None, "output": None,
            "started_at": time.time(), "duration_s": None,
        }
        self.records.append(rec)
        self._stack.append(rec["id"])
        cm, lf_span = None, None
        if self._lf is not None:
            try:
                as_type = kind if kind in {"span", "agent", "tool", "chain", "generation"} else "span"
                kw = {}
                if rec["parent_id"] is None:
                    # Same seed => same trace id, so every stage and every resume of one Experiment lands in ONE trace.
                    kw["trace_context"] = {"trace_id": self._lf.create_trace_id(seed=self.experiment_id)}
                cm = self._lf.start_as_current_observation(name=name, as_type=as_type, input=rec["input"], metadata=rec["metadata"], **kw)
                lf_span = cm.__enter__()
                if rec["parent_id"] is None:
                    # Langfuse session grouping is a trace attribute, not merely metadata.
                    update_trace = getattr(self._lf, "update_current_trace", None)
                    if callable(update_trace):
                        try:
                            update_trace(session_id=self.session_id,
                                         metadata={"experiment_id": self.experiment_id, "run_id": self.run_id})
                        except Exception:
                            pass
            except Exception:
                cm = lf_span = None
        handle = SpanHandle(rec, lf_span)
        t0 = time.perf_counter()
        try:
            yield handle
        except BaseException as exc:  # incl. LangGraph interrupts: record, never swallow
            if type(exc).__name__ not in {"GraphInterrupt", "Interrupt", "ParentCommand"}:
                handle.update(error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            rec["duration_s"] = round(time.perf_counter() - t0, 4)
            self._stack.pop()
            if cm is not None:
                try:
                    cm.__exit__(None, None, None)
                except Exception:
                    pass

    def flush(self) -> None:
        if self._lf is not None:
            try:
                self._lf.flush()
            except Exception:
                pass

    def tree(self) -> list[dict]:
        return self.records


class NullTracer(Tracer):
    def __init__(self):
        super().__init__(experiment_id="none", use_langfuse=False)


def llm_callbacks(run_name: str) -> dict:
    """LangChain `config=` for LLM calls; empty when Langfuse is not configured."""
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return {}
    try:
        from langfuse.langchain import CallbackHandler
        return {"config": {"callbacks": [CallbackHandler()], "run_name": run_name}}
    except Exception:
        return {}


def extract_usage(message: Any) -> dict:
    meta = getattr(message, "usage_metadata", None)
    return dict(meta) if isinstance(meta, dict) else {}
