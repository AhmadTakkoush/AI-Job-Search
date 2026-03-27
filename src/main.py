#!/usr/bin/env python3
"""
Job Agent CLI

Commands:
  search          Fetch new jobs from all enabled boards
  score           Score unscored jobs with Claude AI
  review          List top-scored jobs ready for application
  cover-letter    Generate a cover letter for a specific job ID
  build-resume    Render resume_master.yaml to HTML/PDF
  apply           Apply to top-scored jobs (--dry-run to preview first)
  pipeline        Full run: search -> score -> apply [--notify]
  schedule        Manage the daily automation daemon
  run-now         Trigger a full pipeline run immediately
  notify-test     Send a test email to verify SMTP config
  stats           Show database statistics
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s -- %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

def cmd_search(tracker) -> None:
    from .agents.search_agent import run_search
    jobs = asyncio.run(run_search(tracker))
    if jobs:
        print(f"\n[OK] {len(jobs)} new job(s) saved to database.\n")
        for j in jobs[:10]:
            salary = ""
            if j.salary_min:
                salary = f"  ${j.salary_min:,}-${j.salary_max:,}" if j.salary_max else f"  ${j.salary_min:,}+"
            print(f"  [{j.source}] {j.title} @ {j.company}{salary}")
            print(f"         {j.url}")
        if len(jobs) > 10:
            print(f"  ... and {len(jobs) - 10} more.")
    else:
        print("\nNo new jobs found (all already in database).\n")


def cmd_score(tracker, batch_size: int) -> None:
    from .agents.filter_agent import run_scoring
    import yaml
    try:
        with open("config/preferences.yaml") as f:
            prefs = yaml.safe_load(f)
        threshold = prefs.get("score_threshold", 65.0)
    except FileNotFoundError:
        threshold = 65.0

    print(f"\nScoring up to {batch_size} jobs (threshold={threshold})...\n")
    stats = asyncio.run(run_scoring(tracker, batch_size=batch_size, threshold=threshold))
    print(
        f"\n[OK] Scoring complete:\n"
        f"  Scored (above threshold) : {stats['scored']}\n"
        f"  Skipped (below threshold): {stats['skipped']}\n"
        f"  Errors                   : {stats['errors']}\n"
    )


def cmd_review(tracker, show_all: bool = False, threshold: float = 65.0) -> None:
    if show_all:
        jobs = tracker.get_jobs_by_status("found")
        header = f"All Found Jobs ({len(jobs)})"
    else:
        jobs = tracker.get_top_scored(threshold=threshold)
        header = f"Top Scored Jobs (score >= {threshold:.0f})  --  {len(jobs)} results"

    print(f"\n=== {header} ===\n")
    if not jobs:
        print("  No jobs to display.\n")
        return

    for j in jobs:
        score_str = f"  [score={j.score:.0f}]" if j.score is not None else ""
        tags = ", ".join(j.get_tags()[:5])
        print(f"  ID: {j.id}")
        print(f"  {j.title} @ {j.company}{score_str}")
        print(f"  URL   : {j.url}")
        if tags:
            print(f"  Tags  : {tags}")
        print()


def cmd_cover_letter(job_id: str) -> None:
    from .db.models import Job
    from .agents.cover_letter_agent import generate_and_save
    from .db.tracker import JobTracker
    from sqlalchemy.orm import Session

    tracker = JobTracker()
    with Session(tracker.engine) as session:
        job = session.get(Job, job_id)
        if not job:
            print(f"\n[ERROR] Job ID not found: {job_id}\n")
            sys.exit(1)
        session.expunge(job)

    print(f"\nGenerating cover letter for: {job.title} @ {job.company}...\n")
    path = asyncio.run(generate_and_save(job))
    if path:
        print(f"[OK] Saved to: {path}\n")
        print("-" * 60)
        print(path.read_text(encoding="utf-8"))
        print("-" * 60)
    else:
        print("[ERROR] Cover letter generation failed.\n")


def cmd_apply(tracker, max_apps: int, dry_run: bool, threshold: float, yes: bool,
              notify: bool = False) -> dict:
    from .agents.apply_agent import run_apply

    jobs = tracker.get_top_scored(threshold=threshold, limit=max_apps)
    if not jobs:
        print(f"\nNo scored jobs above threshold {threshold:.0f}. Run 'score' first.\n")
        return {}

    print(f"\n{'[DRY RUN] ' if dry_run else ''}About to apply to {len(jobs)} job(s):\n")
    for j in jobs:
        from .applicators.base_applicator import detect_ats
        ats = detect_ats(j.url)
        print(f"  [{ats.value:>14}]  score={j.score:.0f}  {j.title} @ {j.company}")
        print(f"                   {j.url}")
    print()

    if not dry_run and not yes:
        confirm = input("Submit these applications? [y/N] ").strip().lower()
        if confirm != "y":
            print("Aborted.\n")
            return {}

    stats = asyncio.run(
        run_apply(tracker, max_applications=max_apps, dry_run=dry_run, score_threshold=threshold)
    )
    tag = "[DRY RUN] " if dry_run else ""
    print(
        f"\n{tag}Apply run complete:\n"
        f"  Applied         : {stats['applied']}\n"
        f"  Needs review    : {stats.get('needs_review', 0)}\n"
        f"  Failed          : {stats['failed']}\n"
    )

    if notify and not dry_run:
        _send_quick_report(tracker, stats)

    return stats


def cmd_build_resume() -> None:
    from .resume.builder import build_pdf, build_html_only
    print("\nBuilding resume...\n")
    try:
        path = build_pdf()
        print(f"[OK] PDF saved: {path}\n")
    except ImportError as e:
        path = build_html_only()
        print(f"[OK] HTML saved (weasyprint not installed): {path}")
        print(f"     Open in browser to preview. Install weasyprint for PDF.\n")


def cmd_pipeline(tracker, batch_size: int, dry_run: bool, yes: bool,
                 notify: bool = False) -> None:
    """Full run: search -> score -> apply."""
    print("\n[PIPELINE] Step 1/3: Searching for new jobs...\n")
    cmd_search(tracker)

    print("\n[PIPELINE] Step 2/3: Scoring jobs with Claude AI...\n")
    cmd_score(tracker, batch_size)

    print("\n[PIPELINE] Step 3/3: Applying to top matches...\n")
    cmd_apply(tracker, max_apps=batch_size, dry_run=dry_run,
              threshold=65.0, yes=yes, notify=notify)


def cmd_schedule(action: str, hour: int, minute: int) -> None:
    from .scheduler import start_daemon, get_status

    if action == "start":
        print(f"\nStarting scheduler (daily at {hour:02d}:{minute:02d} UTC)...\n")
        start_daemon(hour=hour, minute=minute)

    elif action == "status":
        info = get_status()
        if info:
            next_run = info["next_run"]
            next_str = next_run.strftime("%Y-%m-%d %H:%M UTC") if next_run else "unknown"
            print(f"\nScheduler job: {info['name']}")
            print(f"Trigger      : {info['trigger']}")
            print(f"Next run     : {next_str}\n")
        else:
            print("\nNo scheduled job configured yet. Run: schedule start\n")

    elif action == "stop":
        print("\nTo stop the scheduler, press Ctrl+C in the terminal running it.\n")


def cmd_run_now() -> None:
    from .scheduler import run_now
    run_now()


def cmd_notify_test() -> None:
    from .utils.notifier import RunReport, send_report
    from datetime import datetime
    print("\nSending test email...\n")
    report = RunReport(
        run_at=datetime.utcnow(),
        new_jobs_found=42,
        jobs_scored=15,
        applications_submitted=3,
        top_matches=[
            {"title": "Senior AI Engineer", "company": "Acme Corp",
             "score": 92, "url": "https://example.com"},
            {"title": "Full Stack Developer", "company": "Beta Ltd",
             "score": 88, "url": "https://example.com"},
        ],
        applied_jobs=[
            {"title": "Senior AI Engineer", "company": "Acme Corp",
             "ats_type": "greenhouse", "url": "https://example.com"},
        ],
    )
    ok = send_report(report)
    if ok:
        import os
        print(f"[OK] Test email sent to {os.getenv('NOTIFY_EMAIL')}\n")
    else:
        print("[ERROR] Failed — check SMTP settings in .env\n")


def cmd_stats(tracker) -> None:
    stats = tracker.get_stats()
    print("\n=== Job Agent Stats ===\n")
    print(f"  Total jobs discovered : {stats['jobs']['total']}")
    for status, count in sorted(stats["jobs"]["by_status"].items()):
        print(f"    {status:<14} {count}")
    print(f"\n  Total applications    : {stats['applications']['total']}")
    for status, count in sorted(stats["applications"]["by_status"].items()):
        print(f"    {status:<14} {count}")
    print()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _send_quick_report(tracker, apply_stats: dict) -> None:
    """Send a minimal post-apply email report."""
    from .utils.notifier import RunReport, send_report
    from datetime import datetime
    report = RunReport(
        run_at=datetime.utcnow(),
        applications_submitted=apply_stats.get("applied", 0),
        applications_failed=apply_stats.get("failed", 0),
        needs_review=apply_stats.get("needs_review", 0),
    )
    try:
        top = tracker.get_top_scored(limit=5)
        report.top_matches = [j.to_dict() for j in top]
    except Exception:
        pass
    send_report(report)


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="job-agent", description="Automated remote job search agent")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("search", help="Fetch new jobs from all enabled boards")

    score_p = sub.add_parser("score", help="Score unscored jobs with Claude AI")
    score_p.add_argument("--batch", type=int, default=50, metavar="N",
                         help="Max jobs to score per run (default: 50)")

    review_p = sub.add_parser("review", help="List top-scored jobs")
    review_p.add_argument("--all", action="store_true", help="Show all found jobs")
    review_p.add_argument("--threshold", type=float, default=65.0,
                          help="Minimum score to display (default: 65)")

    cl_p = sub.add_parser("cover-letter", help="Generate cover letter for a job")
    cl_p.add_argument("job_id", help="Job ID (shown in 'review')")

    sub.add_parser("build-resume", help="Render resume to HTML/PDF")

    apply_p = sub.add_parser("apply", help="Apply to top-scored jobs")
    apply_p.add_argument("--max", type=int, default=10, metavar="N",
                         help="Max applications per run (default: 10)")
    apply_p.add_argument("--threshold", type=float, default=65.0,
                         help="Minimum score required (default: 65)")
    apply_p.add_argument("--dry-run", action="store_true",
                         help="Preview without submitting")
    apply_p.add_argument("-y", "--yes", action="store_true",
                         help="Skip confirmation prompt")
    apply_p.add_argument("--notify", action="store_true",
                         help="Send email report after applying")

    pipe_p = sub.add_parser("pipeline", help="Full run: search -> score -> apply")
    pipe_p.add_argument("--batch", type=int, default=50, metavar="N")
    pipe_p.add_argument("--dry-run", action="store_true")
    pipe_p.add_argument("-y", "--yes", action="store_true")
    pipe_p.add_argument("--notify", action="store_true",
                        help="Send email report when done")

    sched_p = sub.add_parser("schedule", help="Manage the daily automation daemon")
    sched_p.add_argument("action", choices=["start", "status", "stop"],
                         help="start | status | stop")
    sched_p.add_argument("--hour", type=int, default=9,
                         help="UTC hour to run daily (default: 9)")
    sched_p.add_argument("--minute", type=int, default=0,
                         help="UTC minute (default: 0)")

    sub.add_parser("run-now", help="Trigger a full pipeline run immediately")
    sub.add_parser("notify-test", help="Send a test email to verify SMTP config")
    sub.add_parser("stats", help="Show database statistics")

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    needs_tracker = {"search", "score", "review", "apply", "pipeline", "stats"}
    if args.command in needs_tracker:
        from .db.tracker import JobTracker
        tracker = JobTracker()

    if args.command == "search":
        cmd_search(tracker)
    elif args.command == "score":
        cmd_score(tracker, batch_size=args.batch)
    elif args.command == "review":
        cmd_review(tracker, show_all=getattr(args, "all", False),
                   threshold=args.threshold)
    elif args.command == "cover-letter":
        cmd_cover_letter(args.job_id)
    elif args.command == "build-resume":
        cmd_build_resume()
    elif args.command == "apply":
        cmd_apply(tracker, max_apps=args.max, dry_run=args.dry_run,
                  threshold=args.threshold, yes=args.yes, notify=args.notify)
    elif args.command == "pipeline":
        cmd_pipeline(tracker, batch_size=args.batch, dry_run=args.dry_run,
                     yes=args.yes, notify=args.notify)
    elif args.command == "schedule":
        cmd_schedule(args.action, hour=args.hour, minute=args.minute)
    elif args.command == "run-now":
        cmd_run_now()
    elif args.command == "notify-test":
        cmd_notify_test()
    elif args.command == "stats":
        cmd_stats(tracker)


if __name__ == "__main__":
    main()
