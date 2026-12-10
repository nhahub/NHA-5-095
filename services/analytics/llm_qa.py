"""Grounded AI Q&A and analytical report PDF rendering for TheAnalyst.API."""
from __future__ import annotations

from collections.abc import Iterator
import html as html_lib
import json
import logging
from pathlib import Path
import re
import tempfile
from typing import Any

from agents.reporting.md_to_pdf import md_to_pdf
from config.settings import settings
from services.llm.factory import create_chat_model

log = logging.getLogger(__name__)
_CTX_MARKER = "\n\n---\n[PipeMind calculated results]\n"


def _pick_llm():
    for cfg in (settings.reporting_llm, settings.assessment_llm, settings.planning_llm):
        if cfg.provider and cfg.model:
            p = settings.get_provider_config(cfg.provider)
            if p.api_key:
                return create_chat_model(cfg, settings, max_tokens=1500)
    return None


def _strip_ctx_marker(text: str) -> str:
    idx = text.find(_CTX_MARKER)
    return text[:idx].strip() if idx >= 0 else text.strip()


def _format_chat_prompt(messages: list[Any], evidence: str) -> str:
    history_lines: list[str] = []
    recent = [m for m in messages if isinstance(m, dict)][-10:]
    last_user = ""
    for i, m in enumerate(recent):
        role = str(m.get("role", "")).lower()
        raw = str(m.get("content") or "").strip()
        if not raw:
            continue
        is_last = i == len(recent) - 1
        content = raw if (is_last and role == "user") else _strip_ctx_marker(raw)
        if role == "user":
            last_user = content
            history_lines.append(f"User: {content}")
        elif role == "assistant":
            history_lines.append(f"Assistant: {content}")

    history_block = "\n".join(history_lines[:-1]) if len(history_lines) > 1 else ""
    question = last_user or "Summarize this dataset."
    parts = [
        "You are PipeMind Copilot, an AI data science and analytics assistant.",
        "Answer accurately using ONLY the dataset evidence provided below. "
        "If a figure or column statistic is unavailable, state clearly that it has not been computed yet.",
        "Format your response in clean GitHub-Flavored Markdown (use headings, bullet lists, tables, "
        "and fenced code blocks with language identifiers when helpful). Preserve exact numerical values.",
        f"\nDataset context:\n{evidence}",
    ]
    if history_block:
        parts.append(f"\nRecent conversation:\n{history_block}")
    parts.append(f"\nUser question: {question}")
    return "\n".join(parts)


def _build_evidence_summary(context: dict[str, Any]) -> tuple[str, list[str]]:
    lines: list[str] = []
    citations: list[str] = []

    ds_name = context.get("dataset_name") or "dataset"
    rows = context.get("row_count")
    cols = context.get("column_count")
    if rows is not None or cols is not None:
        lines.append(f"Dataset '{ds_name}': {rows} rows, {cols} columns.")
        citations.append("dataset_metadata")

    profile = context.get("profile_data") or context.get("profile")
    if isinstance(profile, dict) and isinstance(profile.get("columns"), dict):
        col_items = []
        for cname, cdata in list(profile["columns"].items())[:25]:
            ctype = cdata.get("type", "unknown")
            miss = cdata.get("missing_count", 0)
            mean = cdata.get("mean")
            detail = f"{cname} ({ctype}, missing={miss}"
            if mean is not None:
                detail += f", mean={mean:.4g}"
            detail += ")"
            col_items.append(detail)
        lines.append("Columns: " + "; ".join(col_items))
        citations.append("dataset_profile")

    quality = context.get("quality_data") or context.get("quality")
    if isinstance(quality, dict):
        score = quality.get("score")
        issues = quality.get("issues") or []
        lines.append(f"Quality score: {score}/100 ({len(issues)} issue(s)).")
        for issue in issues[:8]:
            if isinstance(issue, dict):
                lines.append(f"  - [{issue.get('severity', 'info')}] {issue.get('column') or 'dataset'}: {issue.get('issue')}")
        citations.append("quality_report")

    metrics = context.get("metrics_results") or context.get("metrics")
    if isinstance(metrics, dict) and metrics:
        lines.append("Computed metrics JSON: " + json.dumps(metrics, ensure_ascii=False)[:3500])
        citations.append("metrics_results")

    anomalies = context.get("anomalies")
    if isinstance(anomalies, dict) and anomalies:
        lines.append("Detected anomalies JSON: " + json.dumps(anomalies, ensure_ascii=False)[:1500])
        citations.append("anomaly_report")

    return "\n".join(lines) if lines else "No stored dataset evidence is currently available.", citations


def answer_analysis(context: dict[str, Any]) -> dict[str, Any]:
    """Answer an analytical question grounded strictly in stored evidence."""
    question = str(context.get("question") or "Summarize the dataset findings.").strip()
    evidence, citations = _build_evidence_summary(context)

    try:
        llm = _pick_llm()
    except Exception as exc:
        log.warning("LLM selection failed in answer_analysis: %s", exc)
        llm = None

    if llm is not None:
        try:
            prompt = (
                "You are a concise, factual data analyst for PipeMind.\n"
                "Answer ONLY from the provided dataset evidence below. Do NOT invent metrics, percentages, "
                "or correlations not present in the evidence. Format clearly using Markdown bullets or tables.\n\n"
                f"Evidence:\n{evidence}\n\n"
                f"Question: {question}"
            )
            msg = llm.invoke(prompt)
            content = str(getattr(msg, "content", msg) or "").strip()
            if content:
                return {"answer": content, "citations": citations, "is_partial": False}
        except Exception as exc:
            log.warning("LLM invocation failed in answer_analysis; returning deterministic summary: %s", exc)

    answer = (
        f"### Evidence Summary for `{question}`\n\n{evidence}"
        "\n\n> Configure an LLM provider key in `.env` for natural-language narrative synthesis."
    )
    return {"answer": answer, "citations": citations, "is_partial": True}


def answer_chat(payload: dict[str, Any]) -> dict[str, Any]:
    """Handle /api/v1/ai/chat payload returning {'response': str} matching AiServiceClient.ReadAnswer."""
    messages = payload.get("messages") or []
    ds_ctx = payload.get("dataset_context") or {}
    evidence, _ = _build_evidence_summary(ds_ctx if isinstance(ds_ctx, dict) else {})
    try:
        llm = _pick_llm()
    except Exception as exc:
        log.warning("LLM selection failed in answer_chat: %s", exc)
        llm = None

    if llm is not None:
        try:
            prompt = _format_chat_prompt(messages if isinstance(messages, list) else [], evidence)
            msg = llm.invoke(prompt)
            content = str(getattr(msg, "content", msg) or "").strip()
            if content:
                return {"response": content}
        except Exception as exc:
            log.warning("LLM invocation failed in answer_chat: %s", exc)

    return {
        "response": (
            f"### Stored Dataset Evidence\n\n{evidence}\n\n"
            "> Note: Configure an LLM API key to enable conversational synthesis."
        )
    }


def stream_chat(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield incremental {'delta': str} chunks followed by {'done': True, 'response': str}."""
    messages = payload.get("messages") or []
    ds_ctx = payload.get("dataset_context") or {}
    evidence, _ = _build_evidence_summary(ds_ctx if isinstance(ds_ctx, dict) else {})
    try:
        llm = _pick_llm()
    except Exception as exc:
        log.warning("LLM selection failed in stream_chat: %s", exc)
        llm = None

    if llm is not None:
        try:
            prompt = _format_chat_prompt(messages if isinstance(messages, list) else [], evidence)
            parts: list[str] = []
            for chunk in llm.stream(prompt):
                delta = str(getattr(chunk, "content", chunk) or "")
                if delta:
                    parts.append(delta)
                    yield {"delta": delta}
            full = "".join(parts).strip()
            if full:
                yield {"done": True, "response": full}
                return
        except Exception as exc:
            log.warning("LLM streaming failed in stream_chat; falling back: %s", exc)

    fallback = (
        f"### Stored Dataset Evidence\n\n{evidence}\n\n"
        "> Note: Configure an LLM API key to enable conversational synthesis."
    )
    step = 48
    for idx in range(0, len(fallback), step):
        yield {"delta": fallback[idx : idx + step]}
    yield {"done": True, "response": fallback}


def render_html_to_pdf_bytes(html: str) -> bytes:
    """Convert HTML analytical report to real PDF bytes via ReportLab."""
    text = html or ""
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.I | re.S)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.I | re.S)
    text = re.sub(r"<h1[^>]*>(.*?)</h1>", r"\n# \1\n", text, flags=re.I | re.S)
    text = re.sub(r"<h2[^>]*>(.*?)</h2>", r"\n## \1\n", text, flags=re.I | re.S)
    text = re.sub(r"<h3[^>]*>(.*?)</h3>", r"\n### \1\n", text, flags=re.I | re.S)
    text = re.sub(r"<strong[^>]*>(.*?)</strong>", r"**\1**", text, flags=re.I | re.S)
    text = re.sub(r"<b[^>]*>(.*?)</b>", r"**\1**", text, flags=re.I | re.S)
    text = re.sub(r"<em[^>]*>(.*?)</em>", r"*\1*", text, flags=re.I | re.S)
    text = re.sub(r"<i[^>]*>(.*?)</i>", r"*\1*", text, flags=re.I | re.S)
    text = re.sub(r"<code[^>]*>(.*?)</code>", r"`\1`", text, flags=re.I | re.S)
    text = re.sub(r"<li[^>]*>(.*?)</li>", r"\n- \1", text, flags=re.I | re.S)
    text = re.sub(r"<(p|div|br|tr)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<t[dh][^>]*>", " | ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    markdown = html_lib.unescape(text)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip() or "# PipeMind Analytical Report\n\nEmpty report."

    with tempfile.TemporaryDirectory(prefix="pipemind_pdf_") as tmp:
        out_path = Path(tmp) / "report.pdf"
        md_to_pdf(markdown, str(out_path))
        return out_path.read_bytes()
