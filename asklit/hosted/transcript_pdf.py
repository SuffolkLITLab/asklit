from datetime import datetime
from pathlib import Path
from unicodedata import normalize
from xml.sax.saxutils import escape as xml_escape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from urllib.parse import urlsplit
import threading
from typing import List, Dict, Any

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.units import inch
from io import BytesIO


_pdf_lock = threading.Lock()


class UnsupportedTranscriptText(ValueError):
    """Use browser shaping and system fonts for unsupported text."""


def _transcript_font():
    # Called under _pdf_lock. Development machines may lack the hosted font.
    name = "AskLitTranscript"
    if name not in pdfmetrics.getRegisteredFontNames():
        folder = Path("/usr/share/fonts/truetype/noto")
        path = next((folder / f for f in ("NotoSans-Regular.ttf", "NotoSansMono-Regular.ttf")
                     if (folder / f).is_file()), "Vera.ttf")
        pdfmetrics.registerFont(TTFont(name, str(path)))
    return pdfmetrics.getFont(name)


def _generate_pdf_impl(
    group_name: str,
    messages: List[Dict[str, Any]],
    status: Dict[str, Any],
    student_name: str | None = None,
    organization_name: str | None = None,
    bot_id: str | None = None,
) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=48,
        rightMargin=48,
        topMargin=48,
        bottomMargin=48,
    )
    styles = getSampleStyleSheet()

    title_style = styles["Title"]
    heading = styles["Heading2"]
    font = _transcript_font()

    def escape(value):
        text = normalize("NFC", value)
        if any(c not in "\n\r\t" and not font.face.charToGlyph.get(ord(c)) for c in text):
            raise UnsupportedTranscriptText
        return xml_escape(text)

    normal = styles["BodyText"]
    normal.fontName = font.fontName
    small = ParagraphStyle("Small", parent=normal, fontSize=9, leading=12)
    label_style = ParagraphStyle("Label", parent=small, fontName="Helvetica-Bold")
    user_style = ParagraphStyle("User", parent=normal, textColor=colors.darkblue)
    asst_style = ParagraphStyle("Asst", parent=normal, textColor=colors.black)

    story = []

    # Header
    story.append(Paragraph("Discussion Transcript", title_style))
    story.append(Spacer(1, 0.15 * inch))
    rows = [
        ["Topic", Paragraph(escape(group_name), normal)],
        ["Exported", datetime.now().strftime("%Y-%m-%d %H:%M")],
    ]
    if student_name:
        rows.insert(0, ["Participant", Paragraph(escape(student_name), normal)])
    if organization_name:
        rows.append(["Organization", Paragraph(escape(organization_name), normal)])
    if bot_id:
        rows.append(["AskLit ID", Paragraph(escape(bot_id), small)])
    meta_table = Table(rows, colWidths=[1.2 * inch, 4.8 * inch])
    meta_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph("AI can make mistakes. Check important information. This PDF includes saved chat messages "
                           "and tool results recorded in chat; separate guided forms and uploaded files are not included.", small))

    if status:
        # Doneness summary
        story.append(Paragraph("Completion Analysis", heading))
        story.append(Spacer(1, 0.05 * inch))
        story.append(Paragraph(
            """Note to students: This analysis is provided to help you understand how complete your discussion is. 
            AI feedback can be wrong. This is formative feedback, not a grade or a promise of credit.
            Any formal assessment is independent of this automated feedback.""",
            normal,
        ))
        complete = bool(status.get("complete"))
        confidence = status.get("confidence", 0)
        rationale = status.get("rationale", "") or ""
        follow = status.get("suggested_followup", "") or ""

        summary_rows = [
            ["Complete", "Yes" if complete else "No"],
            ["Confidence", f"{int(confidence * 100)}%"],
        ]
        summary_table = Table(summary_rows, colWidths=[1.2 * inch, 4.8 * inch])
        summary_table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        if status.get("available"):
            story.append(summary_table)
        if rationale:
            story.append(Spacer(1, 0.05 * inch))
            story.append(Paragraph(f"Rationale: {escape(str(rationale))}", normal))
        if follow:
            story.append(Spacer(1, 0.05 * inch))
            story.append(Paragraph(f"Suggested next step: {escape(str(follow))}", normal))

    story.append(Spacer(1, 0.25 * inch))
    story.append(Paragraph("Conversation", heading))
    story.append(Spacer(1, 0.05 * inch))

    def public_url(value):
        if not isinstance(value, str):
            return ""
        try:
            return value if urlsplit(value).scheme in ("http", "https") and urlsplit(value).hostname else ""
        except ValueError:
            return ""

    # Conversation
    for m in messages:
        role = m.get("role")
        content = (m.get("content") or "").strip()
        label = "Participant" if role == "user" else "Assistant"
        style = user_style if role == "user" else asst_style
        # Label
        story.append(Paragraph(f"{label}:", label_style))
        # Escape literal markup before ReportLab parses the paragraph.
        story.append(Paragraph(escape(content).replace("\n", "<br/>"), style))
        if m.get("tool_title"):
            story.append(Paragraph("Tool: " + escape(str(m["tool_title"])), small))
        for link in m.get("tool_links") or []:
            if not isinstance(link, dict):
                continue
            url = public_url(link.get("url"))
            if url:
                label = str(link.get("label") or url)
                story.append(Paragraph("Resource: " + escape(label + ((" — " + url) if label != url else "")), small))
        if m.get("sources"):
            refs = []
            for src in m["sources"]:
                title = src.get("title") or src.get("filename") or src.get("source") or "Reading"
                page = src.get("page_number") or src.get("page")
                url = public_url(src.get("url"))
                refs.append(str(title) + (f" (p. {page})" if page else "") + ((" — " + url) if url else ""))
            if refs:
                story.append(Paragraph("Sources: " + escape("; ".join(refs)), small))
        story.append(Spacer(1, 0.12 * inch))

    doc.build(story)
    return buf.getvalue()


def build_transcript_pdf_bytes(
    group_name: str,
    messages: List[Dict[str, Any]],
    status: Dict[str, Any],
    student_name: str | None = None,
    organization_name: str | None = None,
    bot_id: str | None = None,
) -> bytes:
    with _pdf_lock:
        return _generate_pdf_impl(group_name, messages, status, student_name, organization_name, bot_id)

