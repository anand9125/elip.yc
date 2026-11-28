"""Build the resume fixtures (PDF and DOCX) from the expected profile JSON files.

Run from ``backend/``:  ``uv run python -m scripts.build_resume_files``

Every resume is rendered only from its ``<slug>.profile.json``, so the file holds
exactly the facts in the expected profile. PDF output is deterministic.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.contracts import ProfileData

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# layout: header style, section order, heading style, entry style, skills style, font size.
LAYOUTS: dict[str, dict] = {
    "classic": {
        "header": "center",
        "order": ["summary", "experience", "education", "skills"],
        "heading": "rule",
        "entry": "stacked",
        "skills": "comma",
        "size": 10.5,
        "accent": "#1f3a5f",
    },
    "skills_first": {
        "header": "left",
        "order": ["summary", "skills", "experience", "education"],
        "heading": "band",
        "entry": "stacked",
        "skills": "columns",
        "size": 10,
        "accent": "#2e6b4f",
    },
    "compact": {
        "header": "two_col",
        "order": ["summary", "experience", "skills", "education"],
        "heading": "small",
        "entry": "inline",
        "skills": "pipes",
        "size": 9.5,
        "accent": "#7a2e3b",
    },
}

HEADINGS = {
    "a": {
        "summary": "Summary",
        "experience": "Experience",
        "education": "Education",
        "skills": "Skills",
    },
    "b": {
        "summary": "Profile",
        "experience": "Work History",
        "education": "Education and Training",
        "skills": "Technical Skills",
    },
    "c": {
        "summary": "Professional Summary",
        "experience": "Professional Experience",
        "education": "Academic Background",
        "skills": "Core Competencies",
    },
}

# slug -> (layout, headings, show work authorization)
STYLES: dict[str, tuple[str, str, bool]] = {
    "asha-rao": ("classic", "a", True),
    "kabir-malhotra": ("skills_first", "b", False),
    "sneha-kulkarni": ("compact", "a", True),
    "vikram-reddy": ("classic", "b", False),
    "priya-nair": ("skills_first", "c", True),
    "emily-carter": ("compact", "c", True),
    "marcus-johnson": ("compact", "b", False),
    "oliver-bennett": ("classic", "c", True),
    "lena-vogel": ("skills_first", "a", True),
    "wei-tan": ("compact", "b", False),
    "chidi-okafor": ("skills_first", "c", True),
    "beatriz-santos": ("classic", "a", False),
}


def month_year(value: date) -> str:
    return f"{MONTHS[value.month - 1]} {value.year}"


def date_range(start: date | None, end: date | None, current: bool) -> str:
    left = month_year(start) if start else ""
    right = "Present" if current or end is None else month_year(end)
    return f"{left} – {right}" if left else right


def years_text(years: float) -> str:
    return f"{years:g} yrs"


def skill_text(skill) -> str:
    if skill.years is None:
        return skill.name
    return f"{skill.name} ({years_text(skill.years)})"


def education_line(item) -> str:
    degree = ", ".join(part for part in (item.degree, item.field) if part)
    years = ""
    if item.start_year and item.end_year:
        years = f"{item.start_year} – {item.end_year}"
    elif item.end_year:
        years = str(item.end_year)
    return " | ".join(part for part in (degree, item.institution, years) if part)


def contact_lines(profile: ProfileData, show_auth: bool) -> list[str]:
    contact = profile.contact
    lines = [part for part in (contact.email, contact.phone, profile.location) if part]
    if contact.links:
        lines.append(" | ".join(contact.links))
    if show_auth and profile.work_authorization:
        lines.append(f"Work authorization: {profile.work_authorization}")
    return lines


# --------------------------------------------------------------------------- PDF


def build_pdf(profile: ProfileData, path: Path, layout: dict, headings: dict, show_auth: bool):
    size = layout["size"]
    accent = colors.HexColor(layout["accent"])
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=size, leading=size * 1.3)
    muted = ParagraphStyle("muted", parent=base, textColor=colors.HexColor("#444444"))
    italic = ParagraphStyle("italic", parent=muted, fontName="Helvetica-Oblique")
    bold = ParagraphStyle("bold", parent=base, fontName="Helvetica-Bold")
    name_style = ParagraphStyle(
        "name",
        parent=base,
        fontName="Helvetica-Bold",
        fontSize=size + 9,
        leading=(size + 9) * 1.2,
        textColor=accent,
        alignment=TA_CENTER if layout["header"] == "center" else TA_LEFT,
    )
    center = ParagraphStyle("center", parent=muted, alignment=TA_CENTER)
    right = ParagraphStyle("right", parent=muted, alignment=TA_RIGHT)
    bullet = ParagraphStyle("bullet", parent=base, leftIndent=12, bulletIndent=2, spaceAfter=1)
    heading_style = ParagraphStyle(
        "heading",
        parent=base,
        fontName="Helvetica-Bold",
        fontSize=size + 1.5,
        textColor=accent,
        spaceBefore=8,
        spaceAfter=2,
    )

    story: list = []
    name = escape(profile.contact.full_name or "")
    lines = [escape(line) for line in contact_lines(profile, show_auth)]
    headline = escape(profile.headline or "")

    if layout["header"] == "center":
        story += [Paragraph(name, name_style), Paragraph(headline, center)]
        story += [Paragraph(line, center) for line in lines]
    elif layout["header"] == "left":
        story += [Paragraph(name, name_style), Paragraph(f"<b>{headline}</b>", base)]
        story += [Paragraph(line, muted) for line in lines]
    else:
        left_cell = [Paragraph(name, name_style), Paragraph(headline, bold)]
        right_cell = [Paragraph(line, right) for line in lines]
        table = Table([[left_cell, right_cell]], colWidths=[95 * mm, 85 * mm])
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, 0), 1, accent),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(table)

    def heading(text: str) -> None:
        if layout["heading"] == "band":
            band = Table([[Paragraph(f"<font color='white'>{escape(text.upper())}</font>", bold)]])
            band.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), accent),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.extend([Spacer(1, 6), band, Spacer(1, 3)])
        elif layout["heading"] == "small":
            story.append(Paragraph(escape(text.upper()), heading_style))
        else:
            story.append(Paragraph(escape(text), heading_style))
            story.append(HRFlowable(width="100%", thickness=0.8, color=accent, spaceAfter=3))

    for section in layout["order"]:
        if section == "summary" and profile.summary:
            heading(headings["summary"])
            story.append(Paragraph(escape(profile.summary), base))
        elif section == "experience" and profile.experiences:
            heading(headings["experience"])
            for item in profile.experiences:
                dates = escape(date_range(item.start_date, item.end_date, item.is_current))
                where = escape(item.location or "")
                title = f"{escape(item.title)} | {escape(item.company)}"
                if layout["entry"] == "inline":
                    row = Table(
                        [[Paragraph(f"<b>{title}</b>", base), Paragraph(dates, right)]],
                        colWidths=[125 * mm, 55 * mm],
                    )
                    row.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 4)]))
                    story.append(row)
                    story.append(Paragraph(where, italic))
                else:
                    story.append(Spacer(1, 4))
                    story.append(Paragraph(f"<b>{title}</b>", base))
                    story.append(Paragraph(f"{where} | {dates}", italic))
                for text in item.bullets:
                    story.append(Paragraph(escape(text), bullet, bulletText="•"))
        elif section == "education" and profile.education:
            heading(headings["education"])
            for item in profile.education:
                story.append(Paragraph(escape(education_line(item)), base))
        elif section == "skills" and profile.skills:
            heading(headings["skills"])
            items = [escape(skill_text(skill)) for skill in profile.skills]
            if layout["skills"] == "columns":
                half = (len(items) + 1) // 2
                rows = []
                for i in range(half):
                    pair = [items[i], items[i + half] if i + half < len(items) else ""]
                    rows.append([Paragraph(f"• {c}" if c else "", base) for c in pair])
                grid = Table(rows, colWidths=[90 * mm, 90 * mm])
                grid.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 1)]))
                story.append(grid)
            elif layout["skills"] == "pipes":
                story.append(Paragraph(" | ".join(items), base))
            else:
                story.append(Paragraph(", ".join(items), base))

    page = letter if profile.country == "US" else A4
    doc = SimpleDocTemplate(
        str(path),
        pagesize=page,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{profile.contact.full_name} - Resume",
        author=profile.contact.full_name or "",
        invariant=1,
    )
    doc.build(story)


# -------------------------------------------------------------------------- DOCX


def _rule_below(paragraph, color: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", color)):
        bottom.set(qn(f"w:{key}"), value)
    borders.append(bottom)
    p_pr.append(borders)


def _shade(paragraph, color: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:color"), "auto")
    shade.set(qn("w:fill"), color)
    p_pr.append(shade)


def build_docx(profile: ProfileData, path: Path, layout: dict, headings: dict, show_auth: bool):
    size = layout["size"]
    hex_color = layout["accent"].lstrip("#")
    accent = RGBColor.from_string(hex_color.upper())
    document = Document()
    section = document.sections[0]
    section.left_margin = section.right_margin = Inches(0.75)
    section.top_margin = section.bottom_margin = Inches(0.65)
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(size + 0.5)
    normal.paragraph_format.space_after = Pt(2)

    def para(
        text="", bold=False, italic=False, align=None, color=None, font_size=None, container=None
    ):
        target = container if container is not None else document
        p = target.add_paragraph()
        if text:
            run = p.add_run(text)
            run.bold = bold
            run.italic = italic
            if color is not None:
                run.font.color.rgb = color
            if font_size:
                run.font.size = Pt(font_size)
        if align is not None:
            p.alignment = align
        return p

    name = profile.contact.full_name or ""
    lines = contact_lines(profile, show_auth)
    if layout["header"] == "center":
        para(name, True, align=WD_ALIGN_PARAGRAPH.CENTER, color=accent, font_size=size + 9)
        para(profile.headline or "", align=WD_ALIGN_PARAGRAPH.CENTER)
        for line in lines:
            para(line, align=WD_ALIGN_PARAGRAPH.CENTER)
    elif layout["header"] == "left":
        para(name, True, color=accent, font_size=size + 9)
        para(profile.headline or "", bold=True)
        for line in lines:
            para(line)
    else:
        table = document.add_table(rows=1, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        left, right = table.rows[0].cells
        left.paragraphs[0].add_run(name).bold = True
        left.paragraphs[0].runs[0].font.size = Pt(size + 9)
        left.paragraphs[0].runs[0].font.color.rgb = accent
        left.add_paragraph(profile.headline or "").runs[0].bold = True
        right.paragraphs[0].add_run(lines[0] if lines else "")
        right.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for line in lines[1:]:
            para(line, align=WD_ALIGN_PARAGRAPH.RIGHT, container=right)
        _rule_below(document.add_paragraph(), hex_color)

    def heading(text: str) -> None:
        if layout["heading"] == "band":
            p = para(text.upper(), True, color=RGBColor(255, 255, 255))
            _shade(p, hex_color)
        elif layout["heading"] == "small":
            p = para(text.upper(), True, color=accent)
        else:
            p = para(text, True, color=accent, font_size=size + 2)
            _rule_below(p, hex_color)
        p.paragraph_format.space_before = Pt(8)

    for key in layout["order"]:
        if key == "summary" and profile.summary:
            heading(headings["summary"])
            para(profile.summary)
        elif key == "experience" and profile.experiences:
            heading(headings["experience"])
            for item in profile.experiences:
                dates = date_range(item.start_date, item.end_date, item.is_current)
                title = f"{item.title} | {item.company}"
                p = document.add_paragraph()
                p.paragraph_format.space_before = Pt(4)
                p.add_run(title).bold = True
                if layout["entry"] == "inline":
                    p.paragraph_format.tab_stops.add_tab_stop(Inches(7.0), WD_TAB_ALIGNMENT.RIGHT)
                    p.add_run(f"\t{dates}")
                    para(item.location or "", italic=True)
                else:
                    para(f"{item.location or ''} | {dates}", italic=True)
                for text in item.bullets:
                    document.add_paragraph(text, style="List Bullet")
        elif key == "education" and profile.education:
            heading(headings["education"])
            for item in profile.education:
                para(education_line(item))
        elif key == "skills" and profile.skills:
            heading(headings["skills"])
            items = [skill_text(skill) for skill in profile.skills]
            if layout["skills"] == "columns":
                half = (len(items) + 1) // 2
                grid = document.add_table(rows=half, cols=2)
                for i in range(half):
                    grid.cell(i, 0).text = f"• {items[i]}"
                    if i + half < len(items):
                        grid.cell(i, 1).text = f"• {items[i + half]}"
            elif layout["skills"] == "pipes":
                para(" | ".join(items))
            else:
                para(", ".join(items))

    document.core_properties.author = name
    document.core_properties.title = f"{name} - Resume"
    document.save(str(path))


def main() -> None:
    index = json.loads((FIXTURES / "resumes" / "index.json").read_text())
    for entry in index:
        slug = entry["slug"]
        profile = ProfileData.model_validate_json((FIXTURES / entry["profile_file"]).read_text())
        layout_name, heading_key, show_auth = STYLES[slug]
        out = FIXTURES / entry["resume_file"]
        builder = build_pdf if entry["format"] == "pdf" else build_docx
        builder(profile, out, LAYOUTS[layout_name], HEADINGS[heading_key], show_auth)
        print(f"wrote {out.relative_to(FIXTURES.parent)} ({layout_name})")


if __name__ == "__main__":
    main()
