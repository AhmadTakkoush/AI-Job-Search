"""
GulfTalent scraper — Playwright browser automation.
Premium Gulf-region job board: UAE, Saudi Arabia, Kuwait, Qatar, Bahrain, Oman.
Heavy Cloudflare protection — residential proxy strongly recommended.

Search URL: https://www.gulftalent.com/jobs?type=remote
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
    "https://www.gulftalent.com/jobs/software-engineer?type=remote",
    "https://www.gulftalent.com/jobs/full-stack-developer?type=remote",
    "https://www.gulftalent.com/jobs/frontend-developer?type=remote",
    "https://www.gulftalent.com/jobs/backend-developer?type=remote",
    "https://www.gulftalent.com/jobs/web-developer?type=remote",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class GulfTalentScraper(BaseScraper):
    SOURCE = "gulftalent"
    DEFAULT_RPS = 0.2  # Slow — heavy Cloudflare protection

    async def fetch(self) -> list[dict]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            logger.error("[gulftalent] playwright not installed")
            return []

        import os
        proxy_url = os.getenv("PROXY_URL")
        if not proxy_url:
            logger.warning(
                "[gulftalent] No PROXY_URL set — GulfTalent has heavy bot protection; "
                "residential proxy strongly recommended."
            )
        proxy_config = {"server": proxy_url} if proxy_url else None

        results: list[dict] = []
        seen_ids: set[str] = set()

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(
                    channel="chrome",
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--disable-dev-shm-usage",
                    ],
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

            # Apply playwright-stealth if available
            try:
                from playwright_stealth import stealth_async
                page = await context.new_page()
                await stealth_async(page)
                await page.close()
            except ImportError:
                pass

            try:
                for url in SEARCH_URLS:
                    try:
                        page = await context.new_page()
                        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                        # GulfTalent is a slower SPA — wait longer
                        await asyncio.sleep(random.uniform(4.0, 7.0))

                        # Try to wait for job cards to appear
                        try:
                            await page.wait_for_selector(
                                '.job-listing, .vacancy-block, article.job, .jobs-list li',
                                timeout=10000,
                            )
                        except Exception:
                            pass  # Proceed even if selector not found

                        cards = await page.evaluate("""() => {
                            const jobs = [];
                            const items = document.querySelectorAll(
                                '.job-listing, .vacancy-block, .job-item, article.job, .jobs-list li'
                            );
                            for (const item of items) {
                                const titleEl = item.querySelector(
                                    'h2 a, h3 a, .job-title a, a.vacancy-title, a[href*="/jobs/"]'
                                );
                                const companyEl = item.querySelector(
                                    '.company, .employer-name, .company-name, a[href*="/companies/"]'
                                );
                                const locationEl = item.querySelector(
                                    '.location, .job-location, .city, .country'
                                );
                                const salaryEl = item.querySelector(
                                    '.salary, .compensation, .pay'
                                );
                                const title = titleEl ? titleEl.innerText.trim() : '';
                                const href = titleEl ? titleEl.getAttribute('href') : '';
                                const company = companyEl ? companyEl.innerText.trim() : '';
                                const location = locationEl ? locationEl.innerText.trim() : '';
                                const salary = salaryEl ? salaryEl.innerText.trim() : '';
                                if (title && href) {
                                    jobs.push({ title, href, company, location, salary });
                                }
                            }
                            // Fallback: JSON-LD structured data
                            if (jobs.length === 0) {
                                const scripts = document.querySelectorAll('script[type="application/ld+json"]');
                                for (const s of scripts) {
                                    try {
                                        const data = JSON.parse(s.textContent);
                                        const items = Array.isArray(data) ? data : [data];
                                        for (const d of items) {
                                            if (d['@type'] === 'JobPosting') {
                                                jobs.push({
                                                    title: d.title || '',
                                                    href: d.url || d.sameAs || '',
                                                    company: (d.hiringOrganization || {}).name || '',
                                                    location: (d.jobLocation || {}).name || '',
                                                    salary: '',
                                                });
                                            }
                                        }
                                    } catch(e) {}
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

                        logger.debug("[gulftalent] %s → %d cards", url, len(cards))
                        await page.close()
                        await asyncio.sleep(random.uniform(5.0, 9.0))

                    except Exception as e:
                        logger.warning("[gulftalent] failed on %s: %s", url, e)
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
            url = f"https://www.gulftalent.com{href}"
        else:
            url = "https://www.gulftalent.com/jobs"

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
        job.set_tags(["GCC", "premium", "remote"])
        return job
