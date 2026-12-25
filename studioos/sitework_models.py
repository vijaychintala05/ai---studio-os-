"""Site work (schema v108): the switch for each project, what a snag needs beyond its record, checklists, the daily report's own
fields, and photos of checks and reports. A snag itself stays one `work_issue` record; nothing here is a second copy of it."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now

# The governed lists, defined once; the screens get them from GET /api/site/home.
SNAG_STEPS = ('started', 'fixed', 'sent_back', 'verified', 'reopened')
CHECK_RESULTS = ('pass', 'fail', 'na')
REPORT_LINE_KINDS = ('today', 'tomorrow')
PLAN_OUTCOMES = ('done', 'partly', 'not_done')
SITE_PHOTO_OWNERS = ('report', 'check')
MARK_SHAPES = ('arrow', 'circle', 'box', 'line', 'text')
PIN_DECISIONS = ('same', 'move', 'leave')
PIN_SCALE = 100_000        # a pin's place is a share of the page, in whole hundred-thousandths from the top left


class SiteSetting(Base):
    """Site work is on for every project; a row here is a manager's own choice, so only a saved "off" switches it off."""
    __tablename__ = 'site_settings'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class SiteSnag(Base):
    """Beside a `work_issue` record: where it is, who caused it, who fixed it and who checked the fix."""
    __tablename__ = 'site_snags'
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    detail: Mapped[str] = mapped_column(Text, default='')
    place: Mapped[str] = mapped_column(String(170), default='')
    trade: Mapped[str] = mapped_column(String(80), default='')
    contractor_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default='')     # '', 'check' or 'report'
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_item: Mapped[int | None] = mapped_column(Integer, nullable=True)   # the line of the checklist
    fixed_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteSnagEvent(Base):
    """Append-only: every step a snag went through, who took it and why."""
    __tablename__ = 'site_snag_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    step: Mapped[str] = mapped_column(String(12))
    note: Mapped[str] = mapped_column(Text, default='')
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SiteCheckTemplate(Base):
    """One version of a checklist. A changed list is a new version, so a finished check always shows the lines it was done with."""
    __tablename__ = 'site_check_templates'
    __table_args__ = (UniqueConstraint('name_key', 'version', name='ux_site_check_template_version'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name_key: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(80))
    trade: Mapped[str] = mapped_column(String(80), default='')
    items: Mapped[list] = mapped_column(JSON, default=list)
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SiteCheck(Base):
    __tablename__ = 'site_checks'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey('site_check_templates.id'))
    place: Mapped[str] = mapped_column(String(170), default='')
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SiteCheckAnswer(Base):
    """Append-only: the newest answer for a line counts, the older ones stay as history."""
    __tablename__ = 'site_check_answers'
    id: Mapped[int] = mapped_column(primary_key=True)
    check_id: Mapped[int] = mapped_column(ForeignKey('site_checks.id'), index=True)
    item_no: Mapped[int] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(String(4))
    note: Mapped[str] = mapped_column(String(300), default='')
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SiteReportDetail(Base):
    """The daily report's separate fields. The report itself is still one `site_reports` row whose note holds the same words, so every
    screen, search and chat answer that reads reports keeps working."""
    __tablename__ = 'site_report_details'
    __table_args__ = (Index('ux_site_report_replaces', 'replaces_id', unique=True),)
    report_id: Mapped[int] = mapped_column(ForeignKey('site_reports.id'), primary_key=True)
    work_done: Mapped[str] = mapped_column(Text)
    people: Mapped[int] = mapped_column(Integer)
    materials: Mapped[str] = mapped_column(Text, default='')
    problems: Mapped[str] = mapped_column(Text, default='')
    tomorrow: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    plan_date: Mapped[str | None] = mapped_column(String(10), nullable=True)          # the day the plan is for, usually the next working day
    no_work_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    replaces_id: Mapped[int | None] = mapped_column(Integer, nullable=True)           # the report this one corrects


class SiteReportWorker(Base):
    """How many people of one trade (and contractor) were on site that day. `SiteReportDetail.people` is the sum of these rows."""
    __tablename__ = 'site_report_workers'
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey('site_reports.id'), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey('project_areas.id'), nullable=True)
    trade: Mapped[str] = mapped_column(String(80), default='')
    contractor_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    count: Mapped[int] = mapped_column(Integer)


class SiteReportLine(Base):
    """One piece of work: done today, or planned for the next working day. A `today` line that answers a planned line names it in
    `plan_line_id` and says how it went; a `tomorrow` line names the planned line it was carried over from."""
    __tablename__ = 'site_report_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey('site_reports.id'), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey('project_areas.id'), nullable=True)
    trade: Mapped[str] = mapped_column(String(80), default='')
    room_id: Mapped[int | None] = mapped_column(ForeignKey('project_areas.id'), nullable=True)
    place: Mapped[str] = mapped_column(String(170), default='')
    task_id: Mapped[int | None] = mapped_column(ForeignKey('tasks.id'), nullable=True)
    needs_task: Mapped[bool] = mapped_column(Boolean, default=False)
    workers_needed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    materials_needed: Mapped[str] = mapped_column(Text, default='')
    plan_line_id: Mapped[int | None] = mapped_column(ForeignKey('site_report_lines.id'), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(10), default='')
    reason: Mapped[str] = mapped_column(Text, default='')


class SitePhoto(Base):
    """A photo of a report or a checklist line. Snag photos stay in `snag_photos`; all three share one store and one daily limit."""
    __tablename__ = 'site_photos'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    owner_kind: Mapped[str] = mapped_column(String(10))
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    item_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    sha256: Mapped[str] = mapped_column(String(64))
    media_type: Mapped[str] = mapped_column(String(20))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    filename: Mapped[str] = mapped_column(String(120), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DrawingSiteUse(Base):
    """The one revision of each drawing number the site works from. The unique rule is in the database, so two can never be in use."""
    __tablename__ = 'drawing_site_use'
    __table_args__ = (UniqueConstraint('project_id', 'drawing_key', name='ux_drawing_site_use'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    drawing_key: Mapped[str] = mapped_column(String(80))
    drawing_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'))
    issued_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DrawingUseLog(Base):
    """Append-only: which revision was marked for site use, when, by whom, and which one it replaced."""
    __tablename__ = 'drawing_use_log'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    drawing_key: Mapped[str] = mapped_column(String(80))
    drawing_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'))
    replaced_id: Mapped[int | None] = mapped_column(ForeignKey('drawing_revisions.id'), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DrawingPin(Base):
    """Append-only: a snag's place on one page of one revision. A pin never moves by itself: on a newer revision a person decides, and that
    makes a new pin which names the one it came from."""
    __tablename__ = 'drawing_pins'
    __table_args__ = (UniqueConstraint('drawing_id', 'record_id', name='ux_drawing_pin_snag'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    drawing_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'), index=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), index=True)
    page: Mapped[int] = mapped_column(Integer)
    x: Mapped[int] = mapped_column(Integer)
    y: Mapped[int] = mapped_column(Integer)
    carried_from_id: Mapped[int | None] = mapped_column(ForeignKey('drawing_pins.id'), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DrawingPinReview(Base):
    """Append-only: what a person decided about an older pin when a newer revision came into use."""
    __tablename__ = 'drawing_pin_reviews'
    __table_args__ = (UniqueConstraint('pin_id', 'drawing_id', name='ux_drawing_pin_review'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    pin_id: Mapped[int] = mapped_column(ForeignKey('drawing_pins.id'), index=True)
    drawing_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'), index=True)
    decision: Mapped[str] = mapped_column(String(5))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DrawingLineup(Base):
    """Append-only: the two points a person marked on both revisions so a shifted or resized sheet lies on the older one. The newest counts."""
    __tablename__ = 'drawing_lineups'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    drawing_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'), index=True)      # the older revision
    other_id: Mapped[int] = mapped_column(ForeignKey('drawing_revisions.id'))                     # the newer one
    page: Mapped[int] = mapped_column(Integer, default=1)
    other_page: Mapped[int] = mapped_column(Integer, default=1)
    points: Mapped[list] = mapped_column(JSON, default=list)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PhotoMarkup(Base):
    """Append-only: arrows, circles and words drawn over a photo. The photo itself is never changed; the newest drawing is shown. Places are
    whole numbers where the photo is 1000 wide and `height` high."""
    __tablename__ = 'photo_markups'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    photo_kind: Mapped[str] = mapped_column(String(10))       # 'snag' (snag_photos) or 'site' (site_photos)
    photo_id: Mapped[int] = mapped_column(Integer, index=True)
    height: Mapped[int] = mapped_column(Integer)
    shapes: Mapped[list] = mapped_column(JSON, default=list)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
