"""
Bayt.com scraper — Playwright browser automation.
Largest Arab-world job board: UAE, KSA, Kuwait, Lebanon, Egypt, Qatar, and more.

Search URL: https://www.bayt.com/en/international/jobs/?filters[is_remote_job_l]=1
Uses stealth + residential proxy to avoid Cloudflare detection.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from typing import Optional

from ..db.models import Job
from .base_scraper import BaseScraper

logger = logging.getLogger(__name__)

SEARCH_URLS = [
    "https://www.bayt.com/en/international/jobs/software-engineer-jobs/?filters[is_remote_job_l]=1",
    "https://www.bayt.com/en/international/jobs/full-stack-developer-jobs/?filters[is_remote_job_l]=1",
    "https://www.bayt.com/en/international/jobs/ai-engineer-jobs/?filters[is_remote_job_l]=1",
    "https://www.bayt.com/en/international/jobs/frontend-developer-jobs/?filters[is_remote_job_l]=1",
    "https://www.bayt.com/en/international/jobs/backend-developer-jobs/?filters[is_remote_job_l]=1",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class BaytScraper(BaseScraper):
    SOURCE = "bayt"
    DEFAULT_RPS = 0.3

    async def fetch(self) -> list[dict]:
        try:
            from playwright.async_api import async_playwright, TimeoutError as PWTimeout
        except ImportError:
            logger.error("[bayt] playwright not installed — run: pip install playwright && playwright install chrome")
            return []

        results: list[dict] = []
        seen_ids: set[str] = set()

        import os
        proxy_url = os.getenv("PROXY_URL")
        proxy_config = {"server": proxy_url} if proxy_url else None

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(
                    channel="chrome",
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
            except Exception:
                browser = await pw.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )

            context = await browser.new_context(
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 768},
                locale="en-US",
                **({"proxy": proxy_config} if proxy_config else {}),
            )

            try:
                for url in SEARCH_URLS:
                    try:
                        page = await context.new_page()
                        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                        await asyncio.sleep(random.uniform(2.0, 4.0))

                        # Extract job cards — Bayt uses li[data-job-id] or .has-pointer-d
                        cards = await page.evaluate("""() => {
                            const jobs = [];
                            const items = document.querySelectorAll('li[data-job-id], li.has-pointer-d');
                            for (const item of items) {
                                const titleEl = item.querySelector('h2.jb-title a, h2 a, .job-name a, [data-automation="jobTitle"]');
                                const companyEl = item.querySelector('[data-automation="jobCompany"], .t-default, .company-name, b.t-default');
                                const locationEl = item.querySelector('[data-automation="jobLocation"], .jb-loc, .t-small');
                                const linkEl = item.querySelector('a[href*="/jobs/p/"]') || titleEl;
                                const jobId = item.getAttribute('data-job-id') || '';
                                const title = titleEl ? titleEl.innerText.trim() : '';
                                const company = companyEl ? companyEl.innerText.trim() : '';
                                const location = locationEl ? locationEl.innerText.trim() : '';
                                const href = linkEl ? linkEl.getAttribute('href') : '';
                                if (title && href) {
                                    jobs.push({ jobId, title, company, location, href });
                                }
                            }
                            return jobs;
                        }""")

                        for card in cards:
                            raw_id = card.get("jobId") or card.get("href") or ""
                            uid = hashlib.md5(raw_id.encode()).hexdigest()[:12] if raw_id else ""
                            if not uid or uid in seen_ids:
                                continue
                            seen_ids.add(uid)
                            card["_uid"] = uid
                            card["_source_url"] = url
                            results.append(card)

                        logger.debug("[bayt] %s → %d cards", url, len(cards))
                        await page.close()
                        await asyncio.sleep(random.uniform(3.0, 6.0))

                    except Exception as e:
                        logger.warning("[bayt] failed on %s: %s", url, e)
                        try:
                            await page.close()
                        except Exception:
                            pass

            finally:
                await context.close()
                await browser.close()

        return results

    def _parse(self, raw: dict) -> Optional[Job]:
        title = raw.get("title", "").strip()
        href = raw.get("href", "")
        uid = raw.get("_uid", "")

        if not title or not uid:
            return None

        if href.startswith("/"):
            url = f"https://www.bayt.com{href}"
        elif href.startswith("http"):
            url = href
        else:
            url = f"https://www.bayt.com/en/international/jobs/"

        company = raw.get("company", "").strip()
        location = raw.get("location", "").strip() or "MENA"

        job = Job(
            id=self._make_id(self.SOURCE, uid),
            title=title,
            company=company,
            url=url,
            source=self.SOURCE,
            location=location,
            remote_type="fully_remote",
            description=None,
        )
        job.set_tags(["MENA", "remote"])
        return job
