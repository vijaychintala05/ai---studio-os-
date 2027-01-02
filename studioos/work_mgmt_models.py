"""Work management models (schema v72): milestones, drawing revisions (with send-for-revision assignee),
RFIs & submittals, BOQ quantity progress (integer paise), and leave/holiday requests."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


# ---- Governed lists for these records: the ONE definition. The screens' checks (work_mgmt_routes), the AI context
# (ontology_context) and ONTOLOGY.md read them from here.
MILESTONE_STATUSES = ('planned', 'in_progress', 'done', 'delayed')
DRAWING_DISCIPLINES = ('Architecture', 'Structural', 'MEP', 'Interior', 'Landscape', 'Site', 'Other')
# Owner decision D4 (9 Dec 2026): milestone phase is a governed list. Older milestones keep the free text they were saved with.
MILESTONE_PHASES = ('Concept', 'Design', 'GFC', 'Execution', 'Handover', 'Other')
DRAWING_STATUSES = ('draft', 'in_review', 'revision_requested', 'approved', 'issued_gfc')
RFI_KINDS = ('rfi', 'submittal')
RFI_STATUSES = ('open', 'answered', 'approved', 'closed')
# The one list of units: BOQ items and the Books item and material list both use it, so a bill and a BOQ line
# measure the same thing the same way.
BOQ_UNITS = ('sqft', 'rft', 'sqm', 'cum', 'bags', 'nos', 'kg', 'lot', 'sheets', 'litres', 'sets', 'm')
from .time_rules_core import LEAVE_KINDS  # noqa: E402  the one list: leave, sick, holiday, other
LEAVE_STATUSES = ('pending', 'approved', 'rejected', 'cancelled')


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectMilestone(Base):
    __tablename__ = 'project_milestones'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    title: Mapped[str] = mapped_column(String(200))
    phase: Mapped[str] = mapped_column(String(80), default='Design')
    start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    target_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default='planned')
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    depends_on_id: Mapped[int | None] = mapped_column(ForeignKey('project_milestones.id'), nullable=True)
    stage_id: Mapped[int | None] = mapped_column(ForeignKey('project_stages.id'), nullable=True)   # v114: progress and finish come from this stage's tasks
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DrawingRevision(Base):
    __tablename__ = 'drawing_revisions'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    drawing_no: Mapped[str] = mapped_column(String(80), index=True)
    title: Mapped[str] = mapped_column(String(240))
    discipline: Mapped[str] = mapped_column(String(60), default='Architecture')
    revision: Mapped[str] = mapped_column(String(30), default='R0')
    status: Mapped[str] = mapped_column(String(30), default='draft')
    send_for_revision: Mapped[bool] = mapped_column(Boolean, default=False)
    revision_assignee_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    # The file the revision is about: a project document from the Documents library, or a link to it (one is required to send for revision).
    document_id: Mapped[int | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    file_link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ProjectRfi(Base):
    __tablename__ = 'project_rfis'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    rfi_no: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(30), default='rfi')  # rfi | submittal
    title: Mapped[str] = mapped_column(String(240))
    question: Mapped[str | None] = mapped_column(Text, nullable=True)                                # v127: what is asked, in full
    answer_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)           # v127: who must answer
    status: Mapped[str] = mapped_column(String(30), default='open')
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    response: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class BoqItem(Base):
    __tablename__ = 'boq_items'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    item_code: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(240))
    unit: Mapped[str] = mapped_column(String(30), default='sqft')
    planned_qty: Mapped[float] = mapped_column(Float, default=0.0)
    completed_qty: Mapped[float] = mapped_column(Float, default=0.0)
    rate_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LeaveRequest(Base):
    __tablename__ = 'leave_requests'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(30), default='leave')  # LEAVE_KINDS
    from_date: Mapped[str] = mapped_column(String(10))
    to_date: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text, default='')
    status: Mapped[str] = mapped_column(String(30), default='pending')
    leave_type: Mapped[str | None] = mapped_column(String(40), nullable=True)   # v91: the People leave policy's type
    half_day: Mapped[str | None] = mapped_column(String(10), nullable=True)     # v92: 'first' or 'second' half of a one-day leave
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
