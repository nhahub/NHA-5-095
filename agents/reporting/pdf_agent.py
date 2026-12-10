from __future__ import annotations

from services.tracking.tracing import llm_callbacks
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

LLMCall = Callable[[str, str], str]

CONTRACT = """You are PipeMind's adaptive PDF design-planning agent.
Read report.md and the design skill. Do NOT generate Python code.
Return exactly one JSON object (optionally inside a json code fence) with this schema:
{
  "report_type": "iterative_ml_experiment | single_experiment | evaluation_summary | general_technical_report",
  "executive_summary": "2-3 sentences that quote the concrete facts copied exactly from report.md: number of experiments, the Critic verdicts, the best model and its metric value. No invented or recalculated numbers",
  "visual_priority": ["final_model", "experiment_comparison", "critic_decisions"],
  "components": {"cover": true, "executive_summary": true, "kpi_cards": true,
    "experiment_comparison": true, "experiment_details": true, "final_model": true,
    "reproducibility": true, "limitations": true},
  "kpi_labels": ["EXPERIMENTS RUN", "FINAL CRITIC VERDICT", "FINAL MODEL"],
  "comparison_style": "table | compact",
  "page_orientation": "portrait | landscape",
  "warnings": [],
  "design_rationale": ["brief explanation of decisions, grounded in report content"]
}

AGENT TASK: analyze the actual report structure and select only useful components.
Do not blindly enable every component. For example, disable final_model if no Critic-accepted model exists;
use fewer KPI cards if the source lacks facts; choose landscape only if the actual comparison table needs it.
The plan must be grounded exclusively in report.md. Never invent, calculate, round, or modify factual values.
Keep workflow status distinct from Critic verdict and preserve experiment-to-verdict associations.
Use the executive summary only when it can be written without adding unsupported facts.
Return valid JSON only. No markdown commentary.
"""


#  pieces
def load_skill(skill_dir: str, extra_files: tuple[str, ...] = (), max_chars: int = 20000) -> str:
    """Skill text for the system prompt: SKILL.md only by default (keeps the prompt small for rate-limited APIs).
    Pass extra_files=("REFERENCE.md",) to add more, everything is truncated to max_chars."""
    root = Path(skill_dir)
    skill = root / "SKILL.md"
    if not skill.exists():
        raise FileNotFoundError(f"SKILL.md not found in {skill_dir}")
    parts = [skill.read_text(encoding="utf-8")]
    for name in extra_files:
        f = root / name
        if f.exists():
            parts.append(f"\n\n# {name}\n" + f.read_text(encoding="utf-8"))
    return "\n".join(parts)[:max_chars]


def extract_code(llm_text: str) -> str | None:
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", llm_text or "", re.DOTALL)
    return m.group(1).strip() if m and m.group(1).strip() else None


def report_numbers(md: str) -> set[str]:
    """Decimals like 0.8800 / 1600.0000 that appear in the report (the values we protect)."""
    return set(re.findall(r"\d+\.\d{2,}", md))


def pdf_text(pdf_path: str) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(pdf_path).pages)


def validate_pdf(pdf_path: str, md: str) -> str | None:
    """None if the PDF is acceptable, otherwise a short error message (it is sent back to the model)."""
    if not Path(pdf_path).exists():
        return "output.pdf was not created."
    try:
        text = pdf_text(pdf_path)
    except Exception as exc:  # noqa: BLE001
        return f"output.pdf cannot be opened: {type(exc).__name__}: {exc}"
    if not text.strip():
        return "output.pdf has no extractable text."
    squashed = re.sub(r"\s+", "", text)
    missing = sorted(n for n in report_numbers(md) if n not in squashed)
    if missing:
        return f"These numbers from report.md are missing or changed in the PDF: {', '.join(missing[:10])}."
    headings = [h.lstrip("# ").strip() for h in md.splitlines() if re.match(r"^#{1,3}\s+", h)]
    gone = [h for h in headings if re.sub(r"\s+", "", re.sub(r"[`*_]", "", h)) not in squashed]
    if gone:
        return f"These section headings are missing in the PDF: {', '.join(gone[:5])}."
    return None


def run_script(code: str, workdir: str, timeout: int = 60) -> str | None:
    """Run the generated script. None on success, otherwise the error text."""
    script = Path(workdir) / "render.py"
    script.write_text(code, encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": workdir, "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run([sys.executable, "-I", str(script)], cwd=workdir, env=env, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"The script did not finish within {timeout} seconds (infinite loop?)."
    if proc.returncode != 0:
        return f"The script failed (exit {proc.returncode}):\n{(proc.stderr or proc.stdout)[-1500:]}"
    return None


#  adaptive planning
def extract_json_object(text: str) -> dict | None:
    """Extract a JSON design plan from a plain or fenced model response."""
    raw = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S | re.I)
    if fenced:
        raw = fenced.group(1)
    else:
        first, last = raw.find("{"), raw.rfind("}")
        if first < 0 or last <= first:
            return None
        raw = raw[first:last + 1]
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def validate_design_plan(plan: dict, report_md: str) -> str | None:
    """Reject malformed or unsupported plan choices before rendering."""
    required = {"report_type", "components", "kpi_labels", "page_orientation", "design_rationale"}
    missing = sorted(required - set(plan))
    if missing:
        return f"Design plan is missing fields: {', '.join(missing)}"
    components = plan.get("components")
    if not isinstance(components, dict) or not all(isinstance(v, bool) for v in components.values()):
        return "Design plan components must be a JSON object of boolean values."
    if plan.get("page_orientation") not in {"portrait", "landscape"}:
        return "page_orientation must be portrait or landscape."
    if not isinstance(plan.get("kpi_labels"), list) or not all(isinstance(x, str) for x in plan["kpi_labels"]):
        return "kpi_labels must be a list of strings."
    # Numbers quoted in the summary must exist in the report (the model must not invent or round values).
    summary = plan.get("executive_summary")
    if isinstance(summary, str):
        unknown = sorted(n for n in report_numbers(summary) if n not in report_numbers(report_md))
        if unknown:
            return f"executive_summary contains numbers that are not in report.md: {', '.join(unknown)}. Copy values exactly or remove them."
    # A final-model panel is only valid when an accepted experiment is explicitly recorded.
    if components.get("final_model") and not re.search(r"(?i)critic[_ ]verdict[^\n]*accept|critic.*accept", report_md):
        # The report may still explicitly state that no verified model exists; don't show a success panel.
        if "no verified model" in report_md.lower() or "no experiment was accepted" in report_md.lower():
            components["final_model"] = False
    return None


def _write_json_sidecar(out_pdf: str, suffix: str, payload: dict) -> str:
    path = str(Path(out_pdf).with_name(Path(out_pdf).stem + suffix))
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def generate_pdf_with_plan(report_md: str, out_pdf: str, llm_call: LLMCall, skill_dir: str,
                           max_attempts: int = 2, fallback: bool = True) -> dict:
    """LLM analyzes and plans; trusted Python renderer executes the plan and validates the PDF."""
    try:
        from .md_to_pdf import md_to_pdf
    except ImportError:
        from md_to_pdf import md_to_pdf
    system = load_skill(skill_dir) + "\n\n--- ADAPTIVE AGENT CONTRACT ---\n" + CONTRACT
    result = {"method": "failed", "pdf": None, "attempts": 0, "errors": [], "stage": "planning"}
    feedback = ""
    for attempt in range(1, max_attempts + 1):
        result["attempts"] = attempt
        user = ("Analyze this complete PipeMind report and create an adaptive design plan.\n\n"
                "REPORT.MD:\n" + report_md + ("\n\nPrevious plan issue: " + feedback if feedback else ""))
        try:
            response = llm_call(system, user)
        except Exception as exc:
            result["errors"].append(f"LLM_UNAVAILABLE: {type(exc).__name__}: {exc}")
            break
        plan = extract_json_object(response)
        if plan is None:
            feedback = "Response was not a valid JSON object matching the requested design-plan schema."
            result["errors"].append(feedback)
            continue
        error = validate_design_plan(plan, report_md)
        if error:
            feedback = error
            result["errors"].append(error)
            continue
        try:
            Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
            md_to_pdf(report_md, out_pdf, design_plan=plan)
            validation = validate_pdf(out_pdf, report_md)
            if validation:
                raise ValueError(validation)
            analysis = {
                "report_type": plan.get("report_type"),
                "source_sections": [h.lstrip("# ").strip() for h in report_md.splitlines() if re.match(r"^#{1,3}\s+", h)],
                "experiment_ids": sorted(set(re.findall(r"[A-Za-z0-9_.-]+-exp-\d+", report_md))),
                "source_decimal_values": sorted(report_numbers(report_md)),
            }
            result.update(method="agent_planned", pdf=out_pdf, stage="validated", design_plan=plan)
            result["analysis_path"] = _write_json_sidecar(out_pdf, "_analysis.json", analysis)
            result["design_plan_path"] = _write_json_sidecar(out_pdf, "_design_plan.json", plan)
            return result
        except Exception as exc:
            feedback = f"Renderer/validation failed: {type(exc).__name__}: {exc}"
            result["errors"].append(feedback)
    if fallback:
        try:
            Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
            md_to_pdf(report_md, out_pdf)
            result.update(method="fallback", pdf=out_pdf, stage="fallback_render")
        except Exception as exc:
            result["errors"].append(f"FALLBACK_FAILED: {type(exc).__name__}: {exc}")
    return result


#  main entry
def generate_pdf_with_agent(report_md: str, out_pdf: str, llm_call: LLMCall, skill_dir: str, max_attempts: int = 3,
                            timeout: int = 60, fallback: bool = True, skill_extra_files: tuple[str, ...] = (),
                            mode: str = "planner") -> dict:
    """Generate with adaptive planning by default; mode='code' retains legacy LLM-authored renderers."""
    if mode == "planner":
        return generate_pdf_with_plan(report_md, out_pdf, llm_call, skill_dir, max_attempts=max_attempts, fallback=fallback)
    system = load_skill(skill_dir, skill_extra_files) + "\n\n---\n" + CONTRACT
    result = {"method": "failed", "pdf": None, "attempts": 0, "errors": []}
    feedback = ""
    for attempt in range(1, max_attempts + 1):
        result["attempts"] = attempt
        user = f"Here is report.md:\n\n{report_md}\n" + (f"\nYour previous attempt failed:\n{feedback}\nFix it and answer again.\n" if feedback else "")
        try:
            answer = llm_call(system, user)
        except Exception as exc:  # noqa: BLE001 - LLM outage must not kill the report
            result["errors"].append(f"LLM_UNAVAILABLE: {type(exc).__name__}: {exc}")
            break
        code = extract_code(answer)
        if code is None:
            feedback = "Your answer had no ```python code block."
            result["errors"].append(feedback)
            continue
        # Reject truncated or syntactically incomplete model output before executing it.
        try:
            compile(code, "<pdf_agent_render>", "exec")
        except SyntaxError as exc:
            feedback = f"Generated Python script is incomplete or invalid: {exc}"
            result["errors"].append(feedback)
            continue
        with tempfile.TemporaryDirectory() as work:
            Path(work, "report.md").write_text(report_md, encoding="utf-8")
            error = run_script(code, work, timeout) or validate_pdf(str(Path(work, "output.pdf")), report_md)
            if error is None:
                Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
                Path(out_pdf).write_bytes(Path(work, "output.pdf").read_bytes())
                result.update(method="agent", pdf=out_pdf)
                return result
        feedback = error
        result["errors"].append(error)
    if fallback:
        try:
            from .md_to_pdf import md_to_pdf
        except ImportError:
            from md_to_pdf import md_to_pdf
        Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
        md_to_pdf(report_md, out_pdf)
        result.update(method="fallback", pdf=out_pdf)
    return result


#  notebook adapter (not tested against a real API)
def make_llm_call(chat_model) -> LLMCall:
    """Wrap a LangChain chat model (e.g. the notebook's PRIMARY_LLM on Groq) as llm_call(system, user) -> str."""
    def call(system: str, user: str) -> str:
        reply = chat_model.invoke([("system", system), ("human", user)], **llm_callbacks("pdf_report_planning"))
        return getattr(reply, "content", str(reply))
    return call
