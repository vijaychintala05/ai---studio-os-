"""AI chat V2 tables (schema v102), all new and additive. See CHAT_V2_PLAN.md.

None of these tables holds business state, so none is in ``_TRACKED``. A business record is still created only by committing
an approved ticket item. They hold the chat's own working state:

* ``ai_turns``: one row per request the person sent. ``UNIQUE(user_id, client_request_id)`` makes a retried send return the same
  turn. The conversation history stays in the hash-chained ``chat_messages``; a turn only points at its two messages.
* ``ai_turn_events``: the ordered events a phone replays after a dropped connection. A transport buffer, not history, so finished
  turns' events may be deleted after the retention period (the owner decides it). Never chained.
* ``ai_drafts`` and ``ai_draft_versions``: a draft's id, owner, version and expiry, and a snapshot with its review fingerprint
  for each version. A draft is still an ``approval_ticket_items`` row; ``ticket_item_id`` links the two.
* ``chat_message_sources``: which resource each assistant reply read, so the reply can be hidden when access to it is lost.
  ``resource_id`` 0 means "no single record" (a ``scope`` row holds the coarse scope hash instead); ``resource_key`` names a
  resource that has no number (for example a finance area).

The lists of allowed status and kind values below are checked in code, NOT by database CHECK constraints: a CHECK on a list that
will grow cannot be changed on an existing database without rebuilding the table, so upgraded and fresh databases would drift.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .db import JSON_TYPE, Base, now

TURN_STATUSES = ('queued', 'running', 'done', 'failed', 'cancelled', 'interrupted')
EVENT_KINDS = ('status', 'text_delta', 'text_final', 'block', 'draft', 'question', 'access_changed', 'error', 'done')
DRAFT_STATUSES = ('open', 'approved', 'committed', 'rejected', 'expired')
SOURCE_KINDS = ('project', 'finance', 'sop', 'scope')


ORIGINS = ('interactive', 'scheduled', 'event')


class AiTurn(Base):
    __tablename__ = 'ai_turns'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)
    client_request_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default='interactive', server_default='interactive')
    request: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)   # what the worker needs to run it again: a card click, a chosen company, attachment ids
    status: Mapped[str] = mapped_column(String(16), default='queued', server_default='queued')
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)    # owner-only diagnosis; never shown to the person asking
    user_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'), nullable=True)
    reply_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(64), default='', server_default='')
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    lease_owner: Mapped[str | None] = mapped_column(String(60), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    last_seq: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        UniqueConstraint('user_id', 'client_request_id', name='ux_ai_turn_request'),
        Index('ix_ai_turns_status_lease', 'status', 'lease_expires_at'),        # the reaper: running turns whose lease ran out
        Index('ix_ai_turns_status_created', 'status', 'created_at'),            # the claim: oldest queued turn first
        Index('ix_ai_turns_status_finished', 'status', 'finished_at'),          # the cleanup of finished turns
        # At most one running turn per conversation, enforced by the database (two workers cannot both start one).
        Index('ux_ai_turn_one_running', 'session_id', unique=True,
              postgresql_where=text("status = 'running'"), sqlite_where=text("status = 'running'")),
    )


class AiTurnEvent(Base):
    __tablename__ = 'ai_turn_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    turn_id: Mapped[str] = mapped_column(ForeignKey('ai_turns.id'))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    scope: Mapped[str] = mapped_column(String(64), default='', server_default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint('turn_id', 'seq', name='ux_ai_turn_event_seq'),
        CheckConstraint('seq >= 1', name='ck_ai_turn_event_seq'),
    )


class AiDraft(Base):
    __tablename__ = 'ai_drafts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    turn_id: Mapped[str | None] = mapped_column(ForeignKey('ai_turns.id'), nullable=True, index=True)
    op_index: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)
    ticket_item_id: Mapped[int | None] = mapped_column(ForeignKey('approval_ticket_items.id'), nullable=True, unique=True)
    kind: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int | None] = mapped_column(ForeignKey('accounting_entities.id'), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default='1')
    status: Mapped[str] = mapped_column(String(16), default='open', server_default='open')
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)     # the version a reviewer approved
    result: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)            # the posting receipt a retry returns
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        UniqueConstraint('turn_id', 'op_index', name='ux_ai_draft_turn_op'),
        CheckConstraint('version >= 1', name='ck_ai_draft_version'),
    )


class AiDraftVersion(Base):
    __tablename__ = 'ai_draft_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey('ai_drafts.id'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(64), default='', server_default='')
    edited_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint('draft_id', 'version', name='ux_ai_draft_version'),
        CheckConstraint('version >= 1', name='ck_ai_draft_version_no'),
    )


class ChatMessageSource(Base):
    __tablename__ = 'chat_message_sources'
    message_id: Mapped[int] = mapped_column(ForeignKey('chat_messages.id'), primary_key=True)
    resource_kind: Mapped[str] = mapped_column(String(24), primary_key=True)
    resource_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=0, server_default='0', autoincrement=False)
    resource_key: Mapped[str] = mapped_column(String(60), primary_key=True, default='', server_default='')
    scope_hash: Mapped[str] = mapped_column(String(64), default='', server_default='')
