"""
Wuzzuf scraper — unofficial JSON API, no auth required.
Egypt's largest job board; also lists regional remote positions.

API endpoint: https://wuzzuf.net/api/v1/jobs/search/
Supports: q (keyword), filters[remote]=1, page, per_page.
Uses JSON:API envelope: data[] + included[] (companies).
"""

from __future__ import annotations

import logging
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

BASE_URL = "https://wuzzuf.net/api/v1/jobs/search/"
PER_PAGE = 15
MAX_PAGES = 5

SEARCH_QUERIES = [
    "software engineer",
    "full stack developer",
    "frontend developer",
    "backend developer",
    "AI engineer",
    "web developer",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://wuzzuf.net/",
}


class WuzzufScraper(BaseScraper):
    SOURCE = "wuzzuf"
    DEFAULT_RPS = 0.4

    async def fetch(self) -> list[dict]:
        results: list[dict] = []
        seen_ids: set[str] = set()

        for query in SEARCH_QUERIES:
            for page in range(MAX_PAGES):
                try:
                    resp = await self._get(
                        BASE_URL,
                        headers=HEADERS,
                        params={
                            "q": query,
                            "filters[remote]": 1,
                            "page": page,
                            "per_page": PER_PAGE,
                        },
                    )
                    payload = resp.json()
                    jobs_data = payload.get("data", [])
                    included = payload.get("included", [])

                    # Build company lookup from included resources
                    company_map: dict[str, str] = {}
                    for inc in included:
                        if inc.get("type") == "companies":
                            cid = inc.get("id", "")
                            cname = (inc.get("attributes") or {}).get("name", "")
                            if cid and cname:
                                company_map[cid] = cname

                    for job in jobs_data:
                        jid = str(job.get("id", ""))
                        if not jid or jid in seen_ids:
                            continue
                        seen_ids.add(jid)
                        # Attach resolved company name for _parse
                        rel = (job.get("relationships") or {}).get("company") or {}
                        cid = (rel.get("data") or {}).get("id", "")
                        job["_company_name"] = company_map.get(cid, "")
                        results.append(job)

                    logger.debug(
                        "[wuzzuf] query=%r page=%d → %d jobs", query, page, len(jobs_data)
                    )
                    if len(jobs_data) < PER_PAGE:
                        break  # last page

                except Exception as e:
                    logger.warning("[wuzzuf] query=%r page=%d failed: %s", query, page, e)
                    break

        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        jid = str(raw.get("id", ""))
        attrs = raw.get("attributes") or {}

        title = attrs.get("title")
        if not jid or not title:
            return None

        company = raw.get("_company_name") or attrs.get("company-name") or ""
        slug = attrs.get("slug") or jid
        url = f"https://wuzzuf.net/jobs/p/{slug}"

        city = attrs.get("city") or ""
        country = attrs.get("country-code") or "MENA"
        location = f"{city}, {country}".strip(", ") if city else country

        skills = attrs.get("skills") or []
        if isinstance(skills, list):
            tags = [s.get("name") if isinstance(s, dict) else str(s) for s in skills]
        else:
            tags = []

        job = Job(
            id=self._make_id(self.SOURCE, jid),
            title=title,
            company=company,
            url=url,
            source=self.SOURCE,
            location=location,
            remote_type="fully_remote",
            description=self._clean(attrs.get("description") or attrs.get("requirements")),
        )
        job.set_tags([t for t in tags if t])
        return job
