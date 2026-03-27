"""
Cover Letter Agent

Generates a tailored, human-quality cover letter for a specific job using Claude.
Saves the result as a .txt file and returns the path.

The letter:
- Opens with a specific hook tied to the company/role
- Highlights 2-3 most relevant skills/experiences from the resume
- Closes with a clear call to action
- Is concise (3-4 short paragraphs, ~250 words)
- Never uses generic filler phrases ("I am writing to express my interest...")
"""

from __future__ import annotations

import logging
import os
import re
import textwrap
from datetime import date
from pathlib import Path
from typing import Optional

import openai
import yaml
from dotenv import load_dotenv

from ..db.models import Job

load_dotenv()
logger = logging.getLogger(__name__)

MODEL = "arcee-ai/trinity-large-preview:free"  # Free via OpenRouter — strong creative writing for cover letters
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OUTPUT_DIR = Path("output/cover_letters")


def _load_resume() -> dict:
    with open("data/resume_master.yaml") as f:
        return yaml.safe_load(f)


COVER_LETTER_PROMPT = """\
Write a tailored cover letter for the job below. You are writing AS the candidate.

## Candidate
Name: {name}
Email: {email}
Location: {location} (available fully remote)

Experience:
{experience}

Key Skills: {skills}

Education: {education}

## Job
Title: {title}
Company: {company}
Description:
{description}

## Instructions
- DO NOT start with "I am writing to express my interest" or any generic opener
- Open with a specific, compelling sentence that shows you understand the company or role
- 3-4 short paragraphs, ~250 words total
- Highlight the 2-3 skills/experiences most relevant to THIS specific job
- Mention one concrete achievement or project where possible
- Close with a confident, specific call to action (not "I look forward to hearing from you")
- Tone: professional but direct — like a senior engineer, not an eager intern
- Do NOT include date, address headers, or signature block — just the letter body

Return only the letter text, nothing else.
"""


async def generate_cover_letter(
    job: Job,
    client: openai.AsyncOpenAI,
) -> Optional[str]:
    """Generate and return cover letter text for a job."""
    resume = _load_resume()

    contact = resume.get("contact_info", {})
    skills_raw = resume.get("technical_skills", {})
    all_skills = []
    for group in skills_raw.values():
        all_skills.extend(group)

    exp_lines = []
    for exp in resume.get("experience_pool", []):
        bullets = "\n    ".join(f"- {b}" for b in exp.get("bullets", []))
        exp_lines.append(f"  {exp['role']} @ {exp['company']} ({exp['dates']})\n    {bullets}")

    edu_lines = []
    for edu in resume.get("education", []):
        edu_lines.append(f"  {edu['degree']} — {edu['school']}")

    desc = (job.description or "")[:4000]

    prompt = COVER_LETTER_PROMPT.format(
        name=contact.get("name", "Ahmad K. Takkoush"),
        email=contact.get("email", ""),
        location=contact.get("location", "Beirut, Lebanon"),
        experience="\n".join(exp_lines),
        skills=", ".join(all_skills),
        education="\n".join(edu_lines),
        title=job.title,
        company=job.company or "the company",
        description=desc or "(no description available)",
    )

    try:
        response = await client.chat.completions.create(
            model=MODEL,
            max_tokens=700,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error("Cover letter generation failed for %s: %s", job.id, e)
        return None


def _safe_filename(s: str, max_len: int = 40) -> str:
    return re.sub(r"[^\w\-]", "_", s)[:max_len]


async def generate_and_save(job: Job) -> Optional[Path]:
    """
    Generate a cover letter for `job`, save it to disk, and return the path.
    Returns None if generation failed.
    """
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set in .env")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    async with openai.AsyncOpenAI(api_key=api_key, base_url=OPENROUTER_BASE_URL) as client:
        text = await generate_cover_letter(job, client)

    if not text:
        return None

    company_slug = _safe_filename(job.company or "company")
    title_slug = _safe_filename(job.title or "role")
    filename = f"{company_slug}_{title_slug}.txt"
    path = OUTPUT_DIR / filename

    path.write_text(text, encoding="utf-8")
    logger.info("Cover letter saved: %s", path)
    return path


async def batch_generate(jobs: list[Job]) -> dict[str, Path]:
    """
    Generate cover letters for a list of jobs.
    Returns mapping of job.id -> saved path.
    """
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set in .env")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results: dict[str, Path] = {}

    async with openai.AsyncOpenAI(api_key=api_key, base_url=OPENROUTER_BASE_URL) as client:
        for i, job in enumerate(jobs, 1):
            logger.info("[%d/%d] Generating cover letter for %s @ %s...",
                        i, len(jobs), job.title, job.company)
            text = await generate_cover_letter(job, client)
            if not text:
                continue

            company_slug = _safe_filename(job.company or "company")
            title_slug = _safe_filename(job.title or "role")
            filename = f"{company_slug}_{title_slug}.txt"
            path = OUTPUT_DIR / filename
            path.write_text(text, encoding="utf-8")
            results[job.id] = path

    logger.info("Cover letters generated: %d / %d", len(results), len(jobs))
    return results
