"""
Jobicy scraper — free public JSON API, no auth required.
Docs: https://jobicy.com/jobs-rss-feed
API:  https://jobicy.com/api/v2/remote-jobs
Supports: count (max 50), tag, geo filters.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

API_URL = "https://jobicy.com/api/v2/remote-jobs"


class JobicyScraper(BaseScraper):
    SOURCE = "jobicy"
    DEFAULT_RPS = 0.5

    async def fetch(self) -> list[dict]:
        # Jobicy returns up to 100 jobs per call; no pagination support
        try:
            resp = await self._get(API_URL, params={"count": 100})
            data = resp.json()
            jobs = data.get("jobs", [])
            logger.debug("[jobicy] fetched %d jobs", len(jobs))
            return jobs
        except Exception as e:
            logger.warning("[jobicy] fetch failed: %s", e)
            return []

    def _parse(self, raw: dict) -> Optional[Job]:
        job_id = str(raw.get("id", ""))
        title = raw.get("jobTitle")
        company = raw.get("companyName")

        if not job_id or not title:
            return None

        # Tags: jobIndustry is a list or string
        industry = raw.get("jobIndustry") or []
        if isinstance(industry, str):
            industry = [industry]
        tags = industry + ([raw.get("jobType")] if raw.get("jobType") else [])

        # Location / geo
        geo = raw.get("jobGeo") or "Worldwide"

        job = Job(
            id=self._make_id(self.SOURCE, job_id),
            title=title,
            company=company,
            url=raw.get("url") or f"https://jobicy.com/jobs/{raw.get('jobSlug', job_id)}",
            source=self.SOURCE,
            location=geo,
            remote_type="fully_remote",
            description=self._clean(raw.get("jobDescription") or raw.get("jobExcerpt")),
        )
        job.set_tags([str(t) for t in tags if t])
        return job
