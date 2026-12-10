from __future__ import annotations

import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, LongTable, TableStyle,
    ListFlowable, ListItem, KeepTogether, HRFlowable
)

NAVY = colors.HexColor("#172554")
ACCENT = colors.HexColor("#534AB7")
LAVENDER = colors.HexColor("#EEEDFE")
PALE = colors.HexColor("#F8FAFC")
INK = colors.HexColor("#1F2937")
MUTED = colors.HexColor("#64748B")
BORDER = colors.HexColor("#E2E8F0")
GREEN = colors.HexColor("#15803D")
GREEN_BG = colors.HexColor("#DCFCE7")
AMBER = colors.HexColor("#B45309")
AMBER_BG = colors.HexColor("#FEF3C7")
RED = colors.HexColor("#B91C1C")
RED_BG = colors.HexColor("#FEE2E2")

_ss = getSampleStyleSheet()
ST = {
    "cover": ParagraphStyle("PMCover", parent=_ss["Title"], fontName="Helvetica-Bold",
        fontSize=25, leading=29, textColor=NAVY, alignment=TA_LEFT, spaceAfter=8),
    "eyebrow": ParagraphStyle("PMEyebrow", parent=_ss["Normal"], fontName="Helvetica-Bold",
        fontSize=7.5, leading=10, textColor=ACCENT, spaceAfter=7),
    "subtitle": ParagraphStyle("PMSubtitle", parent=_ss["Normal"], fontSize=9.5,
        leading=14, textColor=MUTED, spaceAfter=12),
    "h1": ParagraphStyle("PMH1", parent=_ss["Heading1"], fontName="Helvetica-Bold",
        fontSize=16, leading=20, textColor=NAVY, spaceBefore=12, spaceAfter=8, keepWithNext=True),
    "h2": ParagraphStyle("PMH2", parent=_ss["Heading2"], fontName="Helvetica-Bold",
        fontSize=11, leading=14, textColor=ACCENT, spaceBefore=10, spaceAfter=5, keepWithNext=True),
    "h3": ParagraphStyle("PMH3", parent=_ss["Heading3"], fontName="Helvetica-Bold",
        fontSize=9.5, leading=12, textColor=NAVY, spaceBefore=8, spaceAfter=4, keepWithNext=True),
    "body": ParagraphStyle("PMBody", parent=_ss["BodyText"], fontName="Helvetica",
        fontSize=8.4, leading=12, textColor=INK, spaceAfter=4),
    "small": ParagraphStyle("PMSmall", parent=_ss["BodyText"], fontSize=7,
        leading=9, textColor=MUTED, spaceAfter=3),
    "bullet": ParagraphStyle("PMBullet", parent=_ss["BodyText"], fontSize=8.1,
        leading=11.5, textColor=INK, leftIndent=8, firstLineIndent=0, spaceAfter=2),
    "cell": ParagraphStyle("PMCell", parent=_ss["BodyText"], fontSize=7,
        leading=9, textColor=INK),
    "cellhead": ParagraphStyle("PMCellHead", parent=_ss["BodyText"], fontName="Helvetica-Bold",
        fontSize=7, leading=9, textColor=colors.white),
    "label": ParagraphStyle("PMLabel", parent=_ss["BodyText"], fontName="Helvetica-Bold",
        fontSize=7.2, leading=10, textColor=NAVY, spaceBefore=4, spaceAfter=3, keepWithNext=True),
    "callout": ParagraphStyle("PMCallout", parent=_ss["BodyText"], fontSize=8.2,
        leading=12, textColor=INK),
}

def _inline(text: str) -> str:
    text = text.replace(r"\|", "|")
    text = escape(text)
    text = re.sub(r"`([^`]+)`", r'<font name="Courier" size="7">\1</font>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w])_(.+?)_(?![\w])", r"<i>\1</i>", text)
    text = re.sub(r"(?<![\w])\*(.+?)\*(?![\w])", r"<i>\1</i>", text)
    return text

def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"): s = s[1:]
    if s.endswith("|"): s = s[:-1]
    return [x.strip() for x in re.split(r"(?<!\\)\|", s)]

def _is_separator(line: str) -> bool:
    cells = _split_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", c.replace(" ", "")) for c in cells)

def _table(rows: list[list[str]], available_width: float):
    if not rows:
        return Spacer(1, 2)
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n-len(r)) for r in rows]
    # Column widths from the content: short tokens (numbers, ids, 'success', verdicts) are never split; the font shrinks if needed.
    from reportlab.pdfbase.pdfmetrics import stringWidth
    plain = [[re.sub(r"[*`]", "", c).replace("\\|", "|") for c in r] for r in rows]
    for size in (7, 6.5, 6, 5.5):
        cap = 12 * size
        mins, wants = [], []
        for c in range(n):
            fnt = lambda i, r_i: "Courier" if "`" in rows[r_i][c] else ("Helvetica-Bold" if i == 0 else "Helvetica")
            toks = [(w, fnt(i, i)) for i, r in enumerate(plain) for w in r[c].split()] or [("", "Helvetica")]
            mins.append(min(max(stringWidth(w, f, size) for w, f in toks), cap * (2.6 if c == 0 else 1.6)) + 12)
            wants.append(max(stringWidth(r[c], fnt(1, i), size) for i, r in enumerate(plain)) + 12)
        if sum(mins) <= available_width:
            break
    widths = list(mins)
    spare = available_width - sum(widths)
    if spare < 0:
        widths = [w * available_width / sum(widths) for w in widths]
    else:
        extra = [max(min(wnt, available_width * 0.45) - m, 0) for wnt, m in zip(wants, mins)]
        widths = [w + spare * e / sum(extra) for w, e in zip(widths, extra)] if sum(extra) else [w + spare / n for w in widths]
    cell_st = ParagraphStyle("cell%s" % size, parent=ST["cell"], fontSize=size, leading=size * 1.3)
    head_st = ParagraphStyle("head%s" % size, parent=ST["cellhead"], fontSize=size, leading=size * 1.3)
    data = []
    for ri, row in enumerate(rows):
        data.append([Paragraph(_inline(v), head_st if ri == 0 else cell_st) for v in row])
    cls = LongTable if len(rows) > 12 else Table
    t = cls(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    commands = [
        ("BACKGROUND",(0,0),(-1,0),NAVY),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("GRID",(0,0),(-1,-1),0.35,BORDER),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),5),
        ("RIGHTPADDING",(0,0),(-1,-1),5),
        ("TOPPADDING",(0,0),(-1,-1),5),
        ("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white, PALE]),
    ]
    t.setStyle(TableStyle(commands))
    return t

def _metric_chart(block: list[list[str]], width: float):
    """Bar chart of the best primary-metric value per experiment. Values are copied from the overview table text
    (e.g. 'RandomForestClassifier (0.9000)'); nothing is computed. Returns None when fewer than 2 values exist."""
    from reportlab.graphics.shapes import Drawing, Rect, String
    head = [h.strip().lower() for h in block[0]]
    if not {"experiment", "primary metric", "best model"} <= set(head):
        return None
    ie, im, ib = head.index("experiment"), head.index("primary metric"), head.index("best model")
    items = []
    for row in block[1:]:
        m = re.search(r"\((\d+\.\d+)\)\s*$", re.sub(r"[*`]", "", row[ib]).strip())
        if m:
            items.append((re.sub(r"[*`]", "", row[ie]), m.group(1), float(m.group(1)), re.sub(r"[*`]", "", row[im])))
    if len(items) < 2:
        return None
    metric = items[0][3]
    top = max(1.0, max(v for _, _, v, _ in items))
    row_h, label_w, pad = 16, 150, 40
    h = 22 + row_h * len(items)
    d = Drawing(width, h)
    d.add(String(0, h - 10, f"Best {metric} per experiment (values copied from the table above)", fontName="Helvetica-Bold", fontSize=7.5, fillColor=NAVY))
    bar_w = width - label_w - pad
    for k, (name, txt, val, _) in enumerate(items):
        y = h - 22 - (k + 1) * row_h + 4
        last = k == len(items) - 1
        d.add(String(0, y + 2, name, fontName="Helvetica", fontSize=7, fillColor=INK))
        d.add(Rect(label_w, y, bar_w, 8, fillColor=PALE, strokeColor=BORDER, strokeWidth=0.3))
        d.add(Rect(label_w, y, bar_w * val / top, 8, fillColor=ACCENT if last else MUTED, strokeColor=None))
        d.add(String(label_w + bar_w + 4, y + 1, txt, fontName="Helvetica-Bold", fontSize=7, fillColor=NAVY))
    return d


def _footer(canvas, doc):
    canvas.saveState()
    w, _ = A4
    canvas.setStrokeColor(BORDER); canvas.setLineWidth(0.45)
    canvas.line(18*mm, 14*mm, w-18*mm, 14*mm)
    canvas.setFont("Helvetica", 7); canvas.setFillColor(MUTED)
    canvas.drawString(18*mm, 9*mm, "PIPEMIND  /  EXPERIMENT REPORT")
    canvas.drawRightString(w-18*mm, 9*mm, f"{doc.page}")
    canvas.restoreState()

def _extract_title(lines: list[str]) -> str:
    for line in lines:
        if line.startswith("# "):
            return line[2:].strip()
    return "PipeMind experiment report"

def _kpi_cards(md: str, design_plan: dict | None = None):
    # Cards are strictly extracted from source text; no values are computed.
    facts = []
    m = re.search(r"\*\*Experiments run:\*\*\s*`?([^`\n]+)", md)
    if m: facts.append(("EXPERIMENTS RUN", m.group(1).strip(), "Recorded workflow count", LAVENDER))
    m = re.search(r"\*\*Final Critic verdict:\*\*\s*`?([^`\n]+)", md)
    if m: facts.append(("FINAL CRITIC VERDICT", m.group(1).strip(), "Last reviewed iteration", GREEN_BG if "accept" in m.group(1).lower() else AMBER_BG))
    # best model and metric value from the Final model section, when explicitly present
    section = re.search(r"## 5\.\s*Final model(.*?)(?=\n## |\Z)", md, re.S|re.I)
    if section:
        mm = re.search(r"\*\*Best model:\*\*\s*(.+)", section.group(1))
        if mm: facts.append(("FINAL MODEL", re.sub(r"[`*]", "", mm.group(1)).strip(), "Critic-accepted model if recorded", PALE))
    if design_plan is not None:
        components = design_plan.get("components", {})
        if not components.get("kpi_cards", True):
            return []
        wanted = design_plan.get("kpi_labels", [])
        if wanted:
            facts = [item for item in facts if item[0] in wanted]
    return facts[:3]

def markdown_to_story(md: str, width: float, design_plan: dict | None = None) -> list:
    lines = md.splitlines()
    story = []
    title = _extract_title(lines)
    components = (design_plan or {}).get("components", {})
    if components.get("cover", True):
        story += [
            Paragraph("PIPEMIND  /  MACHINE LEARNING EXPERIMENT REPORT", ST["eyebrow"]),
            Paragraph(_inline(title), ST["cover"]),
            Paragraph("Experiment tracking, evaluation and reproducibility report", ST["subtitle"]),
            HRFlowable(width="100%", thickness=1.2, color=ACCENT, spaceBefore=1, spaceAfter=10),
        ]
    cards = _kpi_cards(md, design_plan)
    if cards:
        card_cells = []
        for label, value, sub, bg in cards:
            card_cells.append(Table([
                [Paragraph(escape(label), ParagraphStyle("cL"+str(len(card_cells)), parent=ST["small"], fontName="Helvetica-Bold"))],
                [Paragraph(_inline(value), ParagraphStyle("cV"+str(len(card_cells)), parent=ST["body"], fontName="Helvetica-Bold", fontSize=(12 if len(value) <= 22 else 9), leading=(15 if len(value) <= 22 else 12), textColor=NAVY))],
                [Paragraph(escape(sub), ST["small"])]
            ], colWidths=[width/max(1,len(cards))-5],
            style=TableStyle([("BACKGROUND",(0,0),(-1,-1),bg),("BOX",(0,0),(-1,-1),0.55,BORDER),
                              ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),8),
                              ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)])))
        card_table = Table([card_cells], colWidths=[width/len(cards)]*len(cards))
        card_table.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),0),
                                        ("RIGHTPADDING",(0,0),(-1,-1),5),("TOPPADDING",(0,0),(-1,-1),0),
                                        ("BOTTOMPADDING",(0,0),(-1,-1),0)]))
        story += [card_table, Spacer(1, 9)]

    summary = (design_plan or {}).get("executive_summary")
    if components.get("executive_summary", True) and isinstance(summary, str) and summary.strip():
        story += [Paragraph("EXECUTIVE SUMMARY", ST["eyebrow"]),
                  Table([[Paragraph(_inline(summary.strip()), ST["callout"])]], colWidths=[width],
                        style=TableStyle([("BACKGROUND",(0,0),(-1,-1),LAVENDER),("BOX",(0,0),(-1,-1),0.5,BORDER),
                                          ("LEFTPADDING",(0,0),(-1,-1),9),("RIGHTPADDING",(0,0),(-1,-1),9),
                                          ("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)])),
                  Spacer(1, 9)]

    i = 0
    # Skip source H1 title already displayed in the designed cover; preserve all remaining source text.
    while i < len(lines):
        line = lines[i]
        if line.startswith("# "):
            i += 1
        elif not line.strip():
            i += 1
        elif line.startswith("## "):
            story.append(Paragraph(_inline(line[3:].strip()), ST["h1"])); i += 1
            rule = HRFlowable(width="100%", thickness=0.45, color=BORDER, spaceAfter=5)
            rule.keepWithNext = True      # keep heading + rule + first block together (no heading alone at page bottom)
            story.append(rule)
        elif line.startswith("### "):
            story.append(Paragraph(_inline(line[4:].strip()), ST["h2"])); i += 1
        elif line.startswith("|"):
            block=[]
            while i < len(lines) and lines[i].startswith("|"):
                if not _is_separator(lines[i]):
                    block.append(_split_row(lines[i]))
                i += 1
            if block:
                story += [_table(block, width), Spacer(1,7)]
                headers = {re.sub(r"[*`]", "", cell).strip().lower() for cell in block[0]} if block else set()
                is_experiment_comparison = "experiment" in headers and "best model" in headers
                if components.get("experiment_comparison", True) and is_experiment_comparison:
                    chart = _metric_chart(block, width)
                    if chart is not None:
                        story += [KeepTogether([chart]), Spacer(1, 7)]
        elif re.match(r"\s*- ", line):
            items=[]
            while i < len(lines) and re.match(r"\s*- ", lines[i]):
                m=re.match(r"(\s*)- (.*)", lines[i])
                items.append((len(m.group(1)),m.group(2))); i+=1
            top=[]
            for indent, text in items:
                para=Paragraph(_inline(text), ST["bullet"])
                if indent:
                    para=Paragraph("&#8226;&nbsp;&nbsp;"+_inline(text), ParagraphStyle("nested"+str(i), parent=ST["bullet"], leftIndent=20))
                top.append(ListItem(para, leftIndent=0))
            story += [ListFlowable(top, bulletType="bullet", start="\u2022", leftIndent=13,
                                   bulletFontName="Helvetica", bulletFontSize=8), Spacer(1,4)]
        else:
            para=[line.strip()]; i+=1
            while i<len(lines) and lines[i].strip() and not lines[i].startswith(("#","|")) and not re.match(r"\s*- ",lines[i]):
                para.append(lines[i].strip()); i+=1
            text=" ".join(para)
            clean=text.strip()
            # Bold standalone labels become small section labels.
            if re.fullmatch(r"\*\*[^*]+\*\*", clean):
                story.append(Paragraph(_inline(clean), ST["label"]))
            elif clean.startswith("_") and clean.endswith("_"):
                story.append(Paragraph(_inline(clean), ST["small"]))
            else:
                # Verdict and key outcome lines get restrained callout styling.
                if "Critic verdict" in clean or "no verified model" in clean.lower():
                    bg = GREEN_BG if "accept" in clean.lower() else AMBER_BG
                    box=Table([[Paragraph(_inline(clean), ST["callout"])]], colWidths=[width],
                              style=TableStyle([("BACKGROUND",(0,0),(-1,-1),bg),("BOX",(0,0),(-1,-1),0.5,BORDER),
                                                ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),8),
                                                ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
                    story.append(box)
                else:
                    story.append(Paragraph(_inline(clean), ST["body"]))
            story.append(Spacer(1,3))
    return story

def md_to_pdf(md_text: str, pdf_path: str, title: str = "PipeMind experiment report",
              design_plan: dict | None = None) -> str:
    orientation = (design_plan or {}).get("page_orientation", "portrait")
    page_size = landscape(A4) if orientation == "landscape" else A4
    doc=SimpleDocTemplate(pdf_path,pagesize=page_size,leftMargin=18*mm,rightMargin=18*mm,
        topMargin=16*mm,bottomMargin=21*mm,title=title,author="PipeMind")
    doc.build(markdown_to_story(md_text,page_size[0]-36*mm,design_plan),onFirstPage=_footer,onLaterPages=_footer)
    return pdf_path

if __name__ == "__main__":
    src=sys.argv[1]
    dst=sys.argv[2] if len(sys.argv)>2 else re.sub(r"\.md$","",src)+".pdf"
    print(md_to_pdf(Path(src).read_text(encoding="utf-8"),dst))

