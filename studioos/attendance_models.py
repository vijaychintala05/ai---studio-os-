"""Checking in from a phone (schema v112). Three new tables, and one new column on people_jobs (work_week).

- people_checkins: one row per check-in, never changed. A refused check-in may be tried again as the next attempt.
- people_checkin_evidence: the exact place and the selfie. Kept apart so it can be deleted after 50 days (owner decision,
  4 Dec 2026) while the check-in stays. The selfie is kept in this row, not as a file, so no copy is left in the
  attachment backup folder.
- people_checkin_decisions: the Admin's yes or no, never changed. No row means it is still waiting.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class CheckIn(Base):
    __tablename__ = 'people_checkins'
    __table_args__ = (UniqueConstraint('user_id', 'work_date', 'attempt', name='ux_people_checkin_attempt'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    work_date: Mapped[str] = mapped_column(String(10), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    request_key: Mapped[str] = mapped_column(String(100), unique=True)
    tapped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))              # the phone's time of the tap
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    in_office: Mapped[bool] = mapped_column(Boolean)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    day_off: Mapped[bool] = mapped_column(Boolean, default=False)


class CheckInEvidence(Base):
    __tablename__ = 'people_checkin_evidence'
    checkin_id: Mapped[int] = mapped_column(ForeignKey('people_checkins.id'), primary_key=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[int] = mapped_column(Integer)
    distance_m: Mapped[int] = mapped_column(Integer)
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    media_type: Mapped[str] = mapped_column(String(20), default='')


class CheckInDecision(Base):
    __tablename__ = 'people_checkin_decisions'
    checkin_id: Mapped[int] = mapped_column(ForeignKey('people_checkins.id'), primary_key=True)
    approved: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text, default='')
    decided_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
