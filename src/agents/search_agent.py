"""
Search agent — runs all enabled scrapers and returns newly discovered jobs.
"""

from __future__ import annotations

import asyncio
import logging

import yaml

from ..db.models import Job
from ..db.tracker import JobTracker
from ..scrapers.adzuna import AdzunaScraper
from ..scrapers.arbeitnow import ArbeitnowScraper
from ..scrapers.himalayas import HimalayanScraper
from ..scrapers.jobicy import JobicyScraper
from ..scrapers.remoteok import RemoteOKScraper
from ..scrapers.remotive import RemotiveScraper
from ..scrapers.wuzzuf import WuzzufScraper
from ..scrapers.tanqeeb import TanqeebScraper
from ..scrapers.bayt import BaytScraper
from ..scrapers.naukrigulf import NaukrigulfScraper
from ..scrapers.akhtaboot import AkhtabootScraper
from ..scrapers.gulftalent import GulfTalentScraper

logger = logging.getLogger(__name__)


def _load_preferences() -> dict:
    with open("config/preferences.yaml") as f:
        return yaml.safe_load(f)


async def run_search(tracker: JobTracker) -> list[Job]:
    """Run all enabled scrapers concurrently. Returns all newly saved jobs."""
    prefs = _load_preferences()
    boards = prefs.get("job_boards", {})

    scrapers = []
    if boards.get("remoteok", True):
        scrapers.append(RemoteOKScraper(tracker))
    if boards.get("arbeitnow", True):
        scrapers.append(ArbeitnowScraper(tracker))
    if boards.get("himalayas", True):
        scrapers.append(HimalayanScraper(tracker))
    if boards.get("remotive", True):
        scrapers.append(RemotiveScraper(tracker))
    if boards.get("jobicy", True):
        scrapers.append(JobicyScraper(tracker))
    if boards.get("adzuna", False):
        scrapers.append(AdzunaScraper(tracker))
    # MENA scrapers
    if boards.get("wuzzuf", False):
        scrapers.append(WuzzufScraper(tracker))
    if boards.get("tanqeeb", False):
        scrapers.append(TanqeebScraper(tracker))
    if boards.get("bayt", False):
        scrapers.append(BaytScraper(tracker))
    if boards.get("naukrigulf", False):
        scrapers.append(NaukrigulfScraper(tracker))
    if boards.get("akhtaboot", False):
        scrapers.append(AkhtabootScraper(tracker))
    if boards.get("gulftalent", False):
        scrapers.append(GulfTalentScraper(tracker))

    if not scrapers:
        logger.warning("No scrapers enabled in config/preferences.yaml")
        return []

    logger.info("Running %d scraper(s)...", len(scrapers))
    results = await asyncio.gather(*[s.run() for s in scrapers], return_exceptions=True)

    all_jobs: list[Job] = []
    for scraper, result in zip(scrapers, results):
        if isinstance(result, Exception):
            logger.error("[%s] Scraper failed: %s", scraper.SOURCE, result)
        else:
            all_jobs.extend(result)

    logger.info("Search complete — %d new jobs discovered", len(all_jobs))
    return all_jobs
