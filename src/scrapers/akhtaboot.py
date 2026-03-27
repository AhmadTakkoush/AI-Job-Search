"""
Akhtaboot scraper — Playwright browser automation.
Jordan/Levant-focused job board: Jordan, Lebanon, Palestine, Iraq.

Search URL: https://www.akhtaboot.com/en/jobs?remote=1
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
    "https://www.akhtaboot.com/en/jobs?title=software+engineer&remote=1",
    "https://www.akhtaboot.com/en/jobs?title=full+stack+developer&remote=1",
    "https://www.akhtaboot.com/en/jobs?title=frontend+developer&remote=1",
    "https://www.akhtaboot.com/en/jobs?title=backend+developer&remote=1",
    "https://www.akhtaboot.com/en/jobs?title=web+developer&remote=1",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class AkhtabootScraper(BaseScraper):
    SOURCE = "akhtaboot"
    DEFAULT_RPS = 0.3

    async def fetch(self) -> list[dict]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            logger.error("[akhtaboot] playwright not installed")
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

                        cards = await page.evaluate("""() => {
                            const jobs = [];
                            // Akhtaboot job cards — try multiple selector patterns
                            const items = document.querySelectorAll(
                                '.job-listing, .job-item, article.job, .job_listing, li.job-result'
                            );
                            for (const item of items) {
                                const titleEl = item.querySelector(
                                    'h2 a, h3 a, .job-title a, a.position, a[href*="/en/jobs/"]'
                                );
                                const companyEl = item.querySelector(
                                    '.company, .employer, .company-name, a[href*="/en/company/"]'
                                );
                                const locationEl = item.querySelector(
                                    '.location, .job-location, .city, span.loc'
                                );
                                const title = titleEl ? titleEl.innerText.trim() : '';
                                const href = titleEl ? titleEl.getAttribute('href') : '';
                                const company = companyEl ? companyEl.innerText.trim() : '';
                                const location = locationEl ? locationEl.innerText.trim() : '';
                                if (title && href) {
                                    jobs.push({ title, href, company, location });
                                }
                            }
                            // Fallback: grab any job links if structured cards not found
                            if (jobs.length === 0) {
                                const links = document.querySelectorAll('a[href*="/en/jobs/"]');
                                for (const a of links) {
                                    const title = a.innerText.trim();
                                    if (title.length > 5 && title.length < 120) {
                                        jobs.push({ title, href: a.getAttribute('href'), company: '', location: '' });
                                    }
                                }
                            }
                            return jobs;
                        }""")

                        for card in cards:
                            raw_id = card.get("href") or card.get("title") or ""
                            uid = hashlib.md5(raw_id.encode()).hexdigest()[:12]
                            if uid in seen_ids:
                                continue
                            seen_ids.add(uid)
                            card["_uid"] = uid
                            results.append(card)

                        logger.debug("[akhtaboot] %s → %d cards", url, len(cards))
                        await page.close()
                        await asyncio.sleep(random.uniform(3.0, 5.0))

                    except Exception as e:
                        logger.warning("[akhtaboot] failed on %s: %s", url, e)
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
            url = f"https://www.akhtaboot.com{href}"
        else:
            url = "https://www.akhtaboot.com/en/jobs"

        job = Job(
            id=self._make_id(self.SOURCE, uid),
            title=title,
            company=raw.get("company", "").strip(),
            url=url,
            source=self.SOURCE,
            location=raw.get("location", "").strip() or "Levant/MENA",
            remote_type="fully_remote",
            description=None,
        )
        job.set_tags(["Levant", "MENA", "remote"])
        return job
