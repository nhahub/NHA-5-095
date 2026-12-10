from __future__ import annotations
from pathlib import Path
from agents.base import Agent

class ReportingAgent(Agent):
    def __init__(self, report_generator, pdf_service, output_dir: str | Path = 'reports'):
        self.report_generator = report_generator
        self.pdf_service = pdf_service
        self.output_dir = Path(output_dir)

    def run(self, *, approved_model, tracking_records, registry_records, report_context):
        markdown = self.report_generator.generate(approved_model=approved_model,
            tracking_records=tracking_records, registry_records=registry_records, report_context=report_context)
        run_id = report_context.get('run_id', 'run')
        safe = ''.join(c if c.isalnum() or c in '-_.' else '_' for c in run_id)
        report_dir = self.output_dir / safe
        report_dir.mkdir(parents=True, exist_ok=True)
        md_path = report_dir / f'{safe}_report.md'
        pdf_path = report_dir / f'{safe}_report.pdf'
        md_path.write_text(markdown, encoding='utf-8')
        rendered = self.pdf_service.render(markdown, pdf_path)
        return {'markdown_path': str(md_path), 'pdf_path': str(rendered),
                'pdf_log_path': str(pdf_path.with_name(pdf_path.stem + '_pdf_log.json'))}
