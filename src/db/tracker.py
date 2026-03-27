from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from .models import Application, Job, init_db


class JobTracker:
    """Thin CRUD wrapper around the SQLite job database."""

    def __init__(self, db_path: str = "data/applications.db"):
        self.engine = init_db(db_path)

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def job_exists(self, job_id: str) -> bool:
        with Session(self.engine) as session:
            return session.get(Job, job_id) is not None

    def save_job(self, job: Job) -> bool:
        """Insert job if not already present. Returns True if inserted."""
        if self.job_exists(job.id):
            return False
        with Session(self.engine, expire_on_commit=False) as session:
            session.add(job)
            session.commit()
            session.expunge(job)   # detach cleanly; attributes remain accessible
        return True

    def update_job_status(self, job_id: str, status: str) -> None:
        with Session(self.engine) as session:
            job = session.get(Job, job_id)
            if job:
                job.status = status
                session.commit()

    def update_job_score(self, job_id: str, score: float) -> None:
        with Session(self.engine) as session:
            job = session.get(Job, job_id)
            if job:
                job.score = score
                job.status = "scored"
                session.commit()

    def get_jobs_by_status(self, status: str) -> list[Job]:
        with Session(self.engine) as session:
            jobs = session.query(Job).filter(Job.status == status).all()
            session.expunge_all()
            return jobs

    def get_top_scored(self, threshold: float = 65.0, limit: int = 20) -> list[Job]:
        with Session(self.engine) as session:
            jobs = (
                session.query(Job)
                .filter(Job.status == "scored", Job.score >= threshold)
                .order_by(Job.score.desc())
                .limit(limit)
                .all()
            )
            session.expunge_all()
            return jobs

    # ------------------------------------------------------------------
    # Applications
    # ------------------------------------------------------------------

    def log_application(
        self,
        job_id: str,
        ats_type: str,
        cover_letter_path: Optional[str] = None,
        resume_path: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Application:
        with Session(self.engine) as session:
            app = Application(
                job_id=job_id,
                applied_at=datetime.utcnow(),
                ats_type=ats_type,
                cover_letter_path=cover_letter_path,
                resume_path=resume_path,
                notes=notes,
            )
            session.add(app)
            # Also update the parent job status
            job = session.get(Job, job_id)
            if job:
                job.status = "applied"
            session.commit()
            session.refresh(app)
            session.expunge(app)
            return app

    def update_application_status(self, app_id: int, status: str) -> None:
        with Session(self.engine) as session:
            app = session.get(Application, app_id)
            if app:
                app.status = status
                session.commit()

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_stats(self) -> dict:
        with Session(self.engine) as session:
            total_jobs = session.query(Job).count()
            by_status: dict[str, int] = {}
            for row in session.query(Job.status, Job).with_entities(
                Job.status, Job.id
            ).all():
                by_status[row[0]] = by_status.get(row[0], 0) + 1

            total_apps = session.query(Application).count()
            app_by_status: dict[str, int] = {}
            for row in session.query(Application.status, Application.id).all():
                app_by_status[row[0]] = app_by_status.get(row[0], 0) + 1

        return {
            "jobs": {"total": total_jobs, "by_status": by_status},
            "applications": {"total": total_apps, "by_status": app_by_status},
        }
