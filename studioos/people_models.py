"""People tab, phase 1 (schema v89). All new tables, so the upgrade is additive.

The rule from the People design: People owns every fact about a person, and Work and Books only read it.
- people_profiles: the facts about a person that are edited in place (employee code, employment type, status,
  emergency contact). One row per login. Every change is an approved ticket, so the ticket and the audit log are
  the history.
- people_jobs: designation, department, manager, place of work and hours a day. A change adds a dated row; the
  job in force is the latest row on or before the day asked about. A person with no row yet keeps the designation
  and department saved on their login when it was made: that is their opening job, not a second copy.
- people_leave_policies: the firm's leave types for a year. Rows are only added; the latest row for a year is the
  policy. Empty until the owner sets it (owner decision 7 is still open), and nothing is filled in for them.

Phase 2 (schema v91) adds leave on top of the same policy:
- people_leave_policies.monthly_limit: the most paid leave days a person may take in one calendar month (owner's
  rule: 2). Empty means no monthly limit.
- people_leave_adjustments: what the owner types into a leave balance on purpose: an opening balance at go-live or a
  correction. It is kept in half days (3 means 1.5 days) and may be negative. Everything else in a balance is calculated: the year's
  days from the policy, the days carried in from last year, comp-off days earned from approved time on a weekly off
  or holiday, and the days taken by approved leave (leave_requests.leave_type names the policy's leave type).

Salary stays in staff_salaries (time_models.StaffSalary), which is already dated and owner only. People reads it.
Every row here is written only by an approved ticket item (see people_rules.py).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class PersonProfile(Base):
    __tablename__ = 'people_profiles'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    employee_code: Mapped[str | None] = mapped_column(String(30), nullable=True, unique=True)
    employment_type: Mapped[str | None] = mapped_column(String(20), nullable=True)   # people_core.EMPLOYMENT_TYPES
    status: Mapped[str] = mapped_column(String(20), default='active')                # people_core.STATUSES
    last_working_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    emergency_contact_name: Mapped[str] = mapped_column(String(150), default='')
    emergency_contact_phone: Mapped[str] = mapped_column(String(20), default='')
    updated_by: Mapped[str] = mapped_column(String(100), default='')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PersonJob(Base):
    __tablename__ = 'people_jobs'
    __table_args__ = (UniqueConstraint('user_id', 'effective_from', name='ux_people_job_day'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    effective_from: Mapped[str] = mapped_column(String(10))
    designation: Mapped[str] = mapped_column(String(100), default='')
    department: Mapped[str] = mapped_column(String(100), default='')
    manager_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True, index=True)
    work_state: Mapped[str | None] = mapped_column(String(2), nullable=True)        # people_core.INDIA_STATES code
    work_location: Mapped[str] = mapped_column(String(120), default='')
    daily_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)        # None: the firm's working time a day
    reason: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LeavePolicy(Base):
    __tablename__ = 'people_leave_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    types: Mapped[list] = mapped_column(JSON)       # [{'name', 'yearly_days', 'carry_forward_max'}]
    monthly_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)   # v91: most paid leave days in a month
    created_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LeaveAdjustment(Base):
    """v91: an opening balance or a correction the owner adds to one leave type for one year. Rows are only added."""
    __tablename__ = 'people_leave_adjustments'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    year: Mapped[int] = mapped_column(Integer)
    leave_type: Mapped[str] = mapped_column(String(40))
    half_days: Mapped[int] = mapped_column(Integer)     # in half days (3 = 1.5 days), may be negative
    note: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
