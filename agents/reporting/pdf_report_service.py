from __future__ import annotations
import json, logging, os
from pathlib import Path
from typing import Callable
from .md_to_pdf import md_to_pdf
from .pdf_agent import generate_pdf_with_plan

log = logging.getLogger(__name__)
LLMCall = Callable[[str, str], str]

class PDFReportService:
    def __init__(self, *, llm_call: LLMCall | None = None, llm_unavailable_reason: str | None = None,
                 mode: str | None = None, skill_dir: str | Path | None = None, max_attempts: int = 2):
        self.llm_call = llm_call
        self.llm_unavailable_reason = llm_unavailable_reason
        self.mode = (mode or os.getenv('PDF_AGENT_MODE', 'auto')).lower()
        self.skill_dir = Path(skill_dir) if skill_dir else Path(__file__).parent / 'skills' / 'pdf'
        self.max_attempts = max_attempts

    def _resolve_llm(self):
        if self.llm_call:
            return self.llm_call
        self.llm_unavailable_reason = self.llm_unavailable_reason or (
            'No Reporting LLM adapter was injected. Configure REPORTING_LLM_PROVIDER and '
            'REPORTING_LLM_MODEL, then initialize it through services.llm.factory.'
        )
        return None

    def render(self, markdown: str, output_path: str | Path = 'outputs/report.pdf') -> Path:
        path = Path(output_path); path.parent.mkdir(parents=True, exist_ok=True)
        mode = self.mode
        if mode not in {'auto', 'agent', 'template'}:
            raise ValueError("PDF_AGENT_MODE must be auto, agent, or template")
        llm = None if mode == 'template' else self._resolve_llm()
        if mode == 'agent' and llm is None:
            # Agent mode remains resilient: fallback still creates the deliverable.
            pass
        if llm is None:
            md_to_pdf(markdown, str(path))
            reason = ('Adaptive PDF agent disabled by PDF_AGENT_MODE=template.' if mode == 'template'
                      else self.llm_unavailable_reason or 'Reporting LLM is not configured.')
            result = {'status': 'success', 'method': 'template_fallback', 'pdf': str(path.resolve()),
                      'attempts': 0, 'agent_attempted': False, 'fallback_reason': reason, 'errors': [reason]}
        else:
            result = generate_pdf_with_plan(markdown, str(path), llm, str(self.skill_dir),
                                            max_attempts=self.max_attempts, fallback=True)
            result['agent_attempted'] = True
            result['status'] = 'success' if result.get('pdf') and Path(result['pdf']).is_file() else 'failed'
        log_path = path.with_name(path.stem + '_pdf_log.json')
        log_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
        return path
