"""
Naukrigulf scraper — Playwright browser automation.
Gulf-focused job board: UAE, Saudi Arabia, Kuwait, Qatar, Bahrain, Oman.

Search URL: https://www.naukrigulf.com/remote-software-jobs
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
    "https://www.naukrigulf.com/remote-software-engineer-jobs",
    "https://www.naukrigulf.com/remote-full-stack-developer-jobs",
    "https://www.naukrigulf.com/remote-frontend-developer-jobs",
    "https://www.naukrigulf.com/remote-backend-developer-jobs",
    "https://www.naukrigulf.com/remote-web-developer-jobs",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class NaukrigulfScraper(BaseScraper):
    SOURCE = "naukrigulf"
    DEFAULT_RPS = 0.3

    async def fetch(self) -> list[dict]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            logger.error("[naukrigulf] playwright not installed")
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

                        # Naukrigulf uses article.ni-job-tuple-widget or div.srp-tuple
                        cards = await page.evaluate("""() => {
                            const jobs = [];
                            const items = document.querySelectorAll(
                                'article.ni-job-tuple-widget, div.srp-tuple, li.jobTuple, .job-tuple'
                            );
                            for (const item of items) {
                                const titleEl = item.querySelector(
                                    'a.title, h2 a, .job-title a, [data-ga-track*="jobTitle"] a, a.jobtitle'
                                );
                                const companyEl = item.querySelector(
                                    '.company-name, a.company, [data-ga-track*="companyName"], .subTitle a'
                                );
                                const locationEl = item.querySelector(
                                    '.location, .loc, .jobLocation, span[title*="Location"]'
                                );
                                const jobId = item.getAttribute('data-job-id')
                                    || item.getAttribute('data-id')
                                    || (titleEl ? titleEl.getAttribute('href') : '');
                                const title = titleEl ? titleEl.innerText.trim() : '';
                                const company = companyEl ? companyEl.innerText.trim() : '';
                                const location = locationEl ? locationEl.innerText.trim() : '';
                                const href = titleEl ? titleEl.getAttribute('href') : '';
                                if (title && href) {
                                    jobs.push({ jobId, title, company, location, href });
                                }
                            }
                            return jobs;
                        }""")

                        for card in cards:
                            raw_id = card.get("jobId") or card.get("href") or ""
                            uid = hashlib.md5(raw_id.encode()).hexdigest()[:12]
                            if uid in seen_ids:
                                continue
                            seen_ids.add(uid)
                            card["_uid"] = uid
                            results.append(card)

                        logger.debug("[naukrigulf] %s → %d cards", url, len(cards))
                        await page.close()
                        await asyncio.sleep(random.uniform(3.0, 6.0))

                    except Exception as e:
                        logger.warning("[naukrigulf] failed on %s: %s", url, e)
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

        if href.startswith("http"):
            url = href
        elif href.startswith("/"):
            url = f"https://www.naukrigulf.com{href}"
        else:
            url = "https://www.naukrigulf.com/remote-software-engineer-jobs"

        job = Job(
            id=self._make_id(self.SOURCE, uid),
            title=title,
            company=raw.get("company", "").strip(),
            url=url,
            source=self.SOURCE,
            location=raw.get("location", "").strip() or "GCC",
            remote_type="fully_remote",
            description=None,
        )
        job.set_tags(["GCC", "remote"])
        return job
