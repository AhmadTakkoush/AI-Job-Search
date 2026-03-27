"""
Adzuna scraper — official free API, requires ADZUNA_APP_ID + ADZUNA_API_KEY.
Signup: https://developer.adzuna.com/ (free, no credit card)
Searches multiple country markets and filters to remote jobs.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from dotenv import load_dotenv

from ..db.models import Job
from .base_scraper import BaseScraper

load_dotenv()
logger = logging.getLogger(__name__)

BASE_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"

# Countries to search — wide net for remote worldwide
COUNTRIES = ["gb", "us", "ca", "au", "de", "fr", "nl", "sg"]

SEARCH_QUERIES = [
    "remote software engineer",
    "remote full stack developer",
    "remote AI engineer",
    "remote frontend developer",
    "remote backend developer",
    "remote web developer",
    "remote AEM developer",
    "remote data engineer",
]


class AdzunaScraper(BaseScraper):
    SOURCE = "adzuna"
    DEFAULT_RPS = 0.8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._app_id = os.getenv("ADZUNA_APP_ID")
        self._api_key = os.getenv("ADZUNA_API_KEY")

    async def fetch(self) -> list[dict]:
        if not self._app_id or not self._api_key:
            logger.warning("[adzuna] ADZUNA_APP_ID or ADZUNA_API_KEY not set — skipping")
            return []

        results = []
        seen_ids: set[str] = set()

        for country in COUNTRIES:
            for query in SEARCH_QUERIES[:4]:  # Limit queries per country to stay in free tier
                try:
                    url = BASE_URL.format(country=country, page=1)
                    resp = await self._get(url, params={
                        "app_id": self._app_id,
                        "app_key": self._api_key,
                        "results_per_page": 20,
                        "what": query,
                        "content-type": "application/json",
                    })
                    jobs = resp.json().get("results", [])
                    for j in jobs:
                        jid = str(j.get("id", ""))
                        if jid and jid not in seen_ids:
                            seen_ids.add(jid)
                            results.append(j)
                    logger.debug("[adzuna] %s/%s → %d jobs", country, query, len(jobs))
                except Exception as e:
                    logger.warning("[adzuna] %s/%s failed: %s", country, query, e)

        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        job_id = str(raw.get("id", ""))
        title = raw.get("title")
        company_data = raw.get("company") or {}
        company = company_data.get("display_name") if isinstance(company_data, dict) else str(company_data)

        if not job_id or not title:
            return None

        location_data = raw.get("location") or {}
        location = "Remote"
        if isinstance(location_data, dict):
            area = location_data.get("area") or []
            if area:
                location = ", ".join(str(a) for a in area[-2:]) if len(area) >= 2 else str(area[0])

        job = Job(
            id=self._make_id(self.SOURCE, job_id),
            title=title,
            company=company,
            url=raw.get("redirect_url") or raw.get("url") or "",
            source=self.SOURCE,
            location=location,
            remote_type="fully_remote",
            description=self._clean(raw.get("description")),
            salary_min=raw.get("salary_min"),
            salary_max=raw.get("salary_max"),
        )
        category = raw.get("category") or {}
        tag = category.get("label") if isinstance(category, dict) else None
        job.set_tags([tag] if tag else [])
        return job
