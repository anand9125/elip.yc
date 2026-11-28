# mypy: disable-error-code="no-untyped-call,attr-defined"
"""Apply accepted edits to a profile, and render a profile to a one-column PDF."""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from app.contracts import ProfileData, SkillData
from app.delivery.tailoring.schemas import TailoredEdit


def apply_edits(profile: ProfileData, edits: list[TailoredEdit]) -> ProfileData:
    """The profile with every accepted edit applied. Other edits are ignored.

    An edit whose ``before`` is no longer in the field (the profile changed
    after drafting) is skipped rather than guessed at.
    """
    result = profile.model_copy(deep=True)
    for edit in edits:
        if edit.accepted is not True:
            continue
        if edit.section == "summary" and result.summary and edit.before in result.summary:
            result.summary = result.summary.replace(edit.before, edit.after, 1)
        elif edit.section == "experience":
            i, j = edit.experience_index, edit.bullet_index
            if i is None or j is None or i >= len(result.experiences):
                continue
            bullets = result.experiences[i].bullets
            if j < len(bullets) and edit.before in bullets[j]:
                bullets[j] = bullets[j].replace(edit.before, edit.after, 1)
        elif edit.section == "skills":
            by_name = {s.name: s for s in result.skills}
            order = [name.strip() for name in edit.after.split(",")]
            if sorted(order) == sorted(by_name):
                result.skills = [SkillData.model_validate(by_name[n].model_dump()) for n in order]
    return result


def _month(value: object) -> str:
    return value.strftime("%b %Y") if hasattr(value, "strftime") else ""


def render_pdf(profile: ProfileData, *, title: str | None = None) -> bytes:
    """A clean, one-column, text-selectable PDF. Contact details come from the profile."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    name_style = ParagraphStyle("name", parent=styles["Title"], fontSize=18, spaceAfter=2)
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=9, leading=12)
    body = ParagraphStyle("body", parent=styles["Normal"], fontSize=10, leading=13)
    heading = ParagraphStyle(
        "heading", parent=styles["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=3
    )
    role = ParagraphStyle("role", parent=body, fontName="Helvetica-Bold", spaceBefore=4)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=10, bulletIndent=0)

    def p(text: str, style: ParagraphStyle) -> Paragraph:
        return Paragraph(escape(text), style)

    contact = profile.contact
    story: list[object] = [p(contact.full_name or "Resume", name_style)]
    line = " | ".join(v for v in (contact.email, contact.phone, profile.location) if v)
    if line:
        story.append(p(line, small))
    if contact.links:
        story.append(p(" | ".join(contact.links), small))
    if profile.headline:
        story.append(Spacer(1, 3 * mm))
        story.append(p(profile.headline, body))
    if profile.summary:
        story.append(p("Summary", heading))
        story.append(p(profile.summary, body))
    if profile.experiences:
        story.append(p("Experience", heading))
        for exp in profile.experiences:
            end = "Present" if exp.is_current else _month(exp.end_date)
            dates = " - ".join(v for v in (_month(exp.start_date), end) if v)
            head = f"{exp.title}, {exp.company}"
            meta = ", ".join(v for v in (exp.location, dates) if v)
            story.append(p(head + (f" ({meta})" if meta else ""), role))
            for item in exp.bullets:
                story.append(Paragraph(escape(item), bullet, bulletText="•"))
    if profile.skills:
        story.append(p("Skills", heading))
        story.append(p(", ".join(s.name for s in profile.skills), body))
    if profile.education:
        story.append(p("Education", heading))
        for edu in profile.education:
            years = " - ".join(str(y) for y in (edu.start_year, edu.end_year) if y)
            parts = [v for v in (edu.degree, edu.field) if v]
            text = ", ".join([*parts, edu.institution]) + (f" ({years})" if years else "")
            story.append(p(text, body))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=title or (contact.full_name or "Resume"),
        author=contact.full_name or "",
    )
    doc.build(story)
    return buffer.getvalue()
