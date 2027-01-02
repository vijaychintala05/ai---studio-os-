"""Portable SQL schema: PostgreSQL in deployment, SQLite for an instant local demo."""
from __future__ import annotations
import os
import re
import weakref
from sqlalchemy.sql.elements import TextClause
from sqlalchemy.dialects.postgresql import JSONB
from dotenv import load_dotenv
load_dotenv()
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import LargeBinary, create_engine, String, Integer, BigInteger, ForeignKey, Text, Boolean, DateTime, JSON, event, CheckConstraint, UniqueConstraint, Index
from sqlalchemy import text
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy import func
from sqlalchemy import inspect as sql_inspect, select as sql_select
from sqlalchemy.orm import DeclarativeBase, Mapped, column_property, mapped_column, sessionmaker, Session


def now():
    from .runtime_clock import utc_now
    return utc_now()

DB_URL = os.getenv("DATABASE_URL", "sqlite:///./data/studioos.db")
if DB_URL.startswith("sqlite:///./"):
    Path(DB_URL.removeprefix("sqlite:///./")).parent.mkdir(parents=True, exist_ok=True)
if DB_URL.startswith("sqlite"):
    engine = create_engine(DB_URL, connect_args={"check_same_thread": False}, pool_pre_ping=True)
else:
    engine = create_engine(
        DB_URL,
        connect_args={"options": "-c statement_timeout=30000"},
        pool_pre_ping=True,
        pool_size=int(os.getenv("STUDIOOS_DB_POOL_SIZE", "10") or "10"),
        max_overflow=int(os.getenv("STUDIOOS_DB_MAX_OVERFLOW", "20") or "20"),
        pool_recycle=1800,
    )
if DB_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_fk(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")

class Base(DeclarativeBase): pass

class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    client: Mapped[str] = mapped_column(String(200), default="")
    company_id: Mapped[int | None] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), index=True)
    stage: Mapped[str] = mapped_column(String(100), default="Planning")
    budget_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    client_phone: Mapped[str] = mapped_column(String(10),default='')
    location: Mapped[str] = mapped_column(String(200),default='')
    start_date: Mapped[str] = mapped_column(String(30),default='')
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    project_code: Mapped[str | None] = mapped_column(String(40))
    project_type: Mapped[str | None] = mapped_column(String(60))
    manager: Mapped[str | None] = mapped_column(String(150))
    end_date: Mapped[str | None] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    service_type: Mapped[str | None] = mapped_column(String(60))
    cost_centre: Mapped[str | None] = mapped_column(String(40))
    contract_value_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    contract_status: Mapped[str | None] = mapped_column(String(30), nullable=True, default="not_decided")
    budget_status: Mapped[str | None] = mapped_column(String(30), nullable=True, default="not_decided")
    approved_budget_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    budget_source_invoice_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)


class ProjectBudgetRevision(Base):
    """Append-only history of project budgets derived from approved client sales invoices."""
    __tablename__ = "project_budget_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    source_invoice_id: Mapped[int] = mapped_column(ForeignKey("sales_invoices.id"), index=True)
    previous_budget_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    new_budget_paise: Mapped[int] = mapped_column(BigInteger)
    basis: Mapped[str] = mapped_column(String(30), default="after_target_margin")
    margin_bps: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(Text, default="")
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("approval_tickets.id"), nullable=True)
    approved_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Task(Base):
    workflow_id: Mapped[int | None] = mapped_column(ForeignKey('work_workflows.id'))
    workflow_step: Mapped[str | None] = mapped_column(String(100))
    room: Mapped[str | None] = mapped_column(String(80))
    trade: Mapped[str | None] = mapped_column(String(80))
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(400))
    assignee: Mapped[str] = mapped_column(String(150), default="")
    # v122: the account the assignee text names, when exactly one does. Kept by _link_task_assignee below; the text stays
    # the record of who the task is for, and access still follows it (access.person_keys).
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    due_date: Mapped[str] = mapped_column(String(30), default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[str | None] = mapped_column(String(20))
    start_date: Mapped[str | None] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    task_type: Mapped[str] = mapped_column(String(40), default="general")
    visibility: Mapped[str] = mapped_column(String(20), default="project")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    collaborators: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    estimated_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checklist: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    review_requirement: Mapped[str] = mapped_column(String(30), default="none")
    reviewer: Mapped[str] = mapped_column(String(150), default="")
    client_reviewer: Mapped[str] = mapped_column(String(150), default="")
    review_stage: Mapped[str] = mapped_column(String(30), default="")
    review_history: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    attachments: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    links: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    recurrence: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    reminders: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    type_fields: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    branch: Mapped[str] = mapped_column(String(100), default="")
    revision_no: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskComment(Base):
    """Append-only, fingerprinted per-task discussion comment."""
    __tablename__ = "task_comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    author_name: Mapped[str | None] = mapped_column(String(150), nullable=True, default="")
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    mentions: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    chain_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RecordComment(Base):
    """A person's comment on one custom record (record_social.py). Never edited or removed."""
    __tablename__ = 'record_comments'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    author_name: Mapped[str] = mapped_column(String(150), default='')
    body: Mapped[str] = mapped_column(Text)
    mentions: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RecordFollow(Base):
    """One person following one record, so they are told when it changes. Their own preference; they can stop."""
    __tablename__ = 'record_follows'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RecordLock(Base):
    """Locking or unlocking one record. Append-only: the newest row says whether it is locked."""
    __tablename__ = 'record_locks'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), index=True)
    locked: Mapped[bool] = mapped_column(Boolean)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    by_name: Mapped[str] = mapped_column(String(150), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PrivateRecordNote(Base):
    """One person's own note on one record. No screen, export or AI shows it to anyone else (record_social.py)."""
    __tablename__ = 'private_record_notes'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'), primary_key=True)
    body: Mapped[str] = mapped_column(Text)          # encrypted with the server's key file when one is set
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TaskTemplate(Base):
    """Reusable studio task template grouped by project stage."""
    __tablename__ = "task_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(80), default="Design and planning", index=True)
    task_type: Mapped[str] = mapped_column(String(40), default="general")
    title: Mapped[str] = mapped_column(String(400))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default="Medium")
    review_requirement: Mapped[str] = mapped_column(String(30), default="none")
    checklist: Mapped[list | None] = mapped_column(JSON_TYPE, nullable=True)
    due_offset_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
class Cost(Base):
    __tablename__ = "costs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20)) # 'expense' incurred cost or 'commitment' PO not yet invoiced
    title: Mapped[str] = mapped_column(String(400))
    vendor: Mapped[str] = mapped_column(String(200), default="")
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    vendor_phone: Mapped[str] = mapped_column(String(10),default='')
    payment_mode: Mapped[str] = mapped_column(String(25), default='')
    expense_date: Mapped[str] = mapped_column(String(30), default='')
    gst_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    category: Mapped[str] = mapped_column(String(120),default='')
    # v0.9.4 (review C2): who entered it, so nobody but the Admin approves their own money entry.
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)

class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    cost_id: Mapped[int] = mapped_column(ForeignKey("costs.id"), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    idempotency_key: Mapped[str | None] = mapped_column(String(100),unique=True,nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    # v0.9.4 (review C2, H2)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)
    payment_mode: Mapped[str] = mapped_column(String(25), default='')
    paid_date: Mapped[str] = mapped_column(String(30), default='')

class SiteReport(Base):
    __tablename__ = "site_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    report_date: Mapped[str] = mapped_column(String(30), default='')   # v0.9.4 (review H2): the date the person gave

class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    relative_path: Mapped[str] = mapped_column(String(1500), unique=True)
    doc_type: Mapped[str] = mapped_column(String(32), default="file")
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Audit(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(100), default="prototype_user")
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(700))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    chain_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # v0.9.0 tamper evidence

class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[str] = mapped_column(String(70), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"),nullable=True,index=True)
    pending: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    memory_scope_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    memory_forgotten: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    title: Mapped[str | None] = mapped_column(String(80), nullable=True)         # the person's own name for it; empty: made from the first message
    pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Party(Base):
    """Business contacts separate from project/expense free-text fields."""
    __tablename__='parties'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True) # client or vendor
    name: Mapped[str] = mapped_column(String(200), index=True)
    phone: Mapped[str] = mapped_column(String(10), default='')
    email: Mapped[str] = mapped_column(String(120), default='')
    gstin: Mapped[str] = mapped_column(String(15), default='')
    pan: Mapped[str] = mapped_column(String(10), default='')
    gst_treatment: Mapped[str] = mapped_column(String(30), default='unregistered')
    state_code: Mapped[str] = mapped_column(String(2), default='')
    billing_address: Mapped[str] = mapped_column(String(300), default='')
    shipping_address: Mapped[str] = mapped_column(String(300), default='')
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    default_tds_section: Mapped[str] = mapped_column(String(16), default='')
    bank_account_name: Mapped[str] = mapped_column(String(120), default='')
    bank_ifsc: Mapped[str] = mapped_column(String(11), default='')
    bank_masked_number: Mapped[str] = mapped_column(String(40), default='')
    trade: Mapped[str] = mapped_column(String(120), default='')
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class FlexibleRecord(Base):
    """Reference-only proposed business record; NOT posted to the accounting ledger."""
    __tablename__='flexible_records'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_type: Mapped[str] = mapped_column(String(60), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    data: Mapped[dict] = mapped_column(JSON)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class Config(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    _legacy_value: Mapped[str] = mapped_column("value", String(500), default="")
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    @hybrid_property
    def value(self):
        return self.value_text if self.value_text is not None else self._legacy_value

    @value.setter
    def value(self, value):
        self.value_text = value
        if len(value) <= 500:
            self._legacy_value = value
        elif self._legacy_value is None:
            self._legacy_value = ""

    @value.expression
    def value(cls):
        return func.coalesce(cls.value_text, cls._legacy_value)

class SchemaSuggestion(Base):
    __tablename__ = "schema_suggestions"
    id: Mapped[int] = mapped_column(primary_key=True)
    idea: Mapped[str] = mapped_column(String(700))
    status: Mapped[str] = mapped_column(String(40), default="proposed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def init_db():
    """v0.16.0: with STUDIOOS_DB_ROLE=app the app connects as a role that owns nothing and cannot
    change the schema. The owner runs the upgrades first (python -m studioos.migrate); the app only
    checks that the schema is the version it expects."""
    from .migrations import apply_migrations, LATEST_VERSION
    if os.getenv('STUDIOOS_DB_ROLE', 'owner').strip().lower() == 'app':
        from sqlalchemy import text as _text
        with engine.connect() as conn:
            try:
                version = int(conn.execute(_text('SELECT COALESCE(MAX(version),0) FROM schema_migrations')).scalar() or 0)
            except Exception:
                version = 0
        if version < LATEST_VERSION:
            raise RuntimeError(f'The database schema is v{version}; this version needs v{LATEST_VERSION}. '
                               'Run the upgrade step as the database owner (python -m studioos.migrate, '
                               'which ops/start.sh and ops/upgrade.sh do) before starting the app.')
        return
    apply_migrations(engine)


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100),unique=True,index=True)
    display_name: Mapped[str] = mapped_column(String(150),default='')
    role: Mapped[str] = mapped_column(String(30),default='viewer')
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # v0.6.3 two-factor login (TOTP, RFC 6238). Secrets never leave the server
    # except once, at setup, to the account owner.
    totp_enabled: Mapped[bool] = mapped_column(Boolean,default=False)
    totp_secret: Mapped[str | None] = mapped_column(String(64),nullable=True)
    totp_pending_secret: Mapped[str | None] = mapped_column(String(64),nullable=True)
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger,nullable=True)
    totp_secret_enc: Mapped[str | None] = mapped_column(String(300),nullable=True)   # v35: encrypted copy (see secret_box.py)
    totp_pending_secret_enc: Mapped[str | None] = mapped_column(String(300),nullable=True)
    totp_pending_session_hash: Mapped[str | None] = mapped_column(String(64),nullable=True)
    recovery_code_hashes: Mapped[list | None] = mapped_column(JSON,nullable=True)
    email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(20))
    designation: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(100))
    joining_date: Mapped[str | None] = mapped_column(String(30))



def _link_task_assignee(connection, task):
    """Point the task at the one account its assignee text names; none, or two, leaves the link empty."""
    name = (task.assignee or '').strip().lower()
    found = []
    if name:
        for ident, username, display_name in connection.execute(sql_select(User.id, User.username, User.display_name)):
            if name in (username.strip().lower(), (display_name or '').strip().lower()):
                found.append(ident)
    task.assignee_id = found[0] if len(found) == 1 else None


@event.listens_for(Task, 'before_insert')
def _link_new_task(mapper, connection, task):
    _link_task_assignee(connection, task)


@event.listens_for(Task, 'before_update')
def _relink_changed_task(mapper, connection, task):
    if sql_inspect(task).attrs.assignee.history.has_changes():
        _link_task_assignee(connection, task)


class FieldRule(Base):
    """A form change committed from an approved request. Keep older rules for history."""

    __tablename__ = 'field_rules'
    id: Mapped[int] = mapped_column(primary_key=True)
    form: Mapped[str] = mapped_column(String(30), index=True)
    field: Mapped[str] = mapped_column(String(60))
    label: Mapped[str] = mapped_column(String(80))
    field_type: Mapped[str] = mapped_column(String(20))
    required: Mapped[bool] = mapped_column(Boolean)
    custom: Mapped[bool] = mapped_column(Boolean)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CustomFieldValue(Base):
    """An approved value for an owner-defined record field."""

    __tablename__ = 'custom_field_values'
    __table_args__ = (UniqueConstraint('form', 'record_id', 'field', name='ux_custom_field_value'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    form: Mapped[str] = mapped_column(String(30), index=True)
    record_id: Mapped[int] = mapped_column(Integer, index=True)
    field: Mapped[str] = mapped_column(String(60))
    value: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ProjectMember(Base):
    """v0.6.3: which staff may see and work on which project. Admin, manager and
    accounts roles see every project; other roles see only projects listed here."""
    __tablename__ = 'project_members'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'),index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'),index=True)
    added_by: Mapped[str] = mapped_column(String(100),default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    __table_args__ = (UniqueConstraint('project_id','user_id',name='ux_project_member'),)

class ProjectParty(Base):
    """An approved contact link with its original and removal tickets."""
    __tablename__ = 'project_parties'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    party_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    role: Mapped[str] = mapped_column(String(16))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    __table_args__ = (
        CheckConstraint("role IN ('vendor','consultant','contractor','co-client')", name='ck_project_party_role'),
        CheckConstraint('(removed_at IS NULL) = (removed_ticket_id IS NULL)', name='ck_project_party_removal'),
        Index('ux_project_party_active_role', 'project_id', 'party_id', 'role', unique=True,
              sqlite_where=text('removed_at IS NULL'), postgresql_where=text('removed_at IS NULL')),
    )

class LoginAttempt(Base):
    """v0.6.3: failed sign-ins, kept in the database so limits survive restarts."""
    __tablename__ = 'login_attempts'
    id: Mapped[int] = mapped_column(primary_key=True)
    key_type: Mapped[str] = mapped_column(String(10),index=True)   # 'user' or 'ip'
    key: Mapped[str] = mapped_column(String(120),index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now,index=True)

class LoginSession(Base):
    __tablename__ = 'login_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'),index=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    # v0.6.2: last request time, for the idle timeout (STUDIOOS_IDLE_MINUTES).
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True,default=now)

class FinancialAdjustment(Base):
    __tablename__ = 'financial_adjustments'
    id: Mapped[int] = mapped_column(primary_key=True)
    cost_id: Mapped[int] = mapped_column(ForeignKey('costs.id'),index=True)
    delta_paise: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(500))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class PaymentReversal(Base):
    __tablename__ = 'payment_reversals'
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey('payments.id'),unique=True)
    reason: Mapped[str] = mapped_column(String(500))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class ChatMessage(Base):
    """Lossless chat history; original input is never replaced by compaction."""
    __tablename__ = 'chat_messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'),index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'),index=True)
    speaker: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    memory_words: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    chain_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # v0.9.0 tamper evidence


class ChatCardToken(Base):
    __tablename__ = 'chat_card_tokens'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey('tasks.id'))
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'))
    review_fingerprints: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (CheckConstraint(
        '(task_id IS NULL AND ticket_id IS NOT NULL) OR (task_id IS NOT NULL AND ticket_id IS NULL)',
        name='ck_chat_card_token_target',
    ),)
    action: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatFeedback(Base):
    """A person's current rating for a reply in their own chat."""
    __tablename__ = 'chat_feedback'
    __table_args__ = (CheckConstraint("rating IN ('up', 'down')", name='ck_chat_feedback_rating'),)
    message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    rating: Mapped[str] = mapped_column(String(4))
    reason: Mapped[str] = mapped_column(String(300), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ChatRevision(Base):
    """An immutable link from a superseded exchange to its new reply."""
    __tablename__ = 'chat_revisions'
    old_reply_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), primary_key=True)
    old_user_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), unique=True)
    new_reply_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), unique=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)

class ChatFigureSnapshot(Base):
    """Display values and sources that accompanied a verified chat reply."""
    __tablename__ = 'chat_figure_snapshots'
    message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), primary_key=True)
    payload: Mapped[list[dict]] = mapped_column(JSON)

class ChatBlockSnapshot(Base):
    """Tables and charts the AI analyst showed with a reply, kept so a reopened conversation shows them again.
    ``scope`` is the person's access when it was shown; if it has changed the blocks are hidden, not re-served."""
    __tablename__ = 'chat_block_snapshots'
    message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64))
    payload: Mapped[list[dict]] = mapped_column(JSON)

class ChatAlertPreference(Base):
    """One person's opt-out and temporary snooze for a chat alert."""
    __tablename__ = 'chat_alert_preferences'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class ContextSummary(Base):
    """A derived digest, not the authoritative record."""
    __tablename__ = 'context_summaries'
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'),index=True)
    through_message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'))
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class WriteJournal(Base):
    __tablename__ = 'write_journal'
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(180),default='system')
    original_chat_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'),nullable=True,index=True)
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int | None] = mapped_column(Integer,nullable=True)
    operation: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class SchemaMigration(Base):
    __tablename__ = 'schema_migrations'
    version: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(String(200))
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class ApprovalTicket(Base):
    """Exactly one review ticket per chat session. No business state is stored here."""
    __tablename__ = 'approval_tickets'
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'),unique=True,index=True)
    submitter_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    summary: Mapped[str] = mapped_column(Text,default='')
    status: Mapped[str] = mapped_column(String(24),default='draft')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    # v0.9.0: the conversation as it stood when the ticket was saved ends at this message.
    committed_through_message_id: Mapped[int | None] = mapped_column(Integer,nullable=True)

class ApprovalTicketItem(Base):
    __tablename__ = 'approval_ticket_items'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'),index=True)
    item_type: Mapped[str] = mapped_column(String(40))
    before_data: Mapped[dict | None] = mapped_column(JSON,nullable=True)
    after_data: Mapped[dict] = mapped_column(JSON)
    flags: Mapped[list] = mapped_column(JSON,default=list)
    field_evidence: Mapped[dict] = mapped_column(JSON,default=dict)
    status: Mapped[str] = mapped_column(String(24),default='pending')
    decided_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    last_edited_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'),nullable=True)
    review_note: Mapped[str] = mapped_column(Text,default='')
    source_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class TicketRecordLink(Base):
    __tablename__ = 'ticket_record_links'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'),index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey('approval_ticket_items.id'),index=True)
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint('entity_type','entity_id',name='ux_ticket_record_entity'),)


class TicketRecordEvent(Base):
    """Repeatable provenance for creations, edits and reversals."""
    __tablename__='ticket_record_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'),index=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey('approval_ticket_items.id'),nullable=True,index=True)
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int] = mapped_column(Integer)
    operation: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class NewTypeInbox(Base):
    """Quarantined source evidence. Never treated as a business record or executed."""
    __tablename__ = 'new_type_inbox'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True, index=True)
    source_message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'))
    raw_payload: Mapped[dict] = mapped_column(JSON_TYPE)  # source exact, immutable by API
    attachments: Mapped[list] = mapped_column(JSON_TYPE, default=list)
    match_review: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    answers: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    questions: Mapped[list] = mapped_column(JSON_TYPE, default=list)
    proposed_design: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    state: Mapped[str] = mapped_column(String(32), default='parked')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class DataDictionaryEntry(Base):
    __tablename__ = 'data_dictionary_entries'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_name: Mapped[str] = mapped_column(String(120), index=True)
    field_name: Mapped[str] = mapped_column(String(120))
    field_type: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text)
    design_id: Mapped[int | None] = mapped_column(ForeignKey('schema_designs.id'), nullable=True)
    __table_args__ = (UniqueConstraint('entity_name', 'field_name', name='ux_dictionary_entity_field'),)

class ConnectorToken(Base):
    """v0.9.3: a personal access key for an AI connector (Claude, ChatGPT) to reach
    StudioOS through the MCP endpoint, acting as that person with their access only.
    Only a fingerprint of the key is stored; the key itself is shown once."""
    __tablename__ = 'connector_tokens'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(16))
    scope: Mapped[str] = mapped_column(String(20), default='read')        # read | read_draft
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class McpCall(Base):
    """v0.9.3: every connector request, for the Admin's review and for rate limits."""
    __tablename__ = 'mcp_calls'
    id: Mapped[int] = mapped_column(primary_key=True)
    token_id: Mapped[int | None] = mapped_column(ForeignKey('connector_tokens.id'), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    method: Mapped[str] = mapped_column(String(60), default='')
    tool: Mapped[str] = mapped_column(String(60), default='')
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[str] = mapped_column(String(300), default='')
    ip: Mapped[str] = mapped_column(String(120), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class RecordType(Base):
    """v0.9.0: a new kind of information, built from an Admin-approved design.
    Its records live in flexible_records (record_type = key) and are checked
    against the design on every save. No database structure is created."""
    __tablename__ = 'record_types'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    design: Mapped[dict] = mapped_column(JSON_TYPE)
    status: Mapped[str] = mapped_column(String(20), default='active')   # active | retired
    source_inbox_id: Mapped[int | None] = mapped_column(ForeignKey('new_type_inbox.id'), nullable=True)
    activated_by: Mapped[str] = mapped_column(String(100), default='')
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class SchemaDesign(Base):
    """Stage A: approved DESIGN ONLY. Nothing here runs SQL migrations."""
    __tablename__ = 'schema_designs'
    id: Mapped[int] = mapped_column(primary_key=True)
    inbox_id: Mapped[int] = mapped_column(ForeignKey('new_type_inbox.id'), unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    item_id: Mapped[int] = mapped_column(ForeignKey('approval_ticket_items.id'))
    design: Mapped[dict] = mapped_column(JSON_TYPE)
    status: Mapped[str] = mapped_column(String(32), default='approved_design_only')
    approved_by_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# ---- v0.9.8 universal runtime engine (one engine migration, no per-type DDL) ----
class UniversalRelationshipType(Base):
    __tablename__ = 'universal_relationship_types'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    # v0.11.0: a record type key, or 'system.task' / 'system.user' (links that start at a task or a
    # staff member), so this is no longer a foreign key to record_types; the engine checks it.
    source_type: Mapped[str] = mapped_column(String(60), nullable=False)
    target_type: Mapped[str] = mapped_column(String(60), nullable=False)  # record key, system.project, system.supplier
    inverse_label: Mapped[str] = mapped_column(String(120), default='')
    cardinality: Mapped[str] = mapped_column(String(10), default='many')  # one / many targets per source
    status: Mapped[str] = mapped_column(String(20), default='active')
    definition: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# v0.10.0: exactly one kind of target per link; a system target names its kind and id together.
EDGE_TARGET_CHECK=('(CASE WHEN target_record_id IS NULL THEN 0 ELSE 1 END + CASE WHEN target_project_id IS NULL THEN 0 ELSE 1 END'
    ' + CASE WHEN target_party_id IS NULL THEN 0 ELSE 1 END + CASE WHEN target_system_id IS NULL THEN 0 ELSE 1 END) = 1'
    ' AND ((target_system IS NULL) = (target_system_id IS NULL))')

EDGE_SOURCE_CHECK=('(CASE WHEN source_id IS NULL THEN 0 ELSE 1 END + CASE WHEN source_system_id IS NULL THEN 0 ELSE 1 END) = 1'
    ' AND ((source_system IS NULL) = (source_system_id IS NULL))')

class UniversalEdge(Base):
    __tablename__ = 'universal_edges'
    id: Mapped[int] = mapped_column(primary_key=True)
    relation_key: Mapped[str] = mapped_column(ForeignKey('universal_relationship_types.key'))
    source_id: Mapped[int | None] = mapped_column(ForeignKey('flexible_records.id'), nullable=True)
    # v0.11.0: a link may start at a task or a staff member ('task' | 'user' + its id) instead of a record.
    source_system: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_system_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_record_id: Mapped[int | None] = mapped_column(ForeignKey('flexible_records.id'), nullable=True)
    target_project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    target_party_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    # v0.10.0: staff, tasks and files as link targets ('user' | 'task' | 'document' + its id).
    target_system: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_system_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # v0.10.0: a link is removed by an approved ticket and kept for history, never deleted.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    __table_args__ = (CheckConstraint(EDGE_TARGET_CHECK,name='ck_universal_edge_target'),
                      CheckConstraint(EDGE_SOURCE_CHECK,name='ck_universal_edge_source'),
                      UniqueConstraint('relation_key','source_id','target_record_id','target_project_id','target_party_id',name='ux_universal_edge'),)

Index('ux_edge_rec',UniversalEdge.relation_key,UniversalEdge.source_id,UniversalEdge.target_record_id,
      unique=True,sqlite_where=UniversalEdge.target_record_id.is_not(None),
      postgresql_where=UniversalEdge.target_record_id.is_not(None))
Index('ux_edge_project',UniversalEdge.relation_key,UniversalEdge.source_id,UniversalEdge.target_project_id,
      unique=True,sqlite_where=UniversalEdge.target_project_id.is_not(None),
      postgresql_where=UniversalEdge.target_project_id.is_not(None))
Index('ux_edge_party',UniversalEdge.relation_key,UniversalEdge.source_id,UniversalEdge.target_party_id,
      unique=True,sqlite_where=UniversalEdge.target_party_id.is_not(None),
      postgresql_where=UniversalEdge.target_party_id.is_not(None))
Index('ux_edge_system',UniversalEdge.relation_key,UniversalEdge.source_id,UniversalEdge.target_system,UniversalEdge.target_system_id,
      unique=True,sqlite_where=UniversalEdge.target_system_id.is_not(None),
      postgresql_where=UniversalEdge.target_system_id.is_not(None))

# v0.11.0: uniqueness for links that start at a task or a staff member (one index per target kind).
for _name,_col in (('rec',UniversalEdge.target_record_id),('project',UniversalEdge.target_project_id),
                   ('party',UniversalEdge.target_party_id)):
    Index(f'ux_edge_ssrc_{_name}',UniversalEdge.relation_key,UniversalEdge.source_system,UniversalEdge.source_system_id,_col,
          unique=True,sqlite_where=(UniversalEdge.source_system_id.is_not(None)&_col.is_not(None)),
          postgresql_where=(UniversalEdge.source_system_id.is_not(None)&_col.is_not(None)))
Index('ux_edge_ssrc_system',UniversalEdge.relation_key,UniversalEdge.source_system,UniversalEdge.source_system_id,
      UniversalEdge.target_system,UniversalEdge.target_system_id,unique=True,
      sqlite_where=(UniversalEdge.source_system_id.is_not(None)&UniversalEdge.target_system_id.is_not(None)),
      postgresql_where=(UniversalEdge.source_system_id.is_not(None)&UniversalEdge.target_system_id.is_not(None)))

class UniversalMetadataVersion(Base):
    __tablename__ = 'universal_metadata_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    type_key: Mapped[str] = mapped_column(ForeignKey('record_types.key'))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('type_key','version',name='ux_universal_type_version'),)

class UniversalRecordRevision(Base):
    __tablename__ = 'universal_record_revisions'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    before_data: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    definition_version: Mapped[int] = mapped_column(Integer, default=1)
    after_data: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('record_id','version',name='ux_universal_record_version'),)

# Protected deterministic INR ledger: all money stored as integer paise.
class AccountingEntity(Base):
    __tablename__ = 'accounting_entities'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(180), unique=True)
    base_currency: Mapped[str] = mapped_column(String(3), default='INR')
    created_ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

class GLAccount(Base):
    __tablename__ = 'gl_accounts'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(180))
    kind: Mapped[str] = mapped_column(String(24))  # bank, expense, payable
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    posting_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__=(UniqueConstraint('entity_id','code',name='ux_gl_code_entity'),)

class AccountingPolicy(Base):
    __tablename__ = 'accounting_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), unique=True)
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    payable_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    policy_version: Mapped[int] = mapped_column(Integer, default=1)
    approval_ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

class RegisteredBank(Base):
    __tablename__ = 'registered_banks'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    display_name: Mapped[str] = mapped_column(String(150))
    masked_identifier: Mapped[str] = mapped_column(String(40), default='')
    gl_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), unique=True)
    kind: Mapped[str | None] = mapped_column(String(10), nullable=True, default='bank')   # v95: 'bank' or 'card'
    __table_args__=(UniqueConstraint('entity_id','display_name',name='ux_bank_name_entity'),)

class FinanceProjectCompany(Base):
    """Approved history of the company used for a project's site expenses."""
    __tablename__ = 'finance_project_companies'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

class FinancePettyCashAccount(Base):
    __tablename__ = 'finance_petty_cash_accounts'
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__ = (UniqueConstraint('entity_id', 'user_id', name='ux_petty_cash_entity_user'),)

class FinancePurchaseOrder(Base):
    __tablename__ = 'finance_purchase_orders'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'))
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    po_number: Mapped[str] = mapped_column(String(120))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_po_positive'))
    saved_status: Mapped[str] = mapped_column('status', String(20), default='approved')      # as approved; the row itself never changes
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('entity_id','po_number',name='ux_po_number_entity'),)


class FinancePoClosure(Base):
    """v127: an approved order that was cancelled (nothing came and nothing was billed) or closed (no more will come). Added once
    by an approved request and never edited; the order's own row stays as it was approved."""
    __tablename__ = 'finance_po_closures'
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey('finance_purchase_orders.id'), unique=True)
    outcome: Mapped[str] = mapped_column(String(20))            # cancelled | closed
    reason: Mapped[str] = mapped_column(String(400))
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey('finance_purchase_orders.id'), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))


# The one reader of an order's state, in Python and in SQL: approved, unless a closure says cancelled or closed.
FinancePurchaseOrder.status = column_property(func.coalesce(
    sql_select(FinancePoClosure.outcome).where(FinancePoClosure.po_id == FinancePurchaseOrder.id).correlate_except(FinancePoClosure).scalar_subquery(),
    FinancePurchaseOrder.saved_status))

class FinanceSupplierBill(Base):
    __tablename__ = 'finance_supplier_bills'
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey('finance_purchase_orders.id'))
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'))
    invoice_number: Mapped[str] = mapped_column(String(120))
    bill_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_bill_positive'))
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('entity_id','supplier_id','invoice_number',name='ux_bill_supplier_invoice'),)

class FinanceSupplierPayment(Base):
    __tablename__ = 'finance_supplier_payments'
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_bills.id'))
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0',name='ck_supplier_payment_positive'))
    payment_reference: Mapped[str] = mapped_column(String(120))
    payment_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    bank_reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__=(UniqueConstraint('bank_id','payment_reference',name='ux_bank_payment_reference'),)

class FinanceSupplierCashPayment(Base):
    __tablename__ = 'finance_supplier_cash_payments'
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_bills.id'), index=True)
    paid_through_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint(
        'amount_paise > 0', name='ck_supplier_cash_payment_positive'))
    payment_reference: Mapped[str] = mapped_column(String(120))
    payment_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__ = (UniqueConstraint('paid_through_id', 'payment_reference', name='ux_supplier_cash_reference'),)

class GLJournal(Base):
    __tablename__ = 'gl_journals'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    source_event: Mapped[str] = mapped_column(String(45))
    event_key: Mapped[str] = mapped_column(String(220), unique=True)
    source_id: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[int] = mapped_column(Integer, default=1)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    entry_date: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default='posted')

class GLLine(Base):
    __tablename__ = 'gl_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'))
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    side: Mapped[str] = mapped_column(String(6), CheckConstraint("side IN ('debit','credit')",name='ck_gl_side'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0',name='ck_gl_line_positive'))
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    party_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True, index=True)

class FinanceExpenseCategory(Base):
    """Approved versions of a company's named default expense accounts."""
    __tablename__ = 'finance_expense_categories'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    name: Mapped[str] = mapped_column(String(120))
    category_key: Mapped[str] = mapped_column(String(360))
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__ = (Index('ix_expense_categories_company_key', 'entity_id', 'category_key'),)


class FinanceExpense(Base):
    __tablename__ = 'finance_expenses'
    id: Mapped[int] = mapped_column(ForeignKey('approval_ticket_items.id'), primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), unique=True)
    date: Mapped[str] = mapped_column(String(10))
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'))
    no_vendor_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey('finance_expense_categories.id'), nullable=True)
    paid_through_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0'))
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), index=True)
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey('documents.id'))
    note: Mapped[str] = mapped_column(String(400))
    submitted_by_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    request_key: Mapped[str] = mapped_column(String(100))
    # v68: billable expenses (client, billable flag, mark-up, supplier invoice reference)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True, index=True)
    billable: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)
    markup_bps: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    reference_number: Mapped[str | None] = mapped_column(String(80), nullable=True, default='')
    # v69: itemised GST expenses (amount_paise stays total paid; tax_paise is Input GST inside it)
    tax_mode: Mapped[str | None] = mapped_column(String(10), nullable=True, default='none')
    tax_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=0)
    place_of_supply: Mapped[str | None] = mapped_column(String(2), nullable=True, default='')
    __table_args__ = (
        UniqueConstraint('submitted_by_id', 'request_key', name='ux_expense_submitter_request'),
        Index('ix_expenses_vendor_date', 'entity_id', 'vendor_id', 'date'),
    )


class FinanceExpenseLine(Base):
    """v69: one expense account line of an itemised Books expense. Append-only."""
    __tablename__ = 'finance_expense_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    expense_id: Mapped[int] = mapped_column(ForeignKey('finance_expenses.id'), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    description: Mapped[str] = mapped_column(String(250), default='')
    typed_paise: Mapped[int] = mapped_column(BigInteger)
    net_paise: Mapped[int] = mapped_column(BigInteger)
    tax_bps: Mapped[int] = mapped_column(Integer, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)


class FinanceExpenseBilling(Base):
    """v68: link between a billable Books expense and a client sales invoice. Append-only."""
    __tablename__ = 'finance_expense_billings'
    id: Mapped[int] = mapped_column(primary_key=True)
    expense_id: Mapped[int] = mapped_column(ForeignKey('finance_expenses.id'), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    billed_paise: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceDirectBill(Base):
    """Approved multi-line supplier bill entered directly or partially against a purchase order."""
    __tablename__ = 'finance_direct_bills'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    invoice_number: Mapped[str] = mapped_column(String(120))
    bill_date: Mapped[str] = mapped_column(String(10))
    due_date: Mapped[str] = mapped_column(String(10))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=0)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_direct_bill_positive'))
    taxable_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    igst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tds_section: Mapped[str] = mapped_column(String(16), default='')
    tds_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    supply_type: Mapped[str] = mapped_column(String(10), default='intra')
    rcm_kind: Mapped[str] = mapped_column(String(30), default='')      # v100: reverse charge kind; '' = none
    rcm_paise: Mapped[int] = mapped_column(BigInteger, default=0)      # v100: tax the buyer pays and claims back
    po_id: Mapped[int | None] = mapped_column(ForeignKey('finance_purchase_orders.id'), nullable=True, index=True)
    note: Mapped[str] = mapped_column(String(500), default='')
    attachment_id: Mapped[int | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'supplier_id', 'invoice_number', name='ux_direct_bill_supplier_invoice'),)


class FinanceDirectBillLine(Base):
    """Line belonging to an approved direct supplier bill."""
    __tablename__ = 'finance_direct_bill_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_direct_bills.id'), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    description: Mapped[str] = mapped_column(String(250), default='')
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_direct_bill_line_positive'))
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_rate_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # v101: the item from the firm's item and material list, and the quantity in thousandths (2.5 sqft is 2500), as on
    # quotes and invoices. `quantity` keeps the rounded whole number for older readers.
    item_id: Mapped[int | None] = mapped_column(ForeignKey('finance_items.id'), nullable=True, index=True)
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_bill_line_qty_milli'), nullable=True)


class FinanceItem(Base):
    """v101: one version of an item or material on the firm's list (18mm ply, hinges, cement), with its unit. Append-only:
    a rename, a unit change or retiring it is a new row with the same item_key; the newest row for a key is the item."""
    __tablename__ = 'finance_items'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    item_key: Mapped[str] = mapped_column(String(120), index=True)
    unit: Mapped[str] = mapped_column(String(20))
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceDirectBillAllocation(Base):
    """Approved allocation of a vendor advance or vendor credit against a direct supplier bill."""
    __tablename__ = 'finance_direct_bill_allocations'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_direct_bills.id'), index=True)
    source_kind: Mapped[str] = mapped_column(String(20))  # advance, cash_advance, vendor_credit
    source_id: Mapped[int] = mapped_column(Integer, index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_direct_bill_alloc_positive'))
    allocation_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceDirectBillPayment(Base):
    """Approved payment (bank or cash) against a direct supplier bill."""
    __tablename__ = 'finance_direct_bill_payments'
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_direct_bills.id'), index=True)
    paid_through_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    bank_id: Mapped[int | None] = mapped_column(ForeignKey('registered_banks.id'), nullable=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_direct_bill_payment_positive'))
    payment_reference: Mapped[str] = mapped_column(String(120))
    payment_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceTransfer(Base):
    """Approved internal transfer between two bank or cash accounts in the same company."""
    __tablename__ = 'finance_transfers'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    from_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    to_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_transfer_positive'))
    transfer_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120), default='')
    note: Mapped[str] = mapped_column(String(400), default='')
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceManualJournal(Base):
    """Approved multi-line manual journal entry."""
    __tablename__ = 'finance_manual_journals'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    entry_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120), default='')
    narration: Mapped[str] = mapped_column(String(400))
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_manual_journal_positive'))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceStaffAccount(Base):
    __tablename__ = 'finance_staff_accounts'
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__ = (UniqueConstraint('entity_id', 'user_id', name='ux_staff_account_company_user'),)


class FinanceStaffReimbursement(Base):
    __tablename__ = 'finance_staff_reimbursements'
    id: Mapped[int] = mapped_column(ForeignKey('approval_ticket_items.id'), primary_key=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey('finance_expenses.id'), index=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), unique=True)
    paid_through_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    submitted_by_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    payment_date: Mapped[str] = mapped_column(String(10))
    request_key: Mapped[str] = mapped_column(String(100))
    __table_args__ = (UniqueConstraint('submitted_by_id', 'request_key', name='ux_staff_payment_submitter_key'),)

class ClosedAccountingPeriod(Base):
    __tablename__ = 'closed_accounting_periods'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    year_month: Mapped[str] = mapped_column(String(7))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('entity_id','year_month',name='ux_closed_entity_month'),)

# v0.9.9: bounded runtime views and approved notification-only workflow rules.
# No user-defined Python, SQL, JS, shell, HTTP actions or accounting events.
class UniversalSavedView(Base):
    __tablename__ = 'universal_saved_views'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    type_key: Mapped[str] = mapped_column(ForeignKey('record_types.key'))
    title: Mapped[str] = mapped_column(String(120))
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

# v0.9.11: one-time engine metadata tables; no new tables for quotations,
# reports, formulas or new business vocabularies thereafter.
class UniversalCalculation(Base):
    __tablename__ = 'universal_calculations'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    type_key: Mapped[str] = mapped_column(ForeignKey('record_types.key'), index=True)
    title: Mapped[str] = mapped_column(String(120))
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class UniversalDocumentTemplate(Base):
    __tablename__ = 'universal_document_templates'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    type_key: Mapped[str] = mapped_column(ForeignKey('record_types.key'), index=True)
    title: Mapped[str] = mapped_column(String(120))
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# v0.9.12: append-only definition history and issued/withdrawn document events.
# Ordinary new document types/templates remain approved metadata, not new SQL tables.
class UniversalDocumentDefinitionRevision(Base):
    __tablename__ = 'universal_document_definition_revisions'
    id: Mapped[int] = mapped_column(primary_key=True)
    template_key: Mapped[str] = mapped_column(ForeignKey('universal_document_templates.key'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    __table_args__ = (UniqueConstraint('template_key','version',name='ux_document_definition_version'),
                      CheckConstraint('version >= 2',name='ck_document_definition_revision'))

class UniversalDocumentIssue(Base):
    """Frozen revision events. Previous snapshots are never modified or deleted."""
    __tablename__ = 'universal_document_issues'
    id: Mapped[int] = mapped_column(primary_key=True)
    template_key: Mapped[str] = mapped_column(ForeignKey('universal_document_templates.key'),index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'),index=True)
    revision: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20))  # issued or withdrawn
    snapshot: Mapped[dict] = mapped_column(JSON_TYPE)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    source_digest: Mapped[str] = mapped_column(String(64))
    previous_event_id: Mapped[int | None] = mapped_column(ForeignKey('universal_document_issues.id'),nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    __table_args__ = (UniqueConstraint('template_key','project_id','revision',name='ux_document_issue_revision'),
                      CheckConstraint('revision > 0',name='ck_document_issue_revision'),
                      CheckConstraint("state IN ('issued','withdrawn')",name='ck_document_issue_state'))

class UniversalWorkflow(Base):
    __tablename__ = 'universal_workflows'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    type_key: Mapped[str] = mapped_column(ForeignKey('record_types.key'))
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class UniversalWorkflowNotice(Base):
    __tablename__ = 'universal_workflow_notices'
    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_key: Mapped[str] = mapped_column(ForeignKey('universal_workflows.key'))
    record_id: Mapped[int] = mapped_column(ForeignKey('flexible_records.id'))
    record_version: Mapped[int] = mapped_column(Integer)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    message: Mapped[str] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    # v0.10.0: a rule may address its notice to the staff member a record names.
    for_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    __table_args__=(UniqueConstraint('workflow_key','record_id','record_version',name='ux_workflow_notice_once'),)


class UniversalReport(Base):
    """v0.10.0: an approved report definition (base type, filters, groups, measures). Data, never SQL."""
    __tablename__ = 'universal_reports'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    base: Mapped[str] = mapped_column(String(60))
    definition: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    pack_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UniversalPackInstall(Base):
    """v0.10.0: append-only record of a business pack installed by an approved Admin ticket."""
    __tablename__ = 'universal_pack_installs'
    id: Mapped[int] = mapped_column(primary_key=True)
    pack_key: Mapped[str] = mapped_column(String(60), index=True)
    version: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    contents: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    actor: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('pack_key','version',name='ux_pack_install_once'),)

# ---- v0.11.0 AI reader: call log, corrections, approved aliases (schema v22) ----
class AiCallLog(Base):
    """Append-only: one row per model call attempt (or refusal). Never holds prompts, replies or keys."""
    __tablename__ = 'ai_call_log'
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    purpose: Mapped[str] = mapped_column(String(40), default='reader')
    provider: Mapped[str] = mapped_column(String(30), default='')
    model: Mapped[str] = mapped_column(String(100), default='')
    prompt_bytes: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)       # estimated
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0)  # estimated, rounded up
    outcome: Mapped[str] = mapped_column(String(30), default='')        # ok | invalid | error | blocked_cap | off | no_price
    masked: Mapped[bool] = mapped_column(Boolean, default=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

class AiCorrection(Base):
    """Append-only: what the reader proposed for one detail and what the person chose instead."""
    __tablename__ = 'ai_corrections'
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type_key: Mapped[str] = mapped_column(String(60), default='')
    field_name: Mapped[str] = mapped_column(String(60), default='')
    field_type: Mapped[str] = mapped_column(String(20), default='')
    target: Mapped[str] = mapped_column(String(60), default='')
    source_text: Mapped[str] = mapped_column(Text, default='')
    proposed: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    chosen: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    ticket_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)

class NameAlias(Base):
    """Append-only: an Admin-approved other name ("Ravi bhai" -> a staff member, "Tower" -> a project)."""
    __tablename__ = 'name_aliases'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))           # staff | project | client | supplier | option
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type_key: Mapped[str] = mapped_column(String(60), default='')
    field_name: Mapped[str] = mapped_column(String(60), default='')
    option: Mapped[str] = mapped_column(String(70), default='')
    alias: Mapped[str] = mapped_column(String(80))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('kind','type_key','field_name','alias',name='ux_name_alias'),)

# ---- v0.12.0 saved dashboards and per-type layouts (schema v23) ----
class UniversalViewDefinition(Base):
    """Append-only: every approved version of a dashboard or a per-type layout. The newest version
    of a (kind, key) is the one in use; older ones stay as history."""
    __tablename__ = 'universal_view_definitions'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))            # dashboard | layout
    key: Mapped[str] = mapped_column(String(60))             # dashboard key, or the type key for a layout
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('kind','key','version',name='ux_view_definition_version'),)

# ---- v0.13.0 safe restructuring (schema v24) ----
class UniversalTypeChange(Base):
    """Append-only: one approved type change (or its undo) with every object exactly as it was
    before and after, so the undo can put back the same bytes."""
    __tablename__ = 'universal_type_changes'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    type_key: Mapped[str] = mapped_column(String(60), index=True)
    op: Mapped[str] = mapped_column(String(30))
    change: Mapped[dict] = mapped_column(JSON_TYPE)
    # text, not JSONB: PostgreSQL's JSONB reorders keys, and the undo must write back the same bytes
    before: Mapped[str] = mapped_column(Text)
    after: Mapped[str] = mapped_column(Text)
    impact: Mapped[dict] = mapped_column(JSON_TYPE)
    undo_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# ---- v0.14.0 intake (schema v25) ----
class IntakeItem(Base):
    """One thing that arrived (a file, a WhatsApp or e-mail message, a voice note). The original file
    is kept read-only on disk under its fingerprint; only the status and the draft link change."""
    __tablename__ = 'intake_items'
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))                 # upload | whatsapp | email | voice
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True)   # message id: the same message once
    sender: Mapped[str] = mapped_column(String(300), default='')
    sender_kind: Mapped[str] = mapped_column(String(20), default='')   # staff | client | supplier | '' (unknown)
    sender_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default='new', index=True)
    filename: Mapped[str] = mapped_column(String(200), default='')
    media_type: Mapped[str] = mapped_column(String(100), default='')
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default='')
    stored_path: Mapped[str] = mapped_column(String(500), default='')
    scan: Mapped[str] = mapped_column(String(20), default='')
    text: Mapped[str] = mapped_column(Text, default='')
    unsure_words: Mapped[list] = mapped_column(JSON_TYPE, default=list)
    engine: Mapped[str] = mapped_column(String(30), default='')
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    note: Mapped[str] = mapped_column(String(500), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

class IntakeImport(Base):
    """Append-only: the fingerprints of rows an approved import created (a re-import skips them)."""
    __tablename__ = 'intake_imports'
    id: Mapped[int] = mapped_column(primary_key=True)
    intake_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type_key: Mapped[str] = mapped_column(String(60), index=True)
    row_keys: Mapped[list] = mapped_column(JSON_TYPE)
    record_ids: Mapped[list] = mapped_column(JSON_TYPE)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# ---- v0.15.0 self-improvement (schema v26) ----
class ImproveSuggestion(Base):
    """A weekly suggestion with its evidence. Only status changes (open -> proposed / dismissed);
    a dismissed fingerprint is never suggested again."""
    __tablename__ = 'improve_suggestions'
    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(40), unique=True)
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300))
    evidence: Mapped[dict] = mapped_column(JSON_TYPE)
    proposal: Mapped[dict] = mapped_column(JSON_TYPE)
    status: Mapped[str] = mapped_column(String(20), default='open', index=True)
    week: Mapped[str] = mapped_column(String(10))
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class AskedQuestion(Base):
    """Append-only: a question someone asked and the report definition it became (for "asked often")."""
    __tablename__ = 'asked_questions'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(String(300))
    report: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

class JobRun(Base):
    """Append-only: every scheduled job run, for the self-check."""
    __tablename__ = 'job_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str] = mapped_column(String(40), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), default='ok')
    detail: Mapped[str] = mapped_column(String(500), default='')

class SummaryDelivery(Base):
    """Append-only: one summary prepared for one person (the in-app copy and where else it went)."""
    __tablename__ = 'summary_deliveries'
    id: Mapped[int] = mapped_column(primary_key=True)
    summary_key: Mapped[str] = mapped_column(String(60), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    period: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    channels: Mapped[dict] = mapped_column(JSON_TYPE)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__=(UniqueConstraint('summary_key','user_id','period',name='ux_summary_once'),)

class NotificationEvent(Base):
    """Append-only: one alert for one person (R1 notification core). Read state lives apart, so an event never changes."""
    __tablename__ = 'notification_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    urgency: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text, default='')
    link: Mapped[str] = mapped_column(String(200), default='')
    channel: Mapped[str] = mapped_column(String(20), default='inbox')
    held: Mapped[bool] = mapped_column(Boolean, default=False)
    deliver_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

class NotificationRead(Base):
    """Append-only: the moment one person read one alert."""
    __tablename__ = 'notification_reads'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey('notification_events.id'), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceReportingTag(Base):
    """v97: a reporting tag and its options (newest row per name wins). Append-only."""
    __tablename__ = 'finance_reporting_tags'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    name: Mapped[str] = mapped_column(String(60))
    options: Mapped[list] = mapped_column(JSON)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceJournalTag(Base):
    """v97: one option of one tag put on a posted entry (newest row per entry and tag wins). Append-only."""
    __tablename__ = 'finance_journal_tags'
    id: Mapped[int] = mapped_column(primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), index=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey('finance_reporting_tags.id'), index=True)
    option: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceFixedAsset(Base):
    """v98: a registered fixed asset. Append-only; depreciation is a separate row per month."""
    __tablename__ = 'finance_fixed_assets'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    name: Mapped[str] = mapped_column(String(150))
    purchase_date: Mapped[str] = mapped_column(String(10))
    cost_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('cost_paise > 0', name='ck_asset_cost_pos'))
    salvage_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    method: Mapped[str] = mapped_column(String(4))
    life_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rate_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    asset_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    accum_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAssetDepreciation(Base):
    """v98: one month of depreciation of one asset and the journal that posted it. Append-only."""
    __tablename__ = 'finance_asset_depreciations'
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey('finance_fixed_assets.id'), index=True)
    year_month: Mapped[str] = mapped_column(String(7))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('asset_id', 'year_month', name='ux_asset_dep_month'),)


class FinanceBankImportMapping(Base):
    """v100: the CSV column mapping last used for a bank account, so the next statement from that bank is mapped the same way for
    everyone. One row per bank; a preference, not money."""
    __tablename__ = 'finance_bank_import_mappings'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), unique=True)
    columns: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceJournalTemplate(Base):
    """v99: a person's saved manual-journal layout (accounts, sides and amounts), reused to draft a journal. A preference."""
    __tablename__ = 'finance_journal_templates'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    narration: Mapped[str] = mapped_column(String(400), default='')
    lines: Mapped[list] = mapped_column(JSON, default=list)
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAutoReversal(Base):
    """v99: a request that a posted manual journal be reversed by a new journal on a later date. On that day the app drafts the
    reversing journal for approval; it never posts by itself. A schedule, like a report schedule."""
    __tablename__ = 'finance_auto_reversals'
    id: Mapped[int] = mapped_column(primary_key=True)
    manual_journal_id: Mapped[int] = mapped_column(ForeignKey('finance_manual_journals.id'), unique=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    reverse_on: Mapped[str] = mapped_column(String(10), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceSavedReport(Base):
    """v96: a report a person saved (kind, filters). A preference, not a business record: the owner may change it."""
    __tablename__ = 'finance_saved_reports'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    shared_roles: Mapped[list] = mapped_column(JSON, default=list)
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceReportSchedule(Base):
    """v96: a saved report delivered as an in-app notice with a sign-in link (never figures). Preference-like."""
    __tablename__ = 'finance_report_schedules'
    id: Mapped[int] = mapped_column(primary_key=True)
    saved_report_id: Mapped[int] = mapped_column(ForeignKey('finance_saved_reports.id'), index=True)
    cadence: Mapped[str] = mapped_column(String(10))
    recipient_ids: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sent_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class NotificationPreference(Base):
    """One person's quiet hours (IST, whole hours). Defaults: 9 pm to 7 am."""
    __tablename__ = 'notification_preferences'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    quiet_start: Mapped[int] = mapped_column(Integer, default=21)
    quiet_end: Mapped[int] = mapped_column(Integer, default=7)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class PushSubscription(Base):
    """One phone or browser that agreed to receive alerts. Holds only the push service's address for it (no message text)."""
    __tablename__ = 'push_subscriptions'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)

class NotificationPush(Base):
    """Append-only: the moment a notice was handed to the push service (so it is never pushed twice)."""
    __tablename__ = 'notification_pushes'
    event_id: Mapped[int] = mapped_column(ForeignKey('notification_events.id'), primary_key=True)
    pushed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    reached: Mapped[bool] = mapped_column(Boolean, default=False)

class NotificationEmailChoice(Base):
    """One person's choice of which notices also come by email: off, important (Needs-action and Urgent) or all.
    No row means the default (important)."""
    __tablename__ = 'notification_email_choices'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    mode: Mapped[str] = mapped_column(String(20), default='important')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class NotificationEmail(Base):
    """Append-only: what happened when a notice was looked at for email (sent, not wanted, or could not be sent),
    so a notice is never emailed twice. Holds no address and no message text."""
    __tablename__ = 'notification_emails'
    event_id: Mapped[int] = mapped_column(ForeignKey('notification_events.id'), primary_key=True)
    handled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sent: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str] = mapped_column(String(40), default='')

class GoogleConnection(Base):
    """One person's connected Google account (google_connect.py): used to sign in and to fill their Google Calendar.
    Google's long-lived key is stored encrypted; `synced` remembers which calendar events were sent."""
    __tablename__ = 'google_connections'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    google_sub: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    google_email: Mapped[str] = mapped_column(String(200), default='')
    refresh_token_enc: Mapped[str] = mapped_column(Text, default='')
    calendar_id: Mapped[str] = mapped_column(String(200), default='')
    synced: Mapped[dict] = mapped_column(JSON, default=dict)
    problem: Mapped[str] = mapped_column(String(200), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class TodoistConnection(Base):
    """One person's connected Todoist (todoist_sync.py). Their token is stored encrypted; `synced` remembers which
    Todoist task belongs to which StudioOS task."""
    __tablename__ = 'todoist_connections'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    token_enc: Mapped[str] = mapped_column(Text, default='')
    synced: Mapped[dict] = mapped_column(JSON, default=dict)
    problem: Mapped[str] = mapped_column(String(200), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class UserProfile(Base):
    """What a person writes about themselves on "My profile" (profile_invite_routes.py)."""
    __tablename__ = 'user_profiles'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    address: Mapped[str] = mapped_column(String(500), default='')
    date_of_birth: Mapped[str] = mapped_column(String(10), default='')
    about: Mapped[str] = mapped_column(String(500), default='')
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    photo_type: Mapped[str] = mapped_column(String(20), default='')

class Invitation(Base):
    """An owner's email invitation. Only a fingerprint of the link is kept; used_at also marks a cancelled one."""
    __tablename__ = 'invitations'
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(String(150))
    role: Mapped[str] = mapped_column(String(30))
    created_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class PasswordReset(Base):
    """One emailed "set a new password" link (password_reset_routes.py). Only fingerprints are kept: of the link, and of the
    password it was asked to replace, so the link stops working if the password changes some other way."""
    __tablename__ = 'password_resets'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200))
    password_fingerprint: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class CalendarFeed(Base):
    """One person's private calendar link. Only a fingerprint (SHA-256) of the secret part of the link is kept,
    so the link cannot be read back from the database; making a new link replaces the old one."""
    __tablename__ = 'calendar_feeds'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class FinanceReversal(Base):
    """Append-only link between original and balanced corrective GL journals."""
    __tablename__ = 'finance_reversals'
    id: Mapped[int] = mapped_column(primary_key=True)
    original_journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'),unique=True)
    reversal_journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'),unique=True)
    reason: Mapped[str] = mapped_column(String(400))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class FinanceAdvancePolicy(Base):
    __tablename__ = 'finance_advance_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'),unique=True)
    advances_gl_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

class FinanceSupplierAdvance(Base):
    __tablename__ = 'finance_supplier_advances'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'))
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('amount_paise > 0',name='ck_advance_positive'))
    payment_reference: Mapped[str] = mapped_column(String(120))
    payment_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(120),unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'),nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    bank_reconciled: Mapped[bool] = mapped_column(Boolean,default=False)
    __table_args__=(UniqueConstraint('bank_id','payment_reference',name='ux_advance_bank_ref'),)

class FinanceAdvanceAllocation(Base):
    __tablename__ = 'finance_advance_allocations'
    id: Mapped[int] = mapped_column(primary_key=True)
    advance_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_advances.id'))
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_bills.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('amount_paise > 0',name='ck_advance_allocation_positive'))
    idempotency_key: Mapped[str] = mapped_column(String(120),unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'),nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))


class FinanceSupplierCashAdvance(Base):
    __tablename__ = 'finance_supplier_cash_advances'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'))
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    paid_through_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_cash_advance_positive'))
    payment_reference: Mapped[str] = mapped_column(String(120))
    payment_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__ = (UniqueConstraint('paid_through_id', 'payment_reference', name='ux_cash_advance_reference'),)


class FinanceCashAdvanceAllocation(Base):
    __tablename__ = 'finance_cash_advance_allocations'
    id: Mapped[int] = mapped_column(primary_key=True)
    advance_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_cash_advances.id'), index=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey('finance_supplier_bills.id'), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_cash_allocation_positive'))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

# v0.9.10: approved inventory/GRNI and independent bank-statement matching.
# Infrastructure is fixed and reusable; no SQL DDL occurs for a business material.
class FinanceInventoryPolicy(Base):
    __tablename__ = 'finance_inventory_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'),unique=True)
    inventory_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    grni_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))

class FinanceGoodsReceipt(Base):
    __tablename__ = 'finance_goods_receipts'
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey('finance_purchase_orders.id'),index=True)
    quantity: Mapped[int] = mapped_column(BigInteger,CheckConstraint('quantity > 0',name='ck_grn_quantity'))
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_grn_qty_milli'), nullable=True)   # v127: thousandths, see quantity.py
    unit_cost_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('unit_cost_paise > 0',name='ck_grn_cost'))
    total_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('total_paise > 0',name='ck_grn_total'))
    receipt_reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120),unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'),nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('po_id','receipt_reference',name='ux_grn_ref_po'),)

class FinanceMaterialIssue(Base):
    __tablename__ = 'finance_material_issues'
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey('finance_purchase_orders.id'),index=True)
    quantity: Mapped[int] = mapped_column(BigInteger,CheckConstraint('quantity > 0',name='ck_issue_quantity'))
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_issue_qty_milli'), nullable=True)   # v127: thousandths, see quantity.py
    amount_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('amount_paise > 0',name='ck_issue_amount'))
    issue_reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120),unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'),nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('po_id','issue_reference',name='ux_issue_ref_po'),)

class FinanceBankStatementLine(Base):
    __tablename__ = 'finance_bank_statement_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'),index=True)
    # Positive bank statement amount means bank inflow; negative means outflow.
    signed_amount_paise: Mapped[int] = mapped_column(BigInteger,CheckConstraint('signed_amount_paise <> 0',name='ck_statement_nonzero'))
    booking_date: Mapped[str] = mapped_column(String(10))
    statement_reference: Mapped[str] = mapped_column(String(120))
    # v107: the bank's own wording for the line (narration), when the file keeps it apart from the reference.
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    evidence_document_id: Mapped[int] = mapped_column(ForeignKey('documents.id'))
    evidence_sha256: Mapped[str] = mapped_column(String(64))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    __table_args__=(UniqueConstraint('bank_id','statement_reference',name='ux_stmt_bank_reference'),)

class FinanceBankReconciliation(Base):
    __tablename__ = 'finance_bank_reconciliations'
    id: Mapped[int] = mapped_column(primary_key=True)
    statement_line_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_statement_lines.id'),unique=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'),unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class FinanceBankRule(Base):
    """M2-5: Approved bank-feed suggestion rule (suggest-only, never auto-posts)."""
    __tablename__ = 'finance_bank_rules'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    bank_id: Mapped[int | None] = mapped_column(ForeignKey('registered_banks.id'), nullable=True, index=True)
    match_text: Mapped[str] = mapped_column(String(120))
    direction: Mapped[str] = mapped_column(String(10), CheckConstraint("direction IN ('outflow','inflow','any')", name='ck_bank_rule_direction'))
    suggested_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    suggested_party_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    suggested_project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    note: Mapped[str] = mapped_column(String(300), default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # v95: rules version 2. criteria is a list of {field, op, value}; None means the old single 'contains' rule.
    criteria: Mapped[list | None] = mapped_column(JSON, nullable=True)
    match_all: Mapped[bool] = mapped_column(Boolean, default=True)
    record_as: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankUnreconcile(Base):
    """M2-5: Append-only un-match event for a bank reconciliation with a required reason."""
    __tablename__ = 'finance_bank_unreconciliations'
    id: Mapped[int] = mapped_column(primary_key=True)
    reconciliation_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_reconciliations.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAttachment(Base):
    """M2-6: Append-only link between a stored document and any money entry."""
    __tablename__ = 'finance_attachments'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    target_kind: Mapped[str] = mapped_column(String(40), index=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey('documents.id'), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    note: Mapped[str] = mapped_column(String(250), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RecordAttachment(Base):
    """Approved link from a staged receipt to a Books record."""

    __tablename__ = 'record_attachments'
    __table_args__ = (
        UniqueConstraint('kind', 'record_id', 'intake_item_id', name='ux_record_attachment'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    record_id: Mapped[int] = mapped_column(Integer)
    intake_item_id: Mapped[int] = mapped_column(ForeignKey('intake_items.id'), index=True)
    ticket_item_id: Mapped[int] = mapped_column(ForeignKey('approval_ticket_items.id'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalesQuote(Base):
    """M3-0: Versioned client quote / estimate (append-only, never posts to the ledger)."""
    __tablename__ = 'sales_quotes'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    quote_number: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer, CheckConstraint('version >= 1', name='ck_sales_quote_ver'))
    quote_date: Mapped[str] = mapped_column(String(10))
    valid_until: Mapped[str] = mapped_column(String(10))
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('subtotal_paise > 0', name='ck_sales_quote_sub'))
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_sales_quote_tot'))
    note: Mapped[str] = mapped_column(String(400), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'quote_number', 'version', name='ux_sales_quote_ver'),)


class SalesQuoteLine(Base):
    """M3-0: Line item belonging to a versioned client quote."""
    __tablename__ = 'sales_quote_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey('sales_quotes.id'), index=True)
    description: Mapped[str] = mapped_column(String(250))
    sac_hsn: Mapped[str] = mapped_column(String(20), default='')
    quantity: Mapped[int] = mapped_column(Integer, CheckConstraint('quantity > 0', name='ck_quote_line_qty'))
    # v88: the quantity in thousandths, so 2.5 sqft is 2500. Empty on lines made before v88, which are whole numbers;
    # quantity above stays filled (the whole part, at least 1) so older readers still see a number.
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_quote_line_qty_milli'), nullable=True)
    rate_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('rate_paise > 0', name='ck_quote_line_rate'))
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=1800)
    line_total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('line_total_paise > 0', name='ck_quote_line_tot'))
    # v102: a discount on the line, in basis points (12.5% is 1250), with the rate before it. rate_paise stays the rate
    # after the discount, so totals, invoices and older readers are unchanged. Both empty when the line has no discount.
    discount_bps: Mapped[int | None] = mapped_column(Integer, CheckConstraint('discount_bps > 0 AND discount_bps < 10000', name='ck_quote_line_disc'), nullable=True)
    list_rate_paise: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('list_rate_paise > 0', name='ck_quote_line_list_rate'), nullable=True)


class SalesQuoteAcceptance(Base):
    """M3-0: Append-only acceptance event locking a quote against further revisions."""
    __tablename__ = 'sales_quote_acceptances'
    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey('sales_quotes.id'), unique=True)
    accepted_date: Mapped[str] = mapped_column(String(10))
    note: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalesInvoice(Base):
    """M3-1: Approved client sales invoice posted once to the GL."""
    __tablename__ = 'sales_invoices'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey('sales_quotes.id'), nullable=True)
    invoice_number: Mapped[str] = mapped_column(String(80))
    invoice_date: Mapped[str] = mapped_column(String(10))
    due_date: Mapped[str] = mapped_column(String(10))
    place_of_supply: Mapped[str] = mapped_column(String(40), default='Karnataka (29)')
    supply_type: Mapped[str] = mapped_column(String(10), CheckConstraint("supply_type IN ('intra','inter')", name='ck_sales_inv_supply'))
    ar_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('subtotal_paise > 0', name='ck_sales_inv_sub'))
    cgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    igst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    rounding_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_sales_inv_tot'))
    note: Mapped[str] = mapped_column(String(400), default='')
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'invoice_number', name='ux_sales_invoice_number'),)


class SalesInvoiceLine(Base):
    """M3-1: Line item belonging to an approved client sales invoice."""
    __tablename__ = 'sales_invoice_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    income_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    description: Mapped[str] = mapped_column(String(250))
    sac_hsn: Mapped[str] = mapped_column(String(20), default='')
    quantity: Mapped[int] = mapped_column(Integer, CheckConstraint('quantity > 0', name='ck_inv_line_qty'))
    # v88: the quantity in thousandths (2.5 sqft is 2500). Empty on lines made before v88, which are whole numbers.
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_inv_line_qty_milli'), nullable=True)
    rate_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('rate_paise > 0', name='ck_inv_line_rate'))
    taxable_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('taxable_paise > 0', name='ck_inv_line_taxable'))
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=1800)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    igst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    line_total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('line_total_paise > 0', name='ck_inv_line_tot'))


class SalesReceipt(Base):
    """M3-2: Approved client receipt against a sales invoice (with optional client TDS)."""
    __tablename__ = 'sales_receipts'
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    deposit_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    tds_account_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_sales_rec_amt'))
    tds_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    receipt_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class SalesAdvance(Base):
    """M3-2: Approved client retainer / advance posted to Client Advances liability."""
    __tablename__ = 'sales_advances'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    deposit_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    advance_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_sales_adv_amt'))
    receipt_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalesAdvanceAllocation(Base):
    """M3-2: Approved allocation applying a client advance to a sales invoice."""
    __tablename__ = 'sales_advance_allocations'
    id: Mapped[int] = mapped_column(primary_key=True)
    advance_id: Mapped[int] = mapped_column(ForeignKey('sales_advances.id'), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_sales_alloc_amt'))
    allocation_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceVendorCredit(Base):
    """M3-3: Approved vendor credit / purchase return posted once to the GL."""
    __tablename__ = 'finance_vendor_credits'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey('finance_direct_bills.id'), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    note_number: Mapped[str] = mapped_column(String(80))
    note_date: Mapped[str] = mapped_column(String(10))
    ap_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    tax_account_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True)
    # v88: when set, the tax is split in half: CGST to tax_account_id and SGST (the other half) to this account.
    sgst_account_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('taxable_paise > 0', name='ck_vc_taxable'))
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_vc_total'))
    reason: Mapped[str] = mapped_column(String(300))
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'supplier_id', 'note_number', name='ux_vendor_credit_no'),)


class SalesCreditNote(Base):
    """M3-3: Approved client credit note / sales return posted once to the GL."""
    __tablename__ = 'sales_credit_notes'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey('sales_invoices.id'), nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    note_number: Mapped[str] = mapped_column(String(80))
    note_date: Mapped[str] = mapped_column(String(10))
    ar_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    income_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    tax_account_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True)
    # v88: when set, the tax is split in half: CGST to tax_account_id and SGST (the other half) to this account.
    sgst_account_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('taxable_paise > 0', name='ck_scn_taxable'))
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_scn_total'))
    reason: Mapped[str] = mapped_column(String(300))
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'note_number', name='ux_sales_credit_note_no'),)


class FinanceTaxSetting(Base):
    """M3-4: Append-only company tax profile (GST state, GSTIN, TDS deductor flag)."""
    __tablename__ = 'finance_tax_settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    gstin: Mapped[str] = mapped_column(String(15), default='')
    state_code: Mapped[str] = mapped_column(String(2))
    tds_deductor_active: Mapped[bool] = mapped_column(Boolean, default=False)
    composition_scheme: Mapped[bool] = mapped_column(Boolean, default=False)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceRecurringEntry(Base):
    """M3-6: Approved recurring template (generates draft tickets only, never auto-posts)."""
    __tablename__ = 'finance_recurring_entries'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    entry_kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(120))
    cadence: Mapped[str] = mapped_column(String(20))
    next_run_date: Mapped[str] = mapped_column(String(10))
    payload_json: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAccountBudget(Base):
    """M3-6: Append-only monthly account budget (latest row per company/account/month wins)."""
    __tablename__ = 'finance_account_budgets'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), index=True)
    fiscal_year: Mapped[str] = mapped_column(String(12))
    year_month: Mapped[str] = mapped_column(String(7), index=True)
    budget_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('budget_paise > 0', name='ck_acc_budget_pos'))
    note: Mapped[str] = mapped_column(String(250), default='')
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)   # v100: a budget for one project; empty = the whole company
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# v87: five Books features that need their own rows. Every one is written only by an approved ticket, and nothing
# is edited or deleted: switching something off or undoing it is a new row.
class FinanceBankRuleStop(Base):
    """v87: An approved bank matching rule that was switched off. Append-only: the rule row stays as it was."""
    __tablename__ = 'finance_bank_rule_stops'
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_rules.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceRecurringEntryStop(Base):
    """v87: A recurring template that was stopped. Drafts it already made stay as they are; it makes no more."""
    __tablename__ = 'finance_recurring_entry_stops'
    id: Mapped[int] = mapped_column(primary_key=True)
    recurring_entry_id: Mapped[int] = mapped_column(ForeignKey('finance_recurring_entries.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalesClientRefund(Base):
    """v87: Money paid back to a client out of an unused retainer or a credit note not tied to an invoice."""
    __tablename__ = 'sales_client_refunds'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(20), CheckConstraint("source_kind IN ('advance','credit_note')", name='ck_client_refund_source'))
    source_id: Mapped[int] = mapped_column(Integer, index=True)
    paid_from_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_client_refund_amt'))
    refund_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceSupplierRefund(Base):
    """v87: Money a supplier paid back out of an unused advance or a supplier credit not tied to a bill."""
    __tablename__ = 'finance_supplier_refunds'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(20), CheckConstraint("source_kind IN ('advance','cash_advance','vendor_credit')", name='ck_supplier_refund_source'))
    source_id: Mapped[int] = mapped_column(Integer, index=True)
    received_into_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_supplier_refund_amt'))
    refund_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalesCreditNoteAllocation(Base):
    """v87: Part of a client credit note not tied to an invoice, applied to one of that client's invoices later.
    Like a supplier credit applied to a bill, it posts no journal: the credit note already lowered the receivable,
    and applying it only moves that credit onto one invoice. It is undone by a FinanceAllocationUndo row."""
    __tablename__ = 'sales_credit_note_allocations'
    id: Mapped[int] = mapped_column(primary_key=True)
    credit_note_id: Mapped[int] = mapped_column(ForeignKey('sales_credit_notes.id'), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_cn_alloc_amt'))
    allocation_date: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAllocationUndo(Base):
    """v87: Undoes a credit applied without a journal: a supplier credit applied to a bill (allocation_kind
    'direct_bill') or a client credit note applied to an invoice ('credit_note'). Append-only."""
    __tablename__ = 'finance_allocation_undos'
    id: Mapped[int] = mapped_column(primary_key=True)
    allocation_kind: Mapped[str] = mapped_column(String(20), CheckConstraint("allocation_kind IN ('direct_bill','credit_note')", name='ck_alloc_undo_kind'))
    allocation_id: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('allocation_kind', 'allocation_id', name='ux_alloc_undo'),)


# v88: writing off a bad debt and removing a monthly budget. Both are written only by an approved ticket and are
# never edited or deleted: a write-off is undone by a reversing journal, and a removed budget can be set again.
class SalesInvoiceWriteOff(Base):
    """v88: Part or all of what a client still owes on an invoice, written off as a bad debt
    (Dr bad debt expense, Cr Accounts Receivable)."""
    __tablename__ = 'sales_invoice_write_offs'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('sales_invoices.id'), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('parties.id'), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True)
    expense_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    amount_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('amount_paise > 0', name='ck_write_off_amt'))
    write_off_date: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(String(300))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceAccountBudgetClear(Base):
    """v88: A monthly account budget that was removed. Append-only: the budget rows stay as they were; the latest
    event for the company, account and month (a budget or a removal) decides what Budget vs actual shows."""
    __tablename__ = 'finance_account_budget_clears'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), index=True)
    year_month: Mapped[str] = mapped_column(String(7), index=True)
    reason: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceChartSettings(Base):
    """v91: how account codes are made for a company. Append-only: the newest row is the current rule."""
    __tablename__ = 'finance_chart_settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    auto_codes: Mapped[bool] = mapped_column(Boolean, default=True)
    require_code: Mapped[bool] = mapped_column(Boolean, default=False)
    code_series: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)   # account type -> {prefix, start, width}
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceAccountWatch(Base):
    """v91: an account a person keeps an eye on from Home. A personal preference, not a business record, so a person may
    add and remove their own rows without a ticket (at most 10 each)."""
    __tablename__ = 'finance_account_watches'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('user_id', 'account_id', name='ux_account_watch_user_account'),)

class FinanceDefaultAccount(Base):
    """v91: the account a company uses for a purpose (see chart_rules.ACCOUNT_PURPOSES). Append-only; the newest row
    for (company, purpose) wins and only applies to postings made after it was approved."""
    __tablename__ = 'finance_default_accounts'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    purpose: Mapped[str] = mapped_column(String(60), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceEntryMove(Base):
    """v91: one posted line that was moved to another account by a correcting journal. Append-only and unique on the
    original line, so a line can be moved only once; the history of both journals stays untouched."""
    __tablename__ = 'finance_entry_moves'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    original_line_id: Mapped[int] = mapped_column(ForeignKey('gl_lines.id'), unique=True)
    from_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), index=True)
    to_account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), index=True)
    correcting_journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), index=True)
    reason: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceBankMatch(Base):
    """v92: one approved match of several bank statement lines to several books entries (and up to five adjustments).
    Append-only; the old one-to-one table keeps its history. A match stands until a FinanceBankUnmatch row names it."""
    __tablename__ = 'finance_bank_matches'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    adjustment_journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True)
    note: Mapped[str] = mapped_column(String(300), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankMatchPart(Base):
    """v92: one statement line or one journal inside a match, with the amount it contributes (signed, bank side)."""
    __tablename__ = 'finance_bank_match_parts'
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_matches.id'), index=True)
    statement_line_id: Mapped[int | None] = mapped_column(ForeignKey('finance_bank_statement_lines.id'), nullable=True, index=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True, index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)


class FinanceBankUnmatch(Base):
    """v92: undo of one match, with the reason. Append-only; one per match."""
    __tablename__ = 'finance_bank_unmatches'
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_matches.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankLineExclusion(Base):
    """v95: a statement line set aside as wrong, duplicate or not ours. Append-only; the line itself is never deleted."""
    __tablename__ = 'finance_bank_line_exclusions'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), index=True)
    statement_line_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_statement_lines.id'), index=True)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankPeriodRec(Base):
    """v95: one reconciled bank period. While it stands nothing dated inside it may touch that bank's account."""
    __tablename__ = 'finance_bank_period_recs'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), index=True)
    date_from: Mapped[str] = mapped_column(String(10))
    date_to: Mapped[str] = mapped_column(String(10))
    statement_closing_paise: Mapped[int] = mapped_column(BigInteger)
    cleared_paise: Mapped[int] = mapped_column(BigInteger)
    evidence_document_id: Mapped[int | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankPeriodRecUndo(Base):
    """v95: undo of the latest reconciled period, with the reason."""
    __tablename__ = 'finance_bank_period_rec_undos'
    id: Mapped[int] = mapped_column(primary_key=True)
    period_rec_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_period_recs.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceDeposit(Base):
    """v95: several receipts held in Undeposited Funds banked together in one journal."""
    __tablename__ = 'finance_deposits'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), index=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), unique=True)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str] = mapped_column(String(300), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceDepositPart(Base):
    """v95: one receipt journal inside a deposit. A receipt is deposited once."""
    __tablename__ = 'finance_deposit_parts'
    id: Mapped[int] = mapped_column(primary_key=True)
    deposit_id: Mapped[int] = mapped_column(ForeignKey('finance_deposits.id'), index=True)
    receipt_journal_id: Mapped[int] = mapped_column(ForeignKey('gl_journals.id'), unique=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)


class FinanceBankAccess(Base):
    """v95: who may see one bank's lines. The newest row wins; no row means every finance role."""
    __tablename__ = 'finance_bank_access'
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey('registered_banks.id'), index=True)
    user_ids: Mapped[list] = mapped_column(JSON, default=list)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FinanceBankLineRestore(Base):
    """v95: puts an excluded line back. One per exclusion; append-only."""
    __tablename__ = 'finance_bank_line_restores'
    id: Mapped[int] = mapped_column(primary_key=True)
    exclusion_id: Mapped[int] = mapped_column(ForeignKey('finance_bank_line_exclusions.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(300))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# v0.9.14: chart of accounts in groups, approved posting recipes and text entries.
# Engine tables, created once: a new account, group or recipe is an approved ROW.
class GLAccountProfile(Base):
    """Where an account sits in the chart, and the words people use for it. Append-only:
    the newest row for an account is its current place, older rows are its history."""
    __tablename__ = 'gl_account_profiles'
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('gl_accounts.id'), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('gl_accounts.id'), nullable=True, index=True)
    is_group: Mapped[bool] = mapped_column(Boolean, default=False)
    nature: Mapped[str] = mapped_column(String(10), CheckConstraint("nature IN ('asset','liability','equity','income','expense')", name='ck_gl_profile_nature'))
    account_type: Mapped[str] = mapped_column(String(32), default='')
    description: Mapped[str] = mapped_column(String(300), default='')
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    child_kind: Mapped[str] = mapped_column(String(24), default='')
    aliases: Mapped[list] = mapped_column(JSON_TYPE, default=list)
    party_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    standard_key: Mapped[str] = mapped_column(String(60), default='')
    # v91: a name and display code that replace the account's own for people (the account row is never edited),
    # the purpose that makes it a system account, and the kind new postings use if its type was set by ticket.
    name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    display_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    system_key: Mapped[str] = mapped_column(String(60), default='')
    gl_kind: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # v102: a changed masked bank number (registered_banks is never edited), and posting allowed again for an
    # account opened as a group that is no longer one (gl_accounts is never edited). NULL means "as the account row says".
    masked_identifier: Mapped[str | None] = mapped_column(String(40), nullable=True)
    posting_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class FinanceStandardInstall(Base):
    __tablename__ = 'finance_standard_installs'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'))
    standard_key: Mapped[str] = mapped_column(String(60))
    version: Mapped[int] = mapped_column(Integer)
    definition_sha256: Mapped[str] = mapped_column(String(64))
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'standard_key', 'version', name='ux_standard_install_version'),)

class GLPostingRecipe(Base):
    """An approved mapping from a business event read from text to balanced journal lines.
    Validated as data (finance_text.check_standard); never executable code."""
    __tablename__ = 'gl_posting_recipes'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    key: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON_TYPE)
    standard_key: Mapped[str] = mapped_column(String(60), default='')
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('entity_id', 'key', 'version', name='ux_posting_recipe_version'),)

class FinanceTextEntry(Base):
    """A business event typed as text, posted through an approved recipe.
    The journal is the accounting record; this row keeps what was said and decided."""
    __tablename__ = 'finance_text_entries'
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey('accounting_entities.id'), index=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey('gl_posting_recipes.id'))
    slots: Mapped[dict] = mapped_column(JSON_TYPE)
    accounts: Mapped[dict] = mapped_column(JSON_TYPE)
    narration: Mapped[str] = mapped_column(String(300))
    total_paise: Mapped[int] = mapped_column(BigInteger, CheckConstraint('total_paise > 0', name='ck_text_entry_positive'))
    project_id: Mapped[int | None] = mapped_column(ForeignKey('projects.id'), nullable=True, index=True)
    party_id: Mapped[int | None] = mapped_column(ForeignKey('parties.id'), nullable=True)
    entry_date: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(60), default='')
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey('gl_journals.id'), nullable=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('approval_tickets.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

REVIEW_INDEX_COLUMNS = {
    'gl_lines': ('journal_id', 'account_id', 'project_id', 'supplier_id'),
    'gl_journals': ('entity_id', 'ticket_id'),
    'finance_supplier_bills': ('po_id',),
    'finance_supplier_payments': ('bill_id', 'journal_id'),
    'finance_advance_allocations': ('bill_id',),
    'approval_tickets': ('submitter_id',),
    'approval_ticket_items': ('status', 'decided_by'),
    'audit_events': ('action',),
}
REVIEW_INDEXES = tuple(
    Index(f'ix_{table}_{column}', Base.metadata.tables[table].c[column])
    for table, columns in REVIEW_INDEX_COLUMNS.items()
    for column in columns
)
WORK_HISTORY_TABLES = ('project_delivery_versions', 'project_baselines', 'project_budget_revisions', 'task_comments', 'work_transition_log', 'time_entry_log', 'view_spec_versions',
                       'site_snag_events', 'site_check_answers', 'drawing_use_log', 'drawing_pins', 'drawing_pin_reviews', 'drawing_lineups', 'photo_markups',
                       'people_checkins', 'people_checkin_decisions')


@event.listens_for(Session, 'before_flush')
def _protect_posted_journals(session, _context, _instances):
    # No service or generic API can ORM-edit/delete posted financial history.
    for obj in list(session.dirty) + list(session.deleted):
        if getattr(obj, '__tablename__', None) in WORK_HISTORY_TABLES and (
            obj in session.deleted or session.is_modified(obj, include_collections=False)
        ):
            raise PermissionError('Work history is immutable')
        if isinstance(obj,(GLJournal,GLLine,FinanceReversal,UniversalWorkflowNotice,FinanceAdvancePolicy,FinanceInventoryPolicy,FinanceBankStatementLine,FinanceBankReconciliation,GLAccountProfile,FinanceStandardInstall,GLPostingRecipe,FinancePettyCashAccount,FinanceChartSettings,FinanceDefaultAccount,FinanceEntryMove,FinanceBankMatch,FinanceBankMatchPart,FinanceBankUnmatch,FinanceBankLineExclusion,FinanceBankLineRestore,FinanceBankPeriodRec,FinanceBankPeriodRecUndo,FinanceDeposit,FinanceDepositPart,FinanceBankAccess,FinanceReportingTag,FinanceJournalTag,FinanceFixedAsset,FinanceAssetDepreciation)):
            raise PermissionError('Posted journal history is immutable; use an approved reversing journal')
        if isinstance(obj, (FinanceExpense, FinanceExpenseCategory, FinanceStaffAccount, FinanceStaffReimbursement, FinanceProjectCompany, FinanceDirectBillLine, FinanceDirectBillAllocation)):
            raise PermissionError('Posted expense history is immutable; use an approved reversing journal')
    for obj in list(session.deleted):
        if isinstance(obj,(FinanceTextEntry,FinanceDirectBill,FinanceDirectBillPayment,FinanceTransfer,FinanceManualJournal)):raise PermissionError('Posted bills and text entries are never deleted; reverse the journal instead')
    for obj in list(session.dirty):
        if isinstance(obj,(FinanceTextEntry,FinanceDirectBill,FinanceDirectBillPayment,FinanceTransfer,FinanceManualJournal)) and session.is_modified(obj,include_collections=False):
            from sqlalchemy import inspect as _inspect
            changed={a.key for a in _inspect(obj).attrs if a.history.has_changes()}
            if changed-{'journal_id'} or any(x is not None for x in (_inspect(obj).attrs.journal_id.history.deleted or ())):
                raise PermissionError('A posted text entry cannot be changed; reverse it instead')

# Capture mutations of business tables in the SAME database transaction.
# Chat and auth/session updates are recorded separately. Failing the journal
# write rolls back the business mutation; no detached best-effort file logs.
_TRACKED = frozenset({
    'accounting_entities', 'accounting_policies', 'budget_breaches', 'client_chat_messages', 'client_contacts', 'client_conversation_proofs', 'client_decisions', 'client_login_codes',
    'client_sessions', 'closed_accounting_periods',
    'cost_rates', 'costs', 'data_dictionary_entries', 'documents', 'finance_advance_allocations',
    'finance_advance_policies', 'finance_bank_reconciliations', 'finance_bank_statement_lines', 'finance_expenses',
    'finance_goods_receipts', 'finance_inventory_policies', 'finance_material_issues', 'finance_po_closures', 'finance_po_lines',
    'finance_expense_categories', 'finance_items', 'finance_direct_bill_allocations',
    'finance_petty_cash_accounts', 'finance_project_companies', 'finance_purchase_orders', 'finance_reversals', 'finance_standard_installs', 'finance_supplier_advances',
    'finance_staff_accounts', 'finance_staff_reimbursements', 'finance_supplier_cash_advances', 'finance_cash_advance_allocations',
    'finance_supplier_bills', 'finance_supplier_payments', 'finance_supplier_cash_payments', 'finance_text_entries', 'financial_adjustments',
    'flexible_records', 'gl_account_profiles', 'gl_accounts', 'gl_journals', 'gl_lines', 'gl_posting_recipes',
    'intake_imports', 'legal_holds', 'name_aliases', 'parties', 'party_tax_profiles', 'payment_reversals',
    'payments', 'period_area_locks', 'portal_activity', 'portal_activity_reads', 'project_baselines', 'project_budget_revisions', 'project_chat_messages', 'project_members', 'project_parties', 'project_portals', 'project_schedule_settings',
    'project_pins', 'project_stages', 'record_comments', 'record_locks', 'project_updates', 'projects', 'record_types', 'registered_banks', 'schema_designs', 'schema_suggestions',
    'site_reports', 'project_widget_order', 'snag_photos', 'staff_salaries', 'task_comments', 'task_estimates', 'task_links', 'task_structure', 'task_templates', 'tasks', 'tax_rules',
    'ticket_record_events', 'ticket_record_links', 'time_entries', 'time_entry_log', 'universal_calculations',
    'universal_document_definition_revisions', 'universal_document_issues', 'universal_document_templates',
    'universal_edges', 'universal_metadata_versions', 'universal_pack_installs', 'universal_record_revisions',
    'universal_relationship_types', 'universal_reports', 'universal_saved_views', 'universal_type_changes',
    'universal_view_definitions', 'universal_workflow_notices', 'universal_workflows', 'view_spec_versions',
    'view_specs', 'work_budgets', 'work_deletions', 'work_holidays', 'work_leave', 'work_templates',
    'work_transition_log', 'work_workflows', 'project_areas', 'project_classifications', 'project_delivery_versions',
    'people_teams', 'people_team_members', 'people_profiles', 'people_jobs', 'people_leave_policies', 'people_leave_adjustments', 'people_attendance_corrections',
    'finance_direct_bills',
    'finance_direct_bill_lines',
    'finance_direct_bill_payments',
    'finance_transfers',
    'finance_manual_journals',
    'finance_bank_rules',
    'finance_bank_unreconciliations',
    'finance_attachments',
    'sales_quotes',
    'sales_quote_lines',
    'sales_quote_acceptances',
    'sales_invoices',
    'sales_invoice_lines',
    'sales_receipts',
    'sales_advances',
    'sales_advance_allocations',
    'finance_vendor_credits',
    'sales_credit_notes',
    'finance_tax_settings',
    'finance_recurring_entries',
    'finance_account_budgets',
    'finance_bank_rule_stops', 'finance_recurring_entry_stops', 'sales_client_refunds', 'finance_supplier_refunds',
    'sales_credit_note_allocations', 'finance_allocation_undos',
    'sales_invoice_write_offs', 'finance_account_budget_clears', 'finance_items',
    'finance_chart_settings', 'finance_default_accounts', 'finance_entry_moves', 'finance_bank_matches', 'finance_bank_match_parts', 'finance_bank_unmatches', 'finance_bank_line_exclusions', 'finance_bank_line_restores',
    'finance_bank_period_recs', 'finance_bank_period_rec_undos', 'finance_deposits', 'finance_deposit_parts', 'finance_bank_access',
    'finance_reporting_tags', 'finance_journal_tags', 'finance_fixed_assets', 'finance_asset_depreciations',
    'field_rules',
    'custom_field_values',
    'record_attachments',
    'finance_expense_billings',
    'finance_expense_lines',
    'project_milestones', 'drawing_revisions', 'project_rfis', 'boq_items', 'leave_requests',
    'site_settings', 'site_snags', 'site_snag_events', 'site_check_templates', 'site_checks', 'site_check_answers',
    'site_report_details', 'site_report_workers', 'site_report_lines', 'site_photos',
    'drawing_site_use', 'drawing_use_log', 'drawing_pins', 'drawing_pin_reviews', 'drawing_lineups', 'photo_markups',
    'announcements', 'announcement_acks',
    'people_checkins', 'people_checkin_evidence', 'people_checkin_decisions',
})
# These existing routes write access controls, append-only conversations,
# reminders, or indexed file metadata. Each exception names its table and route.
_API_OPERATIONAL_WRITES = {
    'project_members': (r'api:PUT /api/projects/[0-9]+/members',),
    'project_portals': (r'api:PUT /api/portal/[0-9]+',),
    'client_contacts': (
        r'api:POST /api/portal/[0-9]+/contacts',
        r'api:PATCH /api/portal/[0-9]+/contacts/[0-9]+',
    ),
    'client_sessions': (r'api:PATCH /api/portal/[0-9]+/contacts/[0-9]+',),
    'project_chat_messages': (r'api:POST /api/projects/[0-9]+/chat',),
    'task_comments': (r'api:POST /api/tasks/[0-9]+/comments',),
    'client_chat_messages': (r'api:POST /api/portal/[0-9]+/chat',),
    'portal_activity_reads': (r'api:POST /api/portal/[0-9]+/inbox/seen',),
    'universal_workflow_notices': (r'api:GET /api/graph/notices', r'api:POST /api/graph/rules/run'),
    'documents': (r'api:POST /api/documents/index-nas',),
    'project_widget_order': (r'api:PUT /api/projects/preferences/widget-order',),
    # A person's own pin, and their written update on a project. The AI can write neither.
    'project_pins': (r'api:PUT /api/projects/[0-9]+/pin',),
    'project_updates': (r'api:POST /api/projects/[0-9]+/updates',),
    # A person's own comment on a record. The AI can write none.
    # The Admin locks or unlocks a record on screen. The AI cannot.
    'record_locks': (r'api:PUT /api/universal/records/[a-z0-9_]+/[0-9]+/lock',),
    'record_comments': (r'api:POST /api/universal/records/[a-z0-9_]+/[0-9]+/comments',),
    'snag_photos': (r'api:POST /api/snags/[0-9]+/photos', r'api:POST /api/site/photos'),
    'site_photos': (r'api:POST /api/site/photos',),
    'photo_markups': (r'api:POST /api/site/(photos|markups)',),
    # A message the Admin writes and sends themself, and each person's "Got it". The AI can write neither.
    'announcements': (r'api:POST /api/announcements(/[0-9]+/(remind|recall))?',),
    # A person's own check-in, and the Admin's decision on it. The AI can write neither.
    'people_checkins': (r'api:POST /api/attendance/check-in',),
    'people_checkin_evidence': (r'api:POST /api/attendance/check-in',),
    'people_checkin_decisions': (r'api:POST /api/attendance/decide',),
    'announcement_acks': (r'api:POST /api/announcements/[0-9]+/got-it',),
    # Work management: day-to-day site and studio records written by the person at the screen, with an audit entry each.
    'project_milestones': (r'api:(POST|PATCH) /api/work-mgmt/milestones(/[0-9]+)?',),
    'drawing_revisions': (r'api:(POST|PATCH) /api/work-mgmt/drawings(/[0-9]+)?',),
    'project_rfis': (r'api:(POST|PATCH) /api/work-mgmt/rfis(/[0-9]+)?',),
    'boq_items': (r'api:(POST|PATCH) /api/work-mgmt/boq(/[0-9]+)?',),
    'leave_requests': (r'api:(POST|PATCH) /api/work-mgmt/leave(/[0-9]+)?',),
}


_INSERT_ONLY = ('record_locks', 'record_comments', 'project_updates', 'snag_photos', 'site_photos', 'photo_markups', 'people_checkins', 'people_checkin_evidence', 'people_checkin_decisions')   # evidence: a photo is added by its route, never changed or removed by it


def _requires_ticket(table, origin, ai_origin, *, inserting):
    if table not in _TRACKED:
        return False
    if ai_origin or (table in _INSERT_ONLY and not inserting):
        return True
    return not any(
        re.fullmatch(route, origin) for route in _API_OPERATIONAL_WRITES.get(table, ())
    )


@event.listens_for(Session, 'before_flush')
def _prevent_unapproved_ai_business_writes(session, flush_context, instances):
    """Backend ORM gate: chat or AI sessions cannot mutate business rows.

    AI and API business writes need an approved item in the same ticket.
    Existing operational API writes are allowed only on their named routes.
    """
    origin=str(session.info.get('write_source',''))
    ai_origin=session.info.get('ai_origin') or origin.startswith(('chat','ai:'))
    api_write=origin.startswith('api:')
    if not ai_origin and not api_write:return
    changed=[x for x in list(session.new)+list(session.dirty)+list(session.deleted)
             if _requires_ticket(getattr(type(x), '__tablename__', None), origin, ai_origin,
                                 inserting=x in session.new)
             and (x in session.new or x in session.deleted or session.is_modified(x,include_collections=False))]
    if not changed:return
    if not session.info.get('ticket_commit') or not session.info.get('ticket_item_id'):
        raise PermissionError('AI cannot mutate business records without an approved ticket item'if ai_origin else 'Business records require an approved ticket item')
    item=session.get(ApprovalTicketItem,session.info['ticket_item_id'])
    if item is None or item.status!='approved' or item.ticket_id != session.info.get('ticket_id'):
        raise PermissionError('Ticket item approval missing or invalid')

_REPORT_INDEX_DDL=re.compile(
    r"\s*CREATE INDEX IF NOT EXISTS ix_fr_[0-9a-f]{20} ON flexible_records \((?:\(data ->> '[a-z][a-z0-9_]*'\)|json_extract\(data, '\$\.[a-z][a-z0-9_]*'\))\) WHERE record_type = '[a-z][a-z0-9_]*' AND deleted_at IS NULL\s*")

def _is_report_index_ddl(session,statement)->bool:
    """v0.15.2: the single backend-owned DDL shape (a report speed-up index), allowed only while the
    report-approval code holds the flag. Every other statement stays blocked by both SQL guards."""
    return session.info.get('report_index_ddl') is True and bool(_REPORT_INDEX_DDL.fullmatch(str(statement)))

@event.listens_for(Session, 'do_orm_execute')
def _guard_ai_sql_execution(orm_execute_state):
    """Also block session.execute() INSERT/UPDATE/DELETE bypassing ORM flush."""
    session=orm_execute_state.session
    origin=str(session.info.get('write_source',''))
    if not (session.info.get('ai_origin') or origin.startswith(('chat','ai:'))):return
    statement=orm_execute_state.statement
    # An approved ticket's ORMs use regular flush; no raw SQL writes are allowed.
    if orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete:
        raise PermissionError('AI session direct DML is forbidden; use approved ticket items')
    if isinstance(statement,TextClause) and not _is_report_index_ddl(session,statement) and re.search(r'\b(INSERT|UPDATE|DELETE|REPLACE|MERGE|CREATE|DROP|ALTER|TRUNCATE)\b',str(statement),re.I):
        raise PermissionError('AI session raw SQL writes and DDL are forbidden')

@event.listens_for(Session, 'after_begin')
def _bind_session_to_connection(session, transaction, connection):
    # Protect even Connection.exec_driver_sql() invoked from a Session transaction.
    connection.info['_studioos_active_session']=weakref.ref(session)

@event.listens_for(engine, 'before_cursor_execute')
def _block_ai_core_sql_writes(conn, cursor, statement, parameters, context, executemany):
    ref=conn.info.get('_studioos_active_session')
    session=ref() if ref else None
    if session is None or not session.in_transaction():return
    src=str(session.info.get('write_source',''))
    ai=session.info.get('ai_origin') or src.startswith(('ai:','chat'))
    api_write=src.startswith('api:')
    if not ai and not api_write:return
    ddl=re.match(r'^\s*(?:CREATE|DROP|ALTER|TRUNCATE)\b',statement,re.I)
    if ddl and ai:
        # v0.15.1: the one exception is the report speed-up index, made by the approved-ticket code itself
        # (graph_query.ensure_report_indexes) from keys that passed the strict key check.
        if _is_report_index_ddl(session,statement):
            return
        raise PermissionError('AI context may not execute database DDL')
    change=re.match(r'^\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+["`]?([\w]+)',statement,re.I)
    if change and _requires_ticket(change.group(2).lower(), src, ai,
                                   inserting=change.group(1).upper().startswith('INSERT')):
        if not (session.info.get('ticket_commit') and session.info.get('ticket_item_id')):
            raise PermissionError('SQL-level gate: business write requires an approved ticket item')
        item=session.get(ApprovalTicketItem,session.info['ticket_item_id'])
        if not item or item.status!='approved' or item.ticket_id!=session.info.get('ticket_id'):
            raise PermissionError('SQL-level gate: unapproved ticket item')

@event.listens_for(Session, 'after_flush')
def _transactional_write_journal(session, flush_context):
    if session.info.get('_journal_in_progress'):
        return
    changes=[]
    for op,items in (('insert',session.new),('update',session.dirty),('delete',session.deleted)):
        for obj in list(items):
            if getattr(type(obj), '__tablename__', None) not in _TRACKED: continue
            if op=='update' and not session.is_modified(obj,include_collections=False): continue
            changes.append((op,obj))
    if not changes:return
    session.info['_journal_in_progress']=True
    try:
        for op,obj in changes:
            session.add(WriteJournal(source=session.info.get('write_source','backend'),
                original_chat_message_id=session.info.get('source_message_id'),
                entity_type=obj.__class__.__name__.lower(),entity_id=getattr(obj,'id',None),operation=op))
    finally:
        session.info['_journal_in_progress']=False

def record_is_locked(db, record_id) -> bool:
    with db.no_autoflush:
        return bool(db.scalar(sql_select(RecordLock.locked).where(RecordLock.record_id == record_id)
                              .order_by(RecordLock.id.desc()).limit(1)))


@event.listens_for(Session, 'before_flush')
def _keep_locked_records(session, flush_context, instances):
    """A locked record cannot be changed or removed by any path, approved change requests included."""
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, FlexibleRecord) and (obj in session.deleted or session.is_modified(obj, include_collections=False)):
            if record_is_locked(session, obj.id):
                raise ValueError(f'Record #{obj.id} is locked. The Admin can unlock it first.')


def add_audit(db, action, entity_type, entity_id, description, actor='system'):
    db.add(Audit(actor=actor,action=action, entity_type=entity_type, entity_id=entity_id, description=description))


# ---- v0.9.0 tamper-evident chain on chat messages and audit entries ----------
from . import chain as _chain
_CHAINED_MODELS = {ChatMessage: 'chat_messages', Audit: 'audit_events'}

def current_lock_transaction(session):
    # Locks acquired inside a savepoint can be released by its rollback.
    return getattr(session,'get_nested_transaction',lambda:None)() or session.get_transaction()


def lock_history_chain(session):
    """One transaction-scoped chain lock, also taken before ticket/domain locks.

    PostgreSQL retains this advisory lock until commit/rollback. Never reuse a
    remembered lock for a different transaction, or after a failed acquisition.
    """
    conn=session.connection()
    if conn.dialect.name!='postgresql':return
    transaction=current_lock_transaction(session)
    if transaction is not None and session.info.get('_history_chain_lock_transaction') is transaction:return
    conn.exec_driver_sql('SELECT pg_advisory_xact_lock(46201905)')
    session.info['_history_chain_lock_transaction']=transaction


@event.listens_for(Session, 'before_flush')
def _chain_lock(session, flush_context, instances):
    """Serialize chained inserts on PostgreSQL so two writers never fork the chain."""
    if any(type(o) in _CHAINED_MODELS for o in session.new):
        lock_history_chain(session)

@event.listens_for(Session, 'after_flush')
def _chain_collect(session, flush_context):
    # Only rows INSERTED by this flush are fingerprinted; older rows are never touched.
    new = [o for o in session.new if type(o) in _CHAINED_MODELS]
    if new:
        session.info.setdefault('_chain_new', []).extend(new)

@event.listens_for(Session, 'after_flush_postexec')
def _chain_hash(session, flush_context):
    pending = [o for o in session.info.pop('_chain_new', []) if o.chain_hash is None]
    if not pending:
        return
    conn = session.connection()
    for model, table in _CHAINED_MODELS.items():
        rows = sorted((o for o in pending if type(o) is model), key=lambda o: o.id)
        if not rows:
            continue
        previous = conn.execute(text(f'SELECT chain_hash FROM {table} WHERE id < :i AND chain_hash IS NOT NULL ORDER BY id DESC LIMIT 1'),
                                {'i': rows[0].id}).scalar()
        for o in rows:
            o.chain_hash = _chain.row_hash(table, previous, {k: getattr(o, k) for k in _chain.CHAINED[table]})
            previous = o.chain_hash

@event.listens_for(Session, 'before_flush')
def _chain_frozen(session, flush_context, instances):
    """A fingerprinted message or audit entry can never be edited afterwards."""
    from sqlalchemy import inspect as _inspect
    for o in session.dirty:
        table = _CHAINED_MODELS.get(type(o))
        if not table:
            continue
        state = _inspect(o)
        hashed = state.attrs.chain_hash.history
        was_hashed = (hashed.deleted and hashed.deleted[0]) or (not hashed.added and o.chain_hash)
        if not was_hashed:
            continue
        changed = [k for k in (*_chain.CHAINED[table], 'chain_hash') if state.attrs[k].history.has_changes()]
        if changed:
            raise PermissionError(f'{table} #{o.id} is part of the permanent record and cannot be changed ({", ".join(changed)})')

@event.listens_for(Session, 'before_flush')
def _chain_no_delete(session, flush_context, instances):
    for o in session.deleted:
        if type(o) in _CHAINED_MODELS:
            raise PermissionError('Conversation and audit history cannot be deleted')


# v0.17 work rules tables (schema v28). Imported last so the tables register on Base.
from . import work_models as _work_models  # noqa: E402,F401
from . import time_models as _time_models  # noqa: E402,F401  (v0.18, schema v29)
from . import period_models as _period_models  # noqa: E402,F401  (v0.20, schema v30)
from . import budget_models as _budget_models  # noqa: E402,F401  (v0.21, schema v31)
from . import taxdata as _taxdata  # noqa: E402,F401  (v0.22 foundation, schema v32)
from . import po_models as _po_models  # noqa: E402,F401  (PO line detail, schema v33)
from . import viewspec_models as _viewspec_models  # noqa: E402,F401  (UI-1, schema v34)
from . import projectchat as _projectchat  # noqa: E402,F401  (project chat, schema v36)
from . import snag_photos as _snag_photos  # noqa: E402,F401  (snag photos, schema v37)
from . import client_portal_models as _client_portal_models  # noqa: E402,F401  (client portal, schema v51)
from . import sitework_models as _sitework_models  # noqa: E402,F401  (site work, schema v108)
from . import work_mgmt_models as _work_mgmt_models  # noqa: E402,F401  (work management suite, schema v72)
from . import passkey_models as _passkey_models  # noqa: E402,F401  (passkeys, schema v73)
from . import people_models as _people_models  # noqa: E402,F401  (People tab, schema v89, v91 and v92)
from . import attendance_models as _attendance_models  # noqa: E402,F401  (phone check-in, schema v112)
from . import announcement_models as _announcement_models  # noqa: E402,F401  (messages to everyone, schema v111)
from . import ai_turn_models as _ai_turn_models  # noqa: E402,F401  (AI chat V2 turns, drafts and reply sources, schema v103)
