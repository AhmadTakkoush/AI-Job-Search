"""
Tanqeeb scraper — public JSON API, no auth required.
AI-powered MENA job aggregator covering UAE, KSA, Egypt, Jordan, and more.

API: https://tanqeeb.com/api/search/jobs
Params: keyword, remote (bool), page, per_page.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

BASE_URL = "https://tanqeeb.com/api/search/jobs"
PAGE_SIZE = 20
MAX_PAGES = 5

SEARCH_QUERIES = [
    "software engineer",
    "full stack developer",
    "frontend developer",
    "backend developer",
    "AI engineer",
    "web developer",
    "python developer",
    "react developer",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://tanqeeb.com/",
}


class TanqeebScraper(BaseScraper):
    SOURCE = "tanqeeb"
    DEFAULT_RPS = 0.5

    async def fetch(self) -> list[dict]:
        results: list[dict] = []
        seen_ids: set[str] = set()

        for query in SEARCH_QUERIES:
            for page in range(1, MAX_PAGES + 1):
                try:
                    resp = await self._get(
                        BASE_URL,
                        headers=HEADERS,
                        params={
                            "keyword": query,
                            "remote": "true",
                            "page": page,
                            "per_page": PAGE_SIZE,
                        },
                    )
                    payload = resp.json()

                    # API may wrap jobs under 'data', 'jobs', or 'results'
                    jobs_data = (
                        payload.get("data")
                        or payload.get("jobs")
                        or payload.get("results")
                        or []
                    )
                    if not isinstance(jobs_data, list):
                        logger.warning("[tanqeeb] Unexpected response shape: %s", list(payload.keys()))
                        break

                    for job in jobs_data:
                        jid = str(job.get("id") or job.get("job_id") or "")
                        if not jid or jid in seen_ids:
                            continue
                        seen_ids.add(jid)
                        results.append(job)

                    logger.debug(
                        "[tanqeeb] query=%r page=%d → %d jobs", query, page, len(jobs_data)
                    )
                    if len(jobs_data) < PAGE_SIZE:
                        break  # last page

                except Exception as e:
                    logger.warning("[tanqeeb] query=%r page=%d failed: %s", query, page, e)
                    break

        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        jid = str(raw.get("id") or raw.get("job_id") or "")
        title = raw.get("title") or raw.get("job_title")
        if not jid or not title:
            return None

        company = raw.get("company") or raw.get("company_name") or raw.get("employer") or ""
        if isinstance(company, dict):
            company = company.get("name") or company.get("title") or ""

        url = (
            raw.get("url")
            or raw.get("link")
            or raw.get("job_url")
            or f"https://tanqeeb.com/jobs/{jid}"
        )

        location = raw.get("location") or raw.get("country") or "MENA"
        if isinstance(location, dict):
            location = location.get("name") or location.get("city") or "MENA"

        skills = raw.get("skills") or raw.get("tags") or raw.get("categories") or []
        if isinstance(skills, list):
            tags = [s.get("name") if isinstance(s, dict) else str(s) for s in skills]
        else:
            tags = [str(skills)] if skills else []

        salary_min = raw.get("salary_min") or raw.get("min_salary")
        salary_max = raw.get("salary_max") or raw.get("max_salary")

        job = Job(
            id=self._make_id(self.SOURCE, jid),
            title=title,
            company=company,
            url=url,
            source=self.SOURCE,
            location=location,
            remote_type="fully_remote",
            description=self._clean(
                raw.get("description") or raw.get("summary") or raw.get("excerpt")
            ),
            salary_min=int(salary_min) if salary_min else None,
            salary_max=int(salary_max) if salary_max else None,
        )
        job.set_tags([t for t in tags if t])
        return job
