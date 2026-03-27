"""
RemoteOK scraper — free public JSON API, no auth required.
Docs: https://remoteok.com/api
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

API_URL = "https://remoteok.com/api"


class RemoteOKScraper(BaseScraper):
    SOURCE = "remoteok"
    DEFAULT_RPS = 0.5   # 1 req / 2s — RemoteOK is strict

    async def fetch(self) -> list[dict]:
        # RemoteOK requires a real User-Agent or returns 403
        resp = await self._get(
            API_URL,
            headers={"User-Agent": "Mozilla/5.0 (compatible; job-agent/1.0)"},
        )
        data = resp.json()
        # First element is a metadata object — skip it
        return [item for item in data if isinstance(item, dict) and "id" in item]

    def _parse(self, raw: dict) -> Optional[Job]:
        job_id = str(raw.get("id", ""))
        title = raw.get("position") or raw.get("title")
        company = raw.get("company")

        if not job_id or not title:
            return None

        job = Job(
            id=self._make_id(self.SOURCE, job_id),
            title=title,
            company=company,
            url=raw.get("url") or f"https://remoteok.com/remote-jobs/{job_id}",
            source=self.SOURCE,
            location="Remote",
            remote_type="fully_remote",
            description=self._clean(raw.get("description")),
            salary_min=raw.get("salary_min"),
            salary_max=raw.get("salary_max"),
        )
        job.set_tags(raw.get("tags") or [])
        return job
