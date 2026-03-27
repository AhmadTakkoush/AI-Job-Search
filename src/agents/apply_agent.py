"""
Apply Agent

Orchestrates the full application flow for a list of jobs:
  1. Resolve which applicator to use (Greenhouse / Lever / Generic)
  2. Generate a tailored cover letter via Claude
  3. Ensure resume PDF exists
  4. Submit the application
  5. Log result to DB

Supports dry_run mode — logs what WOULD happen without submitting.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

import yaml

from ..agents.cover_letter_agent import generate_and_save
from ..applicators.base_applicator import ATSType, ApplicationResult, detect_ats
from ..applicators.generic_form import GenericFormApplicator
from ..applicators.greenhouse import GreenhouseApplicator
from ..applicators.lever import LeverApplicator
from ..db.models import Job
from ..db.tracker import JobTracker
from ..resume.builder import build_html_only

logger = logging.getLogger(__name__)

RESUME_PDF = Path("output/resumes/ahmad_takkoush_resume.pdf")
RESUME_HTML = Path("output/resumes/ahmad_takkoush_resume.html")


def _ensure_resume() -> Path:
    """Return path to resume file, generating it if needed."""
    if RESUME_PDF.exists():
        return RESUME_PDF
    # Try PDF first, fall back to HTML
    try:
        from ..resume.builder import build_pdf
        return build_pdf()
    except ImportError:
        return build_html_only()


def _pick_applicator(job: Job, resume_path: Path, cover_letter_path: Optional[Path]):
    """Return the correct applicator instance based on the job URL."""
    ats = detect_ats(job.url)
    kwargs = dict(resume_path=resume_path, cover_letter_path=cover_letter_path)

    if ats == ATSType.GREENHOUSE:
        return GreenhouseApplicator(**kwargs)
    elif ats == ATSType.LEVER:
        return LeverApplicator(**kwargs)
    else:
        # Workday, Ashby, SmartRecruiters, unknown → browser automation
        return GenericFormApplicator(**kwargs)


async def apply_to_job(
    job: Job,
    tracker: JobTracker,
    resume_path: Path,
    dry_run: bool = False,
) -> ApplicationResult:
    """Apply to a single job. Returns ApplicationResult."""
    ats = detect_ats(job.url)
    logger.info(
        "Applying to: %s @ %s  [ATS=%s  score=%.0f]",
        job.title, job.company or "?", ats.value, job.score or 0,
    )

    # Generate cover letter
    cover_path: Optional[Path] = None
    try:
        cover_path = await generate_and_save(job)
    except Exception as e:
        logger.warning("Cover letter generation failed: %s", e)

    if dry_run:
        result = ApplicationResult(
            success=True,
            ats_type=ats.value,
            notes=f"DRY RUN — would apply via {ats.value}. Cover letter: {cover_path}",
        )
        logger.info("[DRY RUN] %s @ %s → %s", job.title, job.company, ats.value)
        # Mark as dry-run applied so it isn't re-processed on every run
        tracker.update_job_status(job.id, "dry_run_applied")
        return result

    applicator = _pick_applicator(job, resume_path, cover_path)
    result = await applicator.apply(job)

    # Persist result to DB
    status = "applied" if result.success else "failed"
    tracker.update_job_status(job.id, status)
    if result.success:
        tracker.log_application(
            job_id=job.id,
            ats_type=result.ats_type,
            cover_letter_path=str(cover_path) if cover_path else None,
            resume_path=str(resume_path),
            notes=result.notes,
        )

    return result


async def run_apply(
    tracker: JobTracker,
    max_applications: Optional[int] = None,
    dry_run: bool = False,
    score_threshold: float = 65.0,
) -> dict:
    """
    Apply to top-scored jobs that haven't been applied to yet.
    Returns summary stats.
    """
    # Load max from preferences if not overridden
    if max_applications is None:
        try:
            with open("config/preferences.yaml") as f:
                prefs = yaml.safe_load(f)
            max_applications = prefs.get("max_applications_per_run", 10)
            score_threshold = prefs.get("score_threshold", score_threshold)
        except FileNotFoundError:
            max_applications = 10

    # Fail fast: verify Playwright is installed before generating any cover letters
    if not dry_run:
        try:
            from playwright.async_api import async_playwright  # noqa: F401
        except ImportError:
            logger.error(
                "Playwright not installed — aborting apply run. "
                "Run: playwright install chrome"
            )
            return {"applied": 0, "failed": 0, "needs_review": 0, "dry_run": dry_run,
                    "error": "Playwright not installed"}

    jobs = tracker.get_top_scored(threshold=score_threshold, limit=max_applications)
    if not jobs:
        logger.info("No scored jobs ready to apply to.")
        return {"applied": 0, "failed": 0, "dry_run": dry_run}

    logger.info(
        "%s Applying to %d job(s) (threshold=%.0f, dry_run=%s)...",
        "[DRY RUN]" if dry_run else "", len(jobs), score_threshold, dry_run,
    )

    resume_path = _ensure_resume()
    stats = {"applied": 0, "failed": 0, "needs_review": 0, "dry_run": dry_run}

    for i, job in enumerate(jobs, 1):
        logger.info("[%d/%d] %s @ %s (score=%.0f)",
                    i, len(jobs), job.title, job.company or "?", job.score or 0)
        result = await apply_to_job(job, tracker, resume_path, dry_run=dry_run)

        if result.success:
            stats["applied"] += 1
        elif result.notes and "needs_review" in result.notes:
            stats["needs_review"] += 1
        else:
            stats["failed"] += 1

        logger.info(
            "  -> %s: %s",
            "OK" if result.success else "FAIL",
            result.notes[:120] if result.notes else "",
        )

        # Small delay between applications
        if not dry_run and i < len(jobs):
            await asyncio.sleep(3)

    logger.info(
        "Apply run done — applied=%d  needs_review=%d  failed=%d",
        stats["applied"], stats["needs_review"], stats["failed"],
    )
    return stats
