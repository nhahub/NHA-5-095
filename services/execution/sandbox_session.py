from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from config.settings import settings
from services.execution.e2b_sandbox import build_create_kwargs
from services.monitoring.metrics import record_sandbox_execution

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunOutcome:
    ok: bool
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


class SandboxSession(Protocol):
    def create(self) -> None: ...
    def write_file(self, path: str, content: str | bytes) -> None: ...
    def read_file(self, path: str) -> bytes: ...
    def run_file(self, entrypoint: str, timeout: int | None = None) -> RunOutcome: ...
    def list_files(self) -> list[str]: ...
    def close(self) -> None: ...


def safe_relative_path(path: str) -> str:
    """Reject absolute paths, traversal and hidden/odd names."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Path must be a non-empty string.")
    p = PurePosixPath(path.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or any(part.startswith(".") for part in p.parts):
        raise ValueError(f"Path is not allowed: {path!r}")
    return str(p)


class E2BSandboxSession:
    def __init__(self, *, api_key: str | None = None, template_id: str | None = None, timeout: int | None = None):
        self.api_key = api_key
        self.template_id = template_id
        self.timeout = timeout if timeout is not None else settings.e2b.timeout
        self._sandbox = None

    def create(self) -> None:
        if self._sandbox is not None:
            return
        try:
            from e2b_code_interpreter import Sandbox
        except ImportError as exc:
            raise RuntimeError("E2B SDK is not installed.") from exc
        log.info("Creating E2B sandbox (template=%s, timeout=%ss)", self.template_id or "default", self.timeout)
        self._sandbox = Sandbox.create(**build_create_kwargs(
            api_key=self.api_key, template_id=self.template_id, timeout=self.timeout))

    def _box(self):
        if self._sandbox is None:
            raise RuntimeError("Sandbox has not been created; call create_sandbox first.")
        return self._sandbox

    def write_file(self, path, content):
        self._box().files.write(safe_relative_path(path), content)

    def read_file(self, path):
        box = self._box()
        path = safe_relative_path(path)
        try:
            raw = box.files.read(path, format="bytes")
        except TypeError:
            raw = box.files.read(path)
        return raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)

    def run_file(self, entrypoint, timeout=None):
        entrypoint = safe_relative_path(entrypoint)
        effective_timeout = timeout or self.timeout
        started = time.perf_counter()
        try:
            execution = self._box().run_code(
                f"exec(compile(open({entrypoint!r}, 'r', encoding='utf-8').read(), {entrypoint!r}, 'exec'))",
                timeout=effective_timeout)
        except Exception as exc:
            record_sandbox_execution("infrastructure", time.perf_counter() - started)
            log.warning("E2B run_code raised %s: %s", type(exc).__name__, exc)
            raise
        duration = time.perf_counter() - started
        logs = getattr(execution, "logs", None)
        stdout = "".join(getattr(logs, "stdout", []) or [])
        stderr = "".join(getattr(logs, "stderr", []) or [])
        error = getattr(execution, "error", None)
        if error:
            value = getattr(error, "value", None) or str(error)
            record_sandbox_execution("error", duration)
            log.warning("E2B script '%s' failed after %.2fs: %s", entrypoint, duration, value)
            return RunOutcome(False, stdout, stderr, f"{value}\n{getattr(error, 'traceback', '') or ''}".strip())
        record_sandbox_execution("success", duration)
        log.info("E2B script '%s' completed in %.2fs", entrypoint, duration)
        return RunOutcome(True, stdout, stderr)

    def list_files(self):
        entries = self._box().files.list(".")
        return sorted(getattr(e, "name", str(e)) for e in entries)

    def close(self) -> None:
        if self._sandbox is not None:
            try:
                self._sandbox.kill()
                log.debug("Closed E2B sandbox")
            except Exception as exc:
                log.warning("Failed to close E2B sandbox cleanly: %s", exc)
            self._sandbox = None


class LocalSandboxSession:
    """TEST/OFFLINE ONLY. Executes scripts in a temp dir; provides no isolation."""

    def __init__(self, timeout: int = 300):
        self.timeout = timeout
        self._dir: Path | None = None

    def create(self) -> None:
        if self._dir is None:
            self._dir = Path(tempfile.mkdtemp(prefix="pipemind_local_sbx_"))

    def _root(self) -> Path:
        if self._dir is None:
            raise RuntimeError("Sandbox has not been created; call create_sandbox first.")
        return self._dir

    def write_file(self, path, content):
        target = self._root() / safe_relative_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)

    def read_file(self, path):
        target = self._root() / safe_relative_path(path)
        if not target.is_file():
            raise FileNotFoundError(path)
        return target.read_bytes()

    def run_file(self, entrypoint, timeout=None):
        entry = self._root() / safe_relative_path(entrypoint)
        env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "SYSTEMROOT", "TEMP", "TMP"}}
        try:
            proc = subprocess.run([sys.executable, str(entry)], cwd=self._root(), capture_output=True,
                                  text=True, timeout=timeout or self.timeout, env=env)
        except subprocess.TimeoutExpired:
            return RunOutcome(False, error="Timed out while running the script.")
        if proc.returncode != 0:
            return RunOutcome(False, proc.stdout, proc.stderr, proc.stderr.strip()[-3000:] or f"exit code {proc.returncode}")
        return RunOutcome(True, proc.stdout, proc.stderr)

    def list_files(self):
        root = self._root()
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())

    def close(self) -> None:
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
