"""
Lever applicator.

POSTs multipart form data directly to Lever's apply endpoint.
Lever jobs expose a public apply URL at:
  https://jobs.lever.co/{company}/{job_id}/apply

The form fields are standard across all Lever postings.
"""

from __future__ import annotations

import logging

import httpx

from ..db.models import Job
from .base_applicator import (
    ApplicationResult,
    ATSType,
    BaseApplicator,
    extract_lever_parts,
)

logger = logging.getLogger(__name__)


class LeverApplicator(BaseApplicator):
    ATS_TYPE = ATSType.LEVER

    async def apply(self, job: Job) -> ApplicationResult:
        company, job_id = extract_lever_parts(job.url)
        if not company or not job_id:
            return ApplicationResult(
                success=False,
                ats_type=self.ATS_TYPE,
                notes=f"Could not parse Lever company/job from URL: {job.url}",
            )

        resume_data = self._load_resume_data()
        contact = resume_data.get("contact_info", {})
        links = contact.get("links", {})

        full_name = contact.get("name", "Ahmad K. Takkoush")
        email = contact.get("email", "")
        phone = contact.get("phone", "")
        portfolio = links.get("portfolio", "")
        github = f"https://{links.get('github', '')}" if links.get("github") else ""
        cover_text = self._cover_letter_text()

        # Lever's standard multipart fields
        data: dict[str, str] = {
            "name": full_name,
            "email": email,
            "phone": phone,
            "org": "",                      # current company — intentionally blank
            "urls[LinkedIn]": "",
            "urls[GitHub]": github,
            "urls[Portfolio]": portfolio,
            "comments": cover_text[:3000] if cover_text else "",
        }

        files: dict = {
            "resume": (
                self._resume_filename(),
                self._resume_bytes(),
                "application/pdf",
            )
        }

        apply_url = f"https://jobs.lever.co/{company}/{job_id}/apply"

        try:
            async with httpx.AsyncClient(
                timeout=30.0,
                follow_redirects=True,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                                  "Chrome/124.0.0.0 Safari/537.36",
                    "Referer": f"https://jobs.lever.co/{company}/{job_id}",
                },
            ) as client:
                resp = await client.post(apply_url, data=data, files=files)

            if resp.status_code in (200, 201, 302):
                logger.info("[lever] Applied to %s @ %s", job.title, job.company)
                return ApplicationResult(
                    success=True,
                    ats_type=self.ATS_TYPE,
                    notes=f"Submitted to {apply_url}",
                    confirmation_url=str(resp.url),
                )
            else:
                logger.warning(
                    "[lever] POST failed %d: %s", resp.status_code, resp.text[:300]
                )
                return ApplicationResult(
                    success=False,
                    ats_type=self.ATS_TYPE,
                    notes=f"HTTP {resp.status_code}: {resp.text[:200]}",
                )
        except Exception as e:
            logger.error("[lever] Request error: %s", e)
            return ApplicationResult(
                success=False, ats_type=self.ATS_TYPE, notes=str(e)
            )
