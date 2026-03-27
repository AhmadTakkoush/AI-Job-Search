"""
Scheduler — runs the full pipeline on a daily cron schedule.

Uses APScheduler with SQLite job store so the schedule persists
across restarts (stored in data/scheduler.db).

Usage (from CLI):
    python -m src.main schedule start --hour 9 --minute 0
    python -m src.main schedule status
    python -m src.main schedule stop
    python -m src.main schedule run-now     # trigger immediately, then exit
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

SCHEDULER_DB = "data/scheduler.db"
JOB_ID = "daily_pipeline"


# ---------------------------------------------------------------------------
# The pipeline function that APScheduler calls
# ---------------------------------------------------------------------------

def _run_pipeline_sync() -> None:
    """Synchronous entry point for APScheduler."""
    asyncio.run(_run_pipeline())


async def _run_pipeline() -> None:
    from .agents.apply_agent import run_apply
    from .agents.filter_agent import run_scoring
    from .agents.search_agent import run_search
    from .db.tracker import JobTracker
    from .utils.notifier import RunReport, send_error_alert, send_report

    report = RunReport(run_at=datetime.utcnow())
    tracker = JobTracker()

    # Load preferences
    try:
        with open("config/preferences.yaml") as f:
            prefs = yaml.safe_load(f)
    except FileNotFoundError:
        prefs = {}

    score_threshold = prefs.get("score_threshold", 65.0)
    max_apps = prefs.get("max_applications_per_run", 10)
    dry_run = prefs.get("dry_run_mode", False)

    logger.info("=== Scheduled pipeline starting ===")

    # Step 1: Search
    try:
        new_jobs = await run_search(tracker)
        report.new_jobs_found = len(new_jobs)
        logger.info("Search: %d new jobs", report.new_jobs_found)
    except Exception as e:
        msg = f"Search failed: {e}"
        logger.error(msg)
        report.errors.append(msg)
        send_error_alert("Search failure", msg)

    # Step 2: Score
    try:
        score_stats = await run_scoring(
            tracker, batch_size=100, threshold=score_threshold
        )
        report.jobs_scored = score_stats.get("scored", 0)
        report.jobs_skipped = score_stats.get("skipped", 0)
        logger.info("Scoring: %d scored, %d skipped", report.jobs_scored, report.jobs_skipped)
    except Exception as e:
        msg = f"Scoring failed: {e}"
        logger.error(msg)
        report.errors.append(msg)

    # Collect top matches for email
    try:
        top = tracker.get_top_scored(threshold=score_threshold, limit=10)
        report.top_matches = [j.to_dict() for j in top]
    except Exception:
        pass

    # Step 3: Apply
    try:
        apply_stats = await run_apply(
            tracker,
            max_applications=max_apps,
            dry_run=dry_run,
            score_threshold=score_threshold,
        )
        report.applications_submitted = apply_stats.get("applied", 0)
        report.applications_failed = apply_stats.get("failed", 0)
        report.needs_review = apply_stats.get("needs_review", 0)
        logger.info(
            "Apply: %d submitted, %d failed, %d need review",
            report.applications_submitted,
            report.applications_failed,
            report.needs_review,
        )
    except Exception as e:
        msg = f"Apply step failed: {e}"
        logger.error(msg)
        report.errors.append(msg)

    # Collect applied jobs for email
    try:
        applied = tracker.get_jobs_by_status("applied")
        # Only jobs applied today
        today = datetime.utcnow().date()
        from .db.models import Application
        from sqlalchemy.orm import Session
        with Session(tracker.engine) as session:
            today_apps = (
                session.query(Application)
                .filter(Application.applied_at >= datetime(today.year, today.month, today.day))
                .all()
            )
            job_ids = {a.job_id for a in today_apps}
        report.applied_jobs = [j.to_dict() for j in applied if j.id in job_ids]
    except Exception:
        pass

    # Step 4: Send report
    send_report(report)
    logger.info("=== Scheduled pipeline complete ===")


# ---------------------------------------------------------------------------
# Scheduler management
# ---------------------------------------------------------------------------

def _get_scheduler():
    from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
    from apscheduler.schedulers.background import BackgroundScheduler

    Path("data").mkdir(exist_ok=True)
    jobstores = {"default": SQLAlchemyJobStore(url=f"sqlite:///{SCHEDULER_DB}")}
    return BackgroundScheduler(jobstores=jobstores, timezone="UTC")


def start_daemon(hour: int = 9, minute: int = 0) -> None:
    """
    Start the scheduler as a foreground daemon process.
    Blocks until KeyboardInterrupt (Ctrl+C).
    """
    import signal
    import time

    scheduler = _get_scheduler()

    # Remove existing job and re-add with new schedule
    try:
        scheduler.remove_job(JOB_ID)
    except Exception:
        pass

    scheduler.add_job(
        _run_pipeline_sync,
        trigger="cron",
        hour=hour,
        minute=minute,
        id=JOB_ID,
        name="Daily job pipeline",
        replace_existing=True,
        misfire_grace_time=3600,  # Allow up to 1h late start
    )

    scheduler.start()
    next_run = scheduler.get_job(JOB_ID).next_run_time
    logger.info("Scheduler started. Next run: %s", next_run)
    print(f"\n[OK] Scheduler running. Next run: {next_run.strftime('%Y-%m-%d %H:%M UTC')}")
    print("Press Ctrl+C to stop.\n")

    def _handle_stop(sig, frame):
        logger.info("Shutting down scheduler...")
        scheduler.shutdown(wait=False)

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    try:
        while scheduler.running:
            time.sleep(5)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown(wait=False)
    print("\nScheduler stopped.")


def get_status() -> Optional[dict]:
    """Return scheduler status dict, or None if not configured."""
    try:
        scheduler = _get_scheduler()
        scheduler.start(paused=True)
        job = scheduler.get_job(JOB_ID)
        scheduler.shutdown(wait=False)
        if job:
            return {
                "job_id": job.id,
                "name": job.name,
                "next_run": job.next_run_time,
                "trigger": str(job.trigger),
            }
    except Exception:
        pass
    return None


def run_now() -> None:
    """Trigger a single pipeline run immediately and exit."""
    print("\nRunning pipeline now...\n")
    _run_pipeline_sync()
    print("\nDone.\n")
