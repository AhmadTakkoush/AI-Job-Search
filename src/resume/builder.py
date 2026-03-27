"""
Resume Builder

Renders resume_master.yaml → styled HTML (via Jinja2) → PDF (via weasyprint).
Output: output/resumes/ahmad_takkoush_resume.pdf
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path("src/resume/templates")
OUTPUT_DIR = Path("output/resumes")
OUTPUT_FILE = OUTPUT_DIR / "ahmad_takkoush_resume.pdf"
HTML_DEBUG_FILE = OUTPUT_DIR / "ahmad_takkoush_resume.html"


def _load_resume() -> dict:
    with open("data/resume_master.yaml") as f:
        return yaml.safe_load(f)


def render_html(resume: dict) -> str:
    """Render the resume YAML to an HTML string."""
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    template = env.get_template("resume.html.j2")
    return template.render(
        contact=resume["contact_info"],
        summary=resume["professional_summary"],
        skills=resume["technical_skills"],
        experience=resume["experience_pool"],
        education=resume["education"],
    )


def build_pdf(output_path: Path = OUTPUT_FILE) -> Path:
    """
    Render resume_master.yaml to a PDF.
    Returns the path to the generated PDF.
    Raises ImportError if weasyprint is not installed.
    """
    try:
        from weasyprint import HTML
    except ImportError:
        raise ImportError(
            "weasyprint is required for PDF generation.\n"
            "Install it: pip install weasyprint"
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    resume = _load_resume()
    html_str = render_html(resume)

    # Save debug HTML alongside PDF
    HTML_DEBUG_FILE.write_text(html_str, encoding="utf-8")

    HTML(string=html_str, base_url=str(TEMPLATE_DIR)).write_pdf(str(output_path))
    logger.info("Resume PDF written to: %s", output_path)
    return output_path


def build_html_only(output_path: Path = HTML_DEBUG_FILE) -> Path:
    """
    Render to HTML only (no weasyprint needed).
    Useful for previewing in a browser before installing weasyprint.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    resume = _load_resume()
    html_str = render_html(resume)
    output_path.write_text(html_str, encoding="utf-8")
    logger.info("Resume HTML written to: %s", output_path)
    return output_path


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        path = build_pdf()
        print(f"PDF saved: {path}")
    except ImportError as e:
        path = build_html_only()
        print(f"weasyprint not available — HTML saved instead: {path}")
        print(f"  ({e})")
