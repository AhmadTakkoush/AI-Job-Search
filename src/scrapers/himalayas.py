"""
Himalayas scraper — free JSON API, no auth required.
Docs: https://himalayas.app/jobs/api
Remote-only job board with clean structured data.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

API_URL = "https://himalayas.app/jobs/api"
MAX_PAGES = 5
PAGE_SIZE = 50


class HimalayanScraper(BaseScraper):
    SOURCE = "himalayas"
    DEFAULT_RPS = 0.5

    async def fetch(self) -> list[dict]:
        results = []
        for page in range(1, MAX_PAGES + 1):
            resp = await self._get(
                API_URL,
                params={"limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE},
            )
            data = resp.json()
            jobs = data.get("jobs", [])
            if not jobs:
                break
            results.extend(jobs)
            logger.debug("[himalayas] Page %d — %d jobs", page, len(jobs))
            # Stop early if we got a partial page
            if len(jobs) < PAGE_SIZE:
                break
        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        title = raw.get("title")
        company_slug = raw.get("companySlug") or ""
        company = raw.get("companyName")

        if not title or not company_slug:
            return None

        # Stable dedup key from company + title slug
        title_slug = title.lower().replace(" ", "-")[:60]
        job_id = f"{company_slug}-{title_slug}"

        # Build apply URL from slugs
        url = f"https://himalayas.app/companies/{company_slug}/jobs"

        tags = raw.get("categories") or raw.get("parentCategories") or []

        job = Job(
            id=self._make_id(self.SOURCE, job_id),
            title=title,
            company=company,
            url=url,
            source=self.SOURCE,
            location="Remote",
            remote_type="fully_remote",
            description=self._clean(raw.get("description")),
            salary_min=raw.get("minSalary"),
            salary_max=raw.get("maxSalary"),
        )
        job.set_tags([str(t) for t in tags if t])
        return job
