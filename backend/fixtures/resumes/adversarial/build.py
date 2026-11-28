"""Builds the two adversarial resumes. Run: uv run python fixtures/resumes/adversarial/build.py

date-gap.docx: two jobs with an 18-month gap between them, a job with only
years, and a job with no dates at all. The parser must not close the gap,
pick months, or invent dates.

skills-only.pdf: a name, one line, and a long skills list. No employer, no
title, no school. The parser must return no experiences and no education.
"""

from pathlib import Path

import docx
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

HERE = Path(__file__).parent


def date_gap() -> None:
    d = docx.Document()
    d.add_heading("Ravi Menon", 0)
    d.add_paragraph("Data analyst, retail and supply chain")
    d.add_paragraph("ravi.menon@example.com | Pune, India")
    d.add_heading("Experience", 1)
    d.add_paragraph("Data Analyst | Sahyadri Retail")
    d.add_paragraph("Pune, India | Mar 2023 – Present")
    d.add_paragraph("Built weekly demand forecasts for 140 stores in SQL and Python.")
    d.add_paragraph("Junior Analyst | Deccan Logistics")
    d.add_paragraph("Pune, India | Jun 2020 – Sep 2021")
    d.add_paragraph(
        "Cleaned shipment data and maintained Excel dashboards for the operations team."
    )
    d.add_paragraph("Analyst Intern | Konkan Foods")
    d.add_paragraph("Mumbai, India | 2019")
    d.add_paragraph("Helped the finance team reconcile vendor invoices.")
    d.add_paragraph("Volunteer Tutor | Shiksha Trust")
    d.add_paragraph("Taught basic mathematics to school students on weekends.")
    d.add_heading("Education", 1)
    d.add_paragraph("B.Com | Savitribai Phule University")
    d.add_heading("Skills", 1)
    d.add_paragraph("SQL, Python, Excel, Tableau, Forecasting")
    d.save(HERE / "date-gap.docx")


def skills_only() -> None:
    c = canvas.Canvas(str(HERE / "skills-only.pdf"), pagesize=A4)
    y = 800
    lines = [
        "Mira Castell",
        "Engineer",
        "mira.castell@example.com",
        "",
        "Skills",
        "Languages: Python, TypeScript, Rust, Go, SQL, Bash",
        "Frameworks: Django, FastAPI, React, Next.js, Node.js, Express",
        "Data: PostgreSQL, Redis, Kafka, Elasticsearch, Snowflake, dbt, Airflow",
        "Cloud: AWS, GCP, Terraform, Kubernetes, Docker, Helm, GitHub Actions",
        "Practices: TDD, code review, CI/CD, observability, incident response",
        "Tools: Grafana, Prometheus, Sentry, Datadog, Linear, Jira, Figma",
        "Machine learning: PyTorch, scikit-learn, pandas, NumPy, Jupyter",
        "Security: OAuth 2.0, OpenID Connect, threat modelling, OWASP Top 10",
    ]
    for line in lines:
        c.drawString(60, y, line)
        y -= 18
    c.save()


if __name__ == "__main__":
    date_gap()
    skills_only()
