"""
Remotive scraper — free public JSON API, no auth required.
Docs: https://remotive.com/api/remote-jobs
Remote-only by design.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

API_URL = "https://remotive.com/api/remote-jobs"

# Remotive categories most relevant to Ahmad's profile
TARGET_CATEGORIES = [
    "software-dev",
    "data",
    "devops",
    "product",
    "qa",
    "backend",
    "frontend",
    "fullstack",
]


class RemotiveScraper(BaseScraper):
    SOURCE = "remotive"
    DEFAULT_RPS = 0.5

    async def fetch(self) -> list[dict]:
        results = []
        # Fetch per-category to get fresh, relevant listings
        for category in TARGET_CATEGORIES:
            try:
                resp = await self._get(
                    API_URL,
                    params={"category": category, "limit": 50},
                )
                jobs = resp.json().get("jobs", [])
                results.extend(jobs)
                logger.debug("[remotive] category=%s  jobs=%d", category, len(jobs))
            except Exception as e:
                logger.warning("[remotive] category=%s failed: %s", category, e)

        # Deduplicate by id before returning
        seen: set[int] = set()
        unique = []
        for j in results:
            if j["id"] not in seen:
                seen.add(j["id"])
                unique.append(j)
        return unique

    def _parse(self, raw: dict) -> Optional[Job]:
        job_id = str(raw.get("id", ""))
        title = raw.get("title")
        company = raw.get("company_name")

        if not job_id or not title:
            return None

        # Parse salary string e.g. "$80,000 - $120,000"
        salary_min = salary_max = None
        salary_str = raw.get("salary") or ""
        if salary_str:
            import re
            nums = re.findall(r"[\d,]+", salary_str.replace(",", ""))
            if len(nums) >= 2:
                salary_min, salary_max = int(nums[0]), int(nums[1])
            elif len(nums) == 1:
                salary_min = int(nums[0])

        tags = raw.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",")]

        job = Job(
            id=self._make_id(self.SOURCE, job_id),
            title=title,
            company=company,
            url=raw.get("url") or f"https://remotive.com/remote-jobs/{job_id}",
            source=self.SOURCE,
            location=raw.get("candidate_required_location") or "Remote",
            remote_type="fully_remote",
            description=self._clean(raw.get("description")),
            salary_min=salary_min,
            salary_max=salary_max,
        )
        job.set_tags(tags)
        return job
