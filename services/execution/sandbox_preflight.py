from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib import metadata

from core.contracts.workflow_error import classify_workflow_error

PROBE_FILE = "probe.py"
PROBE_MARK = "PIPEMIND_PROBE="
# distribution name -> import name (the libraries generated code is allowed to use)
REQUIRED_LIBS = {"pandas": "pandas", "numpy": "numpy", "scipy": "scipy", "scikit-learn": "sklearn", "joblib": "joblib"}

PROBE_SOURCE = f'''import json, sys
out = {{"python": sys.version.split()[0]}}
for name, module in {json.dumps(REQUIRED_LIBS)}.items():
    try:
        out[name] = getattr(__import__(module), "__version__", "unknown")
    except Exception:
        out[name] = None
print({PROBE_MARK!r} + json.dumps(out))
'''


def local_versions() -> dict[str, str | None]:
    import sys
    out: dict[str, str | None] = {"python": ".".join(map(str, sys.version_info[:3]))}
    for dist in REQUIRED_LIBS:
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = None
    return out


def _parts(version: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or "")[:3]) or (0,)


def compare_versions(sandbox: dict, local: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    for dist in REQUIRED_LIBS:
        remote, here = sandbox.get(dist), local.get(dist)
        if remote is None:
            errors.append(f"'{dist}' is NOT installed in the sandbox template (generated code cannot import it).")
            continue
        if here is None or remote == "unknown":
            continue
        r, l = _parts(remote), _parts(here)
        if r == l:
            continue
        where = f"{dist}: template {remote} vs local {here}"
        if dist == "scikit-learn":
            (errors if r[:2] != l[:2] else warnings).append(
                where + (" - model.pkl trained in the sandbox may not unpickle or may predict differently locally."
                         if r[:2] != l[:2] else " (patch difference)"))
        elif dist == "numpy":
            (errors if r[:1] != l[:1] else warnings).append(where + (" - incompatible numpy major versions." if r[:1] != l[:1] else ""))
        elif r[:2] != l[:2]:
            warnings.append(where)
    py_r, py_l = _parts(sandbox.get("python")), _parts(local.get("python"))
    if py_r[:2] != py_l[:2]:
        warnings.append(f"python: template {sandbox.get('python')} vs local {local.get('python')}")
    return errors, warnings


@dataclass
class PreflightReport:
    status: str                      # ok | warning | incompatible | unreachable
    template_id: str | None
    sandbox_versions: dict = field(default_factory=dict)
    local: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    fatal: bool = False              # True when the run should not start

    def render(self) -> str:
        lines = [f"Sandbox preflight: {self.status.upper()}  (template: {self.template_id or 'E2B default - E2B_TEMPLATE_ID not set'})"]
        if self.sandbox_versions:
            lines.append("  template : " + ", ".join(f"{k} {v}" for k, v in self.sandbox_versions.items()))
            lines.append("  local    : " + ", ".join(f"{k} {v}" for k, v in self.local.items()))
        lines += [f"  ERROR   : {e}" for e in self.errors] + [f"  warning : {w}" for w in self.warnings]
        if self.status == "incompatible":
            lines.append("  -> Rebuild the template with the same library versions as this environment (see docs/E2B_TEMPLATE.md).")
        return "\n".join(lines)


def run_preflight(session, template_id: str | None = None, local: dict | None = None) -> PreflightReport:
    """`session` is any SandboxSession (E2B in production, a fake in tests)."""
    local = local or local_versions()
    try:
        try:
            session.create()
            session.write_file(PROBE_FILE, PROBE_SOURCE)
            outcome = session.run_file(PROBE_FILE)
        finally:
            session.close()
    except Exception as exc:  # classified, never raised: the caller decides whether to continue
        err = classify_workflow_error("sandbox_preflight", exc)
        fatal = not err.retryable
        return PreflightReport("unreachable", template_id, local=local, errors=[err.message[:400]],
                               error_code=err.error_code, fatal=fatal)
    if not outcome.ok:
        return PreflightReport("incompatible", template_id, local=local,
                               errors=[f"The probe script failed inside the sandbox: {(outcome.error or '')[:400]}"], fatal=True)
    match = re.search(re.escape(PROBE_MARK) + r"(\{.*\})", outcome.stdout or "")
    if not match:
        return PreflightReport("incompatible", template_id, local=local,
                               errors=["The sandbox did not return version information (is it a code-interpreter template?)."], fatal=True)
    sandbox = json.loads(match.group(1))
    errors, warnings = compare_versions(sandbox, local)
    status = "incompatible" if errors else ("warning" if warnings else "ok")
    return PreflightReport(status, template_id, sandbox, local, errors, warnings, fatal=bool(errors))
