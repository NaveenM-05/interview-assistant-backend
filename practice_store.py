"""Storage for hidden test suites and finished interview results.

Two new tables, created automatically (Base.metadata.create_all in main.py, or
on first use below).  Existing tables are not changed, so no migration is needed.

    session_tests      one hidden test suite per generated DSA question
    interview_results  one row per finished (evaluated) live interview, used by
                       the progress dashboard
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Float, Integer, String

from database import Base, SessionLocal, engine


class SessionTestSuite(Base):
    __tablename__ = "session_tests"

    session_id = Column(String, primary_key=True)
    status = Column(String, nullable=False, default="pending")  # pending | ready | unavailable
    suite = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class InterviewResult(Base):
    __tablename__ = "interview_results"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, index=True, nullable=False)
    session_id = Column(String, index=True, nullable=True)
    interview_type = Column(String, nullable=False)  # DSA | BEHAVIORAL
    topic = Column(String, index=True, nullable=False)
    difficulty = Column(String, nullable=True)
    score = Column(Float, nullable=False)  # 0-1
    tests_passed = Column(Integer, nullable=True)
    tests_total = Column(Integer, nullable=True)
    explanation_score = Column(Float, nullable=True)  # 0-1, grounded explanation part only
    consistent = Column(String, nullable=True)  # "yes" | "no" | "unknown"
    created_at = Column(DateTime, default=datetime.utcnow)


_tables_ready = False


def ensure_tables() -> None:
    global _tables_ready
    if not _tables_ready:
        SessionTestSuite.__table__.create(bind=engine, checkfirst=True)
        InterviewResult.__table__.create(bind=engine, checkfirst=True)
        _tables_ready = True


# ---------------------------------------------------------------- test suites
def mark_suite_pending(session_id: str) -> None:
    ensure_tables()
    with SessionLocal() as db:
        db.merge(SessionTestSuite(session_id=session_id, status="pending", suite=None))
        db.commit()


def save_suite(session_id: str, suite: dict) -> None:
    ensure_tables()
    with SessionLocal() as db:
        db.merge(SessionTestSuite(session_id=session_id, status=suite.get("status", "unavailable"), suite=suite))
        db.commit()


def load_suite(session_id: str) -> tuple[str, dict | None]:
    """Returns (status, suite).  status is "none" when the session has no suite row."""
    ensure_tables()
    with SessionLocal() as db:
        row = db.get(SessionTestSuite, session_id)
        if row is None:
            return "none", None
        return row.status, row.suite


# ------------------------------------------------------------ interview results
def save_result(fields: dict) -> None:
    ensure_tables()
    with SessionLocal() as db:
        db.add(InterviewResult(**fields))
        db.commit()


def load_results(user_id: str) -> list[dict]:
    ensure_tables()
    with SessionLocal() as db:
        rows = (
            db.query(InterviewResult)
            .filter(InterviewResult.user_id == user_id)
            .order_by(InterviewResult.created_at.asc())
            .all()
        )
    return [
        {
            "kind": "interview",
            "interview_type": r.interview_type,
            "topic": r.topic,
            "difficulty": r.difficulty,
            "score": float(r.score),
            "tests_passed": r.tests_passed,
            "tests_total": r.tests_total,
            "consistent": r.consistent,
            "created_at": r.created_at,
        }
        for r in rows
    ]


def load_warmups(user_id: str) -> list[dict]:
    """Finished Verified warm-ups, from the existing verified_attempts table."""
    from verified_store import VerifiedAttempt, _ensure_table

    _ensure_table()
    with SessionLocal() as db:
        rows = (
            db.query(VerifiedAttempt)
            .filter(VerifiedAttempt.user_id == user_id)
            .order_by(VerifiedAttempt.created_at.asc())
            .all()
        )
    return [
        {
            "kind": "warmup",
            "interview_type": "DSA" if r.kind == "dsa" else "BEHAVIORAL",
            "topic": r.topic,
            "score": float(r.score),
            "created_at": r.created_at,
        }
        for r in rows
    ]
