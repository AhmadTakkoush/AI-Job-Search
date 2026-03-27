import json
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text, DateTime, ForeignKey
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"

    id = Column(String, primary_key=True)   # "{source}:{job_id}"
    title = Column(String, nullable=False)
    company = Column(String)
    url = Column(String)
    source = Column(String)                 # remoteok | arbeitnow | himalayas | adzuna | jsearch
    location = Column(String)
    salary_min = Column(Integer)
    salary_max = Column(Integer)
    description = Column(Text)
    tags = Column(Text)                     # JSON-encoded list
    remote_type = Column(String)            # fully_remote | hybrid | unknown
    score = Column(Float)                   # AI relevance score 0–100
    discovered_at = Column(DateTime, default=datetime.utcnow)
    # found | scored | skipped | applied | failed
    status = Column(String, default="found")

    applications = relationship("Application", back_populates="job")

    def set_tags(self, tag_list: list[str]) -> None:
        self.tags = json.dumps(tag_list)

    def get_tags(self) -> list[str]:
        return json.loads(self.tags) if self.tags else []

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "company": self.company,
            "url": self.url,
            "source": self.source,
            "location": self.location,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "tags": self.get_tags(),
            "remote_type": self.remote_type,
            "score": self.score,
            "status": self.status,
            "discovered_at": self.discovered_at.isoformat() if self.discovered_at else None,
        }


class Application(Base):
    __tablename__ = "applications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey("jobs.id"), nullable=False)
    applied_at = Column(DateTime, default=datetime.utcnow)
    ats_type = Column(String)               # greenhouse | lever | workday | generic
    cover_letter_path = Column(String)
    resume_path = Column(String)
    # submitted | confirmed | rejected | interview | offer
    status = Column(String, default="submitted")
    notes = Column(Text)

    job = relationship("Job", back_populates="applications")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "job_id": self.job_id,
            "applied_at": self.applied_at.isoformat() if self.applied_at else None,
            "ats_type": self.ats_type,
            "status": self.status,
            "notes": self.notes,
        }


def init_db(db_path: str = "data/applications.db") -> object:
    """Create tables and return engine."""
    engine = create_engine(f"sqlite:///{db_path}", echo=False)
    Base.metadata.create_all(engine)
    return engine
