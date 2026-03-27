"""
Greenhouse applicator.

Uses the official Greenhouse Job Board API to:
1. Fetch the job's required questions
2. POST a multipart application (resume + cover letter + answers)

Docs: https://developers.greenhouse.io/job-board.html#apply-for-a-job
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import httpx

from ..db.models import Job
from .base_applicator import (
    ApplicationResult,
    ATSType,
    BaseApplicator,
    extract_greenhouse_parts,
)

logger = logging.getLogger(__name__)

API_BASE = "https://boards-api.greenhouse.io/v1/boards"


class GreenhouseApplicator(BaseApplicator):
    ATS_TYPE = ATSType.GREENHOUSE

    async def apply(self, job: Job) -> ApplicationResult:
        board_token, job_id = extract_greenhouse_parts(job.url)
        if not board_token or not job_id:
            return ApplicationResult(
                success=False,
                ats_type=self.ATS_TYPE,
                notes=f"Could not parse Greenhouse board/job from URL: {job.url}",
            )

        # Step 1: fetch job metadata to discover required questions
        questions = await self._fetch_questions(board_token, job_id)
        if questions is None:
            return ApplicationResult(
                success=False,
                ats_type=self.ATS_TYPE,
                notes="Failed to fetch job questions from Greenhouse API",
            )

        # Step 2: build the multipart payload
        resume_data = self._load_resume_data()
        contact = resume_data.get("contact_info", {})

        first_name = contact.get("name", "Ahmad").split()[0]
        last_name = " ".join(contact.get("name", "Ahmad Takkoush").split()[1:])
        email = contact.get("email", "")
        phone = contact.get("phone", "")
        links = contact.get("links", {})

        files: dict = {
            "resume": (
                self._resume_filename(),
                self._resume_bytes(),
                "application/pdf",
            )
        }
        cover_text = self._cover_letter_text()
        if cover_text and self.cover_letter_path:
            files["cover_letter"] = (
                self.cover_letter_path.name,
                cover_text.encode("utf-8"),
                "text/plain",
            )

        data: dict = {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": phone,
        }

        # Attach any custom questions we can answer
        for q in questions:
            qid = q.get("name") or q.get("id")
            label = (q.get("label") or "").lower()
            if "linkedin" in label:
                data[qid] = links.get("portfolio", "")
            elif "github" in label or "portfolio" in label or "website" in label:
                data[qid] = links.get("portfolio", "")
            elif "cover" in label:
                data[qid] = cover_text[:2000] if cover_text else ""

        # Step 3: POST application
        post_url = f"{API_BASE}/{board_token}/jobs/{job_id}"
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(post_url, data=data, files=files)

            if resp.status_code in (200, 201):
                logger.info("[greenhouse] Applied to %s @ %s", job.title, job.company)
                return ApplicationResult(
                    success=True,
                    ats_type=self.ATS_TYPE,
                    notes=f"Submitted via Greenhouse API to {board_token}/{job_id}",
                )
            else:
                logger.warning(
                    "[greenhouse] POST failed %d: %s", resp.status_code, resp.text[:300]
                )
                return ApplicationResult(
                    success=False,
                    ats_type=self.ATS_TYPE,
                    notes=f"API returned {resp.status_code}: {resp.text[:200]}",
                )
        except Exception as e:
            logger.error("[greenhouse] Request error: %s", e)
            return ApplicationResult(
                success=False, ats_type=self.ATS_TYPE, notes=str(e)
            )

    async def _fetch_questions(
        self, board_token: str, job_id: str
    ) -> Optional[list[dict]]:
        url = f"{API_BASE}/{board_token}/jobs/{job_id}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url, params={"questions": "true"})
            if resp.status_code == 200:
                return resp.json().get("questions", [])
        except Exception as e:
            logger.warning("[greenhouse] Failed to fetch questions: %s", e)
        return None
