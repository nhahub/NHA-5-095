from __future__ import annotations

import logging
import time
from typing import Any

from config.settings import settings
from services.monitoring.metrics import record_sandbox_execution

log = logging.getLogger(__name__)


def build_create_kwargs(*, api_key: str | None, template_id: str | None, timeout: int) -> dict[str, Any]:
    """Single source of truth for E2B restrictions (no internet, no public traffic)."""
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "allow_internet_access": False,
        "network": {"allow_public_traffic": False},
    }
    if api_key:
        kwargs["api_key"] = api_key
    if template_id:
        kwargs["template"] = template_id
    return kwargs


class E2BSandboxAdapter:
    """Uploads inputs, executes a generated script, and retrieves declared outputs."""

    def __init__(self, *, api_key: str | None = None, template_id: str | None = None, timeout: int | None = None):
        self.api_key = api_key
        self.template_id = template_id
        self.timeout = timeout if timeout is not None else settings.e2b.timeout

    def execute(self, *, files: dict[str, str | bytes], entrypoint: str, output_paths: list[str]) -> dict[str, bytes]:
        try:
            from e2b_code_interpreter import Sandbox
        except ImportError as exc:
            raise RuntimeError(
                "E2B SDK is not installed. Install the project's e2b-code-interpreter dependency."
            ) from exc

        create_kwargs = build_create_kwargs(api_key=self.api_key, template_id=self.template_id, timeout=self.timeout)

        sandbox = None
        started = time.perf_counter()
        try:
            sandbox = Sandbox.create(**create_kwargs)
            for path, content in files.items():
                sandbox.files.write(path, content)

            # Read-back verification catches incomplete or corrupted uploads before execution.
            for path, content in files.items():
                uploaded = sandbox.files.read(path)
                expected = content.decode("utf-8") if isinstance(content, bytes) else content
                if isinstance(uploaded, bytes):
                    uploaded = uploaded.decode("utf-8")
                if uploaded != expected:
                    raise RuntimeError(f"Sandbox upload verification failed for '{path}'.")

            execution = sandbox.run_code(
                f"exec(compile(open({entrypoint!r}, 'r', encoding='utf-8').read(), {entrypoint!r}, 'exec'))",
                timeout=self.timeout,
            )
            error = getattr(execution, "error", None)
            if error:
                record_sandbox_execution("error", time.perf_counter() - started)
                error_value = getattr(error, "value", None) or str(error)
                traceback = getattr(error, "traceback", None)
                raise RuntimeError(f"Generated script failed: {error_value}\n{traceback or ''}".strip())

            outputs: dict[str, bytes] = {}
            for path in output_paths:
                try:
                    raw = sandbox.files.read(path, format="bytes")
                except TypeError:
                    raw = sandbox.files.read(path)
                if isinstance(raw, str):
                    raw = raw.encode("utf-8")
                outputs[path] = bytes(raw)
            record_sandbox_execution("success", time.perf_counter() - started)
            return outputs
        finally:
            if sandbox is not None:
                try:
                    sandbox.kill()
                except Exception as exc:
                    log.warning("Failed to kill E2B sandbox cleanly: %s", exc)
