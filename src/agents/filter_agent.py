"""
Filter / Scoring Agent

Scores each unscored job in the DB against Ahmad's resume and preferences
using Claude. Produces a score 0–100 + a short reasoning string.

Scoring criteria:
  - Skill match (React, Node, Python, AEM, AI/ML, Blockchain)
  - Seniority fit (mid / senior)
  - Remote-worldwide eligibility (no sponsorship / location restrictions)
  - Role relevance to target_roles in preferences.yaml
  - Salary vs minimum threshold (if data available)
"""

from __future__ import annotations

import json
import logging
import os
import textwrap
from typing import Optional

import openai
import yaml
from dotenv import load_dotenv

from ..db.models import Job
from ..db.tracker import JobTracker

load_dotenv()
logger = logging.getLogger(__name__)

MODEL = "nvidia/nemotron-3-super-120b-a12b:free"  # Free via OpenRouter — strong reasoning for bulk scoring
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MAX_DESC_CHARS = 3000                  # Truncate long descriptions


def _load_resume() -> dict:
    with open("data/resume_master.yaml") as f:
        return yaml.safe_load(f)


def _load_preferences() -> dict:
    with open("config/preferences.yaml") as f:
        return yaml.safe_load(f)


def _build_resume_summary(resume: dict) -> str:
    """Condense the resume YAML into a compact prompt-friendly string."""
    contact = resume.get("contact_info", {})
    skills = resume.get("technical_skills", {})
    all_skills = []
    for group in skills.values():
        all_skills.extend(group)

    exp_lines = []
    for exp in resume.get("experience_pool", []):
        bullets = " | ".join(exp.get("bullets", [])[:2])
        exp_lines.append(f"  - {exp['role']} @ {exp['company']} ({exp['dates']}): {bullets}")

    edu_lines = []
    for edu in resume.get("education", []):
        edu_lines.append(f"  - {edu['degree']} — {edu['school']}")

    return textwrap.dedent(f"""
        Candidate: {contact.get('name')}
        Location: {contact.get('location')}
        Work Authorization: {', '.join(contact.get('work_authorization', []))}

        Skills: {', '.join(all_skills)}

        Experience:
        {chr(10).join(exp_lines)}

        Education:
        {chr(10).join(edu_lines)}
    """).strip()


SCORE_PROMPT = """\
You are a senior technical recruiter evaluating job fit.

## Candidate Profile
{resume_summary}

## Job Posting
Title: {title}
Company: {company}
Location/Remote: {location}
Tags: {tags}

Description (truncated):
{description}

## Task
Score this job for the candidate on a scale of 0–100.

Consider:
1. Skill overlap (React, Node.js, Python, AEM, AI/ML, Blockchain, TypeScript, SEO)
2. Role relevance to these target roles: {target_roles}
3. Seniority fit (mid / senior preferred)
4. Remote eligibility — candidate is Lebanese, needs FULLY REMOTE worldwide with NO sponsorship requirement
5. Salary fit if mentioned (min {salary_min} USD/year)

Deduct heavily if:
- Job requires US/EU work authorization or onsite presence
- Role is completely unrelated to the candidate's background
- Seniority is intern / junior only

Return ONLY a JSON object, no explanation:
{{"score": <0-100>, "reason": "<one sentence>", "matched_skills": ["skill1", "skill2"]}}
"""


async def score_job(
    job: Job,
    client: openai.AsyncOpenAI,
    resume_summary: str,
    preferences: dict,
) -> Optional[tuple[float, str]]:
    """Returns (score, reason) or None on failure."""
    desc = (job.description or "")[:MAX_DESC_CHARS]
    tags = ", ".join(job.get_tags()) if hasattr(job, "get_tags") else ""
    target_roles = ", ".join(preferences.get("target_roles", []))
    salary_min = preferences.get("salary", {}).get("min_usd_annual", 0)

    prompt = SCORE_PROMPT.format(
        resume_summary=resume_summary,
        title=job.title,
        company=job.company or "Unknown",
        location=job.location or "Remote",
        tags=tags,
        description=desc or "(no description provided)",
        target_roles=target_roles,
        salary_min=f"{salary_min:,}",
    )

    try:
        response = await client.chat.completions.create(
            model=MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.choices[0].message.content.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        data = json.loads(raw)
        score = float(data["score"])
        reason = data.get("reason", "")
        return score, reason
    except Exception as e:
        logger.warning("Score failed for %s: %s", job.id, e)
        return None


async def run_scoring(
    tracker: JobTracker,
    batch_size: int = 50,
    threshold: float = 65.0,
) -> dict:
    """
    Score all unscored jobs. Returns summary stats.
    Jobs below threshold are marked 'skipped'; above → 'scored'.
    """
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set in .env")

    jobs = tracker.get_jobs_by_status("found")
    if not jobs:
        logger.info("No unscored jobs to process.")
        return {"scored": 0, "skipped": 0, "errors": 0}

    logger.info("Scoring %d jobs (batch_size=%d)...", len(jobs), batch_size)

    resume = _load_resume()
    prefs = _load_preferences()
    resume_summary = _build_resume_summary(resume)

    stats = {"scored": 0, "skipped": 0, "errors": 0}

    client = openai.AsyncOpenAI(api_key=api_key, base_url=OPENROUTER_BASE_URL)
    async with client:
        for i, job in enumerate(jobs[:batch_size], 1):
            result = await score_job(job, client, resume_summary, prefs)
            if result is None:
                stats["errors"] += 1
                continue

            score, reason = result
            tracker.update_job_score(job.id, score)

            if score < threshold:
                tracker.update_job_status(job.id, "skipped")
                stats["skipped"] += 1
            else:
                stats["scored"] += 1

            logger.info(
                "[%d/%d] %s @ %s → %.0f%s",
                i, min(len(jobs), batch_size),
                job.title, job.company or "?", score,
                f" ({reason})" if reason else "",
            )

    logger.info(
        "Scoring done — scored=%d  skipped=%d  errors=%d",
        stats["scored"], stats["skipped"], stats["errors"],
    )
    return stats
