"""
Arbeitnow scraper — free paginated JSON API, no auth required.
Docs: https://www.arbeitnow.com/api/job-board-api
Supports: remote filter, visa_sponsorship filter.
"""

from __future__ import annotations

import logging
from typing import Optional

import yaml

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

API_URL = "https://www.arbeitnow.com/api/job-board-api"
MAX_PAGES = 5


class ArbeitnowScraper(BaseScraper):
    SOURCE = "arbeitnow"
    DEFAULT_RPS = 0.5

    async def fetch(self) -> list[dict]:
        results = []
        for page in range(1, MAX_PAGES + 1):
            resp = await self._get(API_URL, params={"page": page})
            data = resp.json()
            jobs = data.get("data", [])
            if not jobs:
                break
            # Filter to remote-only
            remote_jobs = [j for j in jobs if j.get("remote")]
            results.extend(remote_jobs)
            logger.debug("[arbeitnow] Page %d — %d remote jobs", page, len(remote_jobs))
        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        slug = raw.get("slug") or ""
        title = raw.get("title")
        company = raw.get("company_name")

        if not slug or not title:
            return None

        job = Job(
            id=self._make_id(self.SOURCE, slug),
            title=title,
            company=company,
            url=raw.get("url") or f"https://www.arbeitnow.com/jobs/{slug}",
            source=self.SOURCE,
            location=raw.get("location") or "Remote",
            remote_type="fully_remote" if raw.get("remote") else "unknown",
            description=self._clean(raw.get("description")),
        )
        job.set_tags(raw.get("tags") or [])
        return job
