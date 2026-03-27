"""
Base applicator + ATS URL detector.

ATS detection maps job URLs to the correct applicator class.
All applicators inherit from BaseApplicator.
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

from ..db.models import Job

logger = logging.getLogger(__name__)


class ATSType(str, Enum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    WORKDAY = "workday"
    ASHBY = "ashby"
    SMARTRECRUITERS = "smartrecruiters"
    GENERIC = "generic"
    UNKNOWN = "unknown"


@dataclass
class ApplicationResult:
    success: bool
    ats_type: str
    notes: str = ""
    confirmation_url: Optional[str] = None


# ------------------------------------------------------------------
# ATS detection
# ------------------------------------------------------------------

_ATS_PATTERNS: list[tuple[re.Pattern, ATSType]] = [
    (re.compile(r"greenhouse\.io", re.I), ATSType.GREENHOUSE),
    (re.compile(r"boards\.greenhouse\.io", re.I), ATSType.GREENHOUSE),
    (re.compile(r"jobs\.lever\.co", re.I), ATSType.LEVER),
    (re.compile(r"lever\.co", re.I), ATSType.LEVER),
    (re.compile(r"myworkdayjobs\.com", re.I), ATSType.WORKDAY),
    (re.compile(r"wd\d+\.myworkdayjobs\.com", re.I), ATSType.WORKDAY),
    (re.compile(r"ashbyhq\.com", re.I), ATSType.ASHBY),
    (re.compile(r"jobs\.ashbyhq\.com", re.I), ATSType.ASHBY),
    (re.compile(r"smartrecruiters\.com", re.I), ATSType.SMARTRECRUITERS),
]


def detect_ats(url: str) -> ATSType:
    """Infer ATS type from a job URL."""
    if not url:
        return ATSType.UNKNOWN
    for pattern, ats_type in _ATS_PATTERNS:
        if pattern.search(url):
            return ats_type
    return ATSType.GENERIC


def extract_greenhouse_parts(url: str) -> tuple[Optional[str], Optional[str]]:
    """
    Extract (board_token, job_id) from a Greenhouse URL.
    e.g. https://boards.greenhouse.io/acme/jobs/12345 -> ('acme', '12345')
    """
    m = re.search(r"greenhouse\.io/([^/]+)/jobs/(\d+)", url, re.I)
    if m:
        return m.group(1), m.group(2)
    return None, None


def extract_lever_parts(url: str) -> tuple[Optional[str], Optional[str]]:
    """
    Extract (company, job_id) from a Lever URL.
    e.g. https://jobs.lever.co/acme/abc-123 -> ('acme', 'abc-123')
    """
    m = re.search(r"lever\.co/([^/]+)/([^/?#]+)", url, re.I)
    if m:
        return m.group(1), m.group(2)
    return None, None


def extract_ashby_parts(url: str) -> tuple[Optional[str], Optional[str]]:
    """
    Extract (company, job_id) from an Ashby URL.
    e.g. https://jobs.ashbyhq.com/acme/abc-123 -> ('acme', 'abc-123')
    """
    m = re.search(r"ashbyhq\.com/([^/]+)/([^/?#]+)", url, re.I)
    if m:
        return m.group(1), m.group(2)
    return None, None


# ------------------------------------------------------------------
# Base class
# ------------------------------------------------------------------

class BaseApplicator(ABC):
    """Shared interface all applicators implement."""

    ATS_TYPE: ATSType = ATSType.UNKNOWN

    def __init__(self, resume_path: Path, cover_letter_path: Optional[Path] = None):
        self.resume_path = resume_path
        self.cover_letter_path = cover_letter_path

    @abstractmethod
    async def apply(self, job: Job) -> ApplicationResult:
        """Submit the application. Returns an ApplicationResult."""
        ...

    def _resume_bytes(self) -> bytes:
        return self.resume_path.read_bytes()

    def _cover_letter_text(self) -> str:
        if self.cover_letter_path and self.cover_letter_path.exists():
            return self.cover_letter_path.read_text(encoding="utf-8")
        return ""

    def _resume_filename(self) -> str:
        return self.resume_path.name

    @staticmethod
    def _load_field_maps() -> dict:
        import yaml
        with open("config/ats_field_maps.yaml") as f:
            return yaml.safe_load(f)

    @staticmethod
    def _load_resume_data() -> dict:
        import yaml
        with open("data/resume_master.yaml") as f:
            return yaml.safe_load(f)
