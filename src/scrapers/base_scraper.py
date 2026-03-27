"""
Base scraper: shared async HTTP client, logging, and keyword filtering.
All scrapers inherit from this class.
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from typing import Optional

import httpx
import yaml

from ..db.models import Job
from ..db.tracker import JobTracker
from ..utils.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


def _load_preferences() -> dict:
    with open("config/preferences.yaml") as f:
        return yaml.safe_load(f)


class BaseScraper(ABC):
    SOURCE: str = "unknown"
    DEFAULT_RPS: float = 0.5

    def __init__(self, tracker: JobTracker, rps: Optional[float] = None):
        self.tracker = tracker
        self.limiter = RateLimiter(rps or self.DEFAULT_RPS)
        self.prefs = _load_preferences()
        self._blacklist = [kw.lower() for kw in self.prefs.get("blacklisted_keywords", [])]
        self._blacklisted_companies = [
            c.lower() for c in self.prefs.get("blacklisted_companies", [])
        ]

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def run(self) -> list[Job]:
        """Fetch, filter, dedup, and save jobs. Returns newly saved jobs."""
        logger.info("[%s] Starting search...", self.SOURCE)
        raw = await self.fetch()
        jobs = [self._parse(item) for item in raw]
        jobs = [j for j in jobs if j is not None]
        jobs = [j for j in jobs if self._passes_filters(j)]

        saved = []
        for job in jobs:
            if self.tracker.save_job(job):
                saved.append(job)
                logger.debug("[%s] Saved: %s @ %s", self.SOURCE, job.title, job.company)

        logger.info("[%s] Done — %d new jobs saved (of %d fetched)", self.SOURCE, len(saved), len(jobs))
        return saved

    # ------------------------------------------------------------------
    # Subclass contract
    # ------------------------------------------------------------------

    @abstractmethod
    async def fetch(self) -> list[dict]:
        """Return raw list of job dicts from the board."""
        ...

    @abstractmethod
    def _parse(self, raw: dict) -> Optional[Job]:
        """Convert a raw job dict into a Job model. Return None to discard."""
        ...

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    async def _get(self, url: str, **kwargs) -> httpx.Response:
        import os
        proxy = os.getenv("PROXY_URL") or None
        async with self.limiter:
            client_kwargs: dict = {"timeout": 20.0}
            if proxy:
                client_kwargs["proxy"] = proxy
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.get(url, **kwargs)
                resp.raise_for_status()
                return resp

    def _passes_filters(self, job: Job) -> bool:
        """Return False if job matches any blacklist keyword or company."""
        text = " ".join(filter(None, [
            job.title, job.company, job.description, job.location,
        ])).lower()

        for kw in self._blacklist:
            if kw in text:
                logger.debug("Skipping '%s' — blacklist match: '%s'", job.title, kw)
                return False

        if job.company and job.company.lower() in self._blacklisted_companies:
            logger.debug("Skipping '%s' — blacklisted company", job.company)
            return False

        return True

    @staticmethod
    def _clean(text: Optional[str]) -> Optional[str]:
        """Strip HTML tags and excess whitespace."""
        if not text:
            return None
        clean = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", clean).strip()

    @staticmethod
    def _make_id(source: str, job_id: str) -> str:
        return f"{source}:{job_id}"
