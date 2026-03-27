"""
Generic Playwright applicator — browser automation fallback.

Handles: Workday, Ashby, SmartRecruiters, and any unknown ATS.

Strategy:
1. Navigate to the job URL
2. Find an "Apply" / "Apply Now" button and click it
3. Detect the resulting form type and fill it
4. Upload resume (and cover letter if field exists)
5. Submit, wait for confirmation page
6. Return result

For Workday specifically this is a best-effort approach — Workday is
notoriously complex. A "needs_review" result flags it for manual completion.
"""

from __future__ import annotations

import asyncio
import logging
import random
from pathlib import Path
from typing import Optional

from ..db.models import Job
from .base_applicator import (
    ApplicationResult,
    ATSType,
    BaseApplicator,
    detect_ats,
    extract_ashby_parts,
)

logger = logging.getLogger(__name__)

# Selectors tried in order when looking for the apply button
APPLY_BUTTON_SELECTORS = [
    "a:has-text('Apply Now')",
    "a:has-text('Apply')",
    "button:has-text('Apply Now')",
    "button:has-text('Apply')",
    "[data-qa='btn-apply-top']",
    ".apply-button",
    "#apply-button",
]

# Generic name/email/phone field patterns (tried in order)
FIELD_PATTERNS = {
    "name": [
        "input[name='name']", "input[name='full_name']", "input[name='fullName']",
        "input[placeholder*='Full name' i]", "input[placeholder*='Your name' i]",
    ],
    "first_name": [
        "input[name='first_name']", "input[name='firstName']",
        "input[placeholder*='First name' i]",
    ],
    "last_name": [
        "input[name='last_name']", "input[name='lastName']",
        "input[placeholder*='Last name' i]",
    ],
    "email": [
        "input[type='email']", "input[name='email']",
        "input[placeholder*='Email' i]",
    ],
    "phone": [
        "input[type='tel']", "input[name='phone']", "input[name='telephone']",
        "input[placeholder*='Phone' i]",
    ],
    "linkedin": [
        "input[name*='linkedin' i]", "input[placeholder*='LinkedIn' i]",
        "input[label*='LinkedIn' i]",
    ],
    "website": [
        "input[name*='website' i]", "input[name*='portfolio' i]",
        "input[placeholder*='Website' i]", "input[placeholder*='Portfolio' i]",
    ],
    "resume": [
        "input[type='file'][name*='resume' i]",
        "input[type='file'][name*='cv' i]",
        "input[type='file'][accept*='pdf' i]",
        "input[type='file']",
    ],
    "cover_letter_text": [
        "textarea[name*='cover' i]", "textarea[placeholder*='cover letter' i]",
        "textarea[name*='message' i]",
    ],
}

# Ashby: well-structured, usually has a direct apply form
ASHBY_APPLY_URL = "https://jobs.ashbyhq.com/{company}/{job_id}/application"


class GenericFormApplicator(BaseApplicator):
    ATS_TYPE = ATSType.GENERIC

    async def apply(self, job: Job) -> ApplicationResult:
        try:
            from playwright.async_api import async_playwright, TimeoutError as PWTimeout
        except ImportError:
            return ApplicationResult(
                success=False,
                ats_type=self.ATS_TYPE,
                notes="Playwright not installed. Run: playwright install chrome",
            )

        resume_data = self._load_resume_data()
        contact = resume_data.get("contact_info", {})
        links = contact.get("links", {})

        field_values = {
            "name": contact.get("name", "Ahmad K. Takkoush"),
            "first_name": contact.get("name", "Ahmad").split()[0],
            "last_name": " ".join(contact.get("name", "Takkoush").split()[1:]),
            "email": contact.get("email", ""),
            "phone": contact.get("phone", ""),
            "linkedin": "",
            "website": links.get("portfolio", ""),
            "cover_letter_text": self._cover_letter_text()[:3000],
        }

        ats = detect_ats(job.url)
        target_url = job.url

        # For Ashby, go directly to the application page
        if ats == ATSType.ASHBY:
            company, job_id = extract_ashby_parts(job.url)
            if company and job_id:
                target_url = ASHBY_APPLY_URL.format(company=company, job_id=job_id)

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(
                    channel="chrome",
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
            except Exception:
                # Chrome not installed — fall back to bundled Chromium
                browser = await pw.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1366, "height": 768},
                locale="en-US",
            )
            page = await context.new_page()

            try:
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                await self._human_delay()

                # Try to find and click "Apply" button if not already on apply page
                if not any(kw in target_url.lower() for kw in ["apply", "application"]):
                    for sel in APPLY_BUTTON_SELECTORS:
                        try:
                            btn = page.locator(sel).first
                            if await btn.is_visible(timeout=2000):
                                await btn.click()
                                await page.wait_for_load_state("domcontentloaded")
                                await self._human_delay()
                                break
                        except Exception:
                            continue

                # Fill standard fields
                for field_name, selectors in FIELD_PATTERNS.items():
                    if field_name == "resume":
                        continue  # handled separately
                    value = field_values.get(field_name, "")
                    if not value:
                        continue
                    for sel in selectors:
                        try:
                            el = page.locator(sel).first
                            if await el.is_visible(timeout=1500):
                                await el.fill(value)
                                await self._human_delay(0.3, 0.8)
                                break
                        except Exception:
                            continue

                # Upload resume
                resume_path_str = str(self.resume_path.resolve())
                for sel in FIELD_PATTERNS["resume"]:
                    try:
                        el = page.locator(sel).first
                        if await el.is_visible(timeout=1500):
                            await el.set_input_files(resume_path_str)
                            await self._human_delay()
                            break
                    except Exception:
                        continue

                # Submit — look for submit button
                submit_selectors = [
                    "button[type='submit']",
                    "input[type='submit']",
                    "button:has-text('Submit')",
                    "button:has-text('Apply')",
                    "button:has-text('Send Application')",
                ]
                submitted = False
                for sel in submit_selectors:
                    try:
                        btn = page.locator(sel).first
                        if await btn.is_visible(timeout=2000):
                            await btn.click()
                            await page.wait_for_load_state("domcontentloaded", timeout=15000)
                            submitted = True
                            await self._human_delay()
                            break
                    except Exception:
                        continue

                final_url = page.url
                if submitted:
                    logger.info("[generic] Submitted application for %s @ %s", job.title, job.company)
                    return ApplicationResult(
                        success=True,
                        ats_type=ats.value,
                        notes=f"Submitted via Playwright ({ats.value})",
                        confirmation_url=final_url,
                    )
                else:
                    # Workday and complex multi-step flows — flag for manual review
                    logger.warning(
                        "[generic] Could not auto-submit %s — needs manual review", job.title
                    )
                    return ApplicationResult(
                        success=False,
                        ats_type=ats.value,
                        notes=(
                            f"needs_review: form found but submit not completed "
                            f"(ATS={ats.value}). Open manually: {target_url}"
                        ),
                    )

            except Exception as e:
                logger.error("[generic] Playwright error for %s: %s", job.title, e)
                return ApplicationResult(
                    success=False,
                    ats_type=ats.value,
                    notes=f"Playwright error: {e}",
                )
            finally:
                await context.close()
                await browser.close()

    @staticmethod
    async def _human_delay(min_s: float = 0.8, max_s: float = 2.5) -> None:
        await asyncio.sleep(random.uniform(min_s, max_s))
