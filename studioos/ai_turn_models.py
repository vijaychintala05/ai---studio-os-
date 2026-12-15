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
  ``resource_id`` 0 means "no single record" (a ``scope`` row holds the coarse scope hash instead).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import JSON_TYPE, Base, now

TURN_STATUSES = ('queued', 'running', 'done', 'failed', 'cancelled', 'interrupted')
EVENT_KINDS = ('status', 'text_delta', 'text_final', 'block', 'draft', 'question', 'access_changed', 'error', 'done')
DRAFT_STATUSES = ('open', 'approved', 'committed', 'rejected', 'expired')
SOURCE_KINDS = ('project', 'finance', 'sop', 'scope')


def _in(column: str, values: tuple) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AiTurn(Base):
    __tablename__ = 'ai_turns'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)
    client_request_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default='queued')
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    user_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'), nullable=True)
    reply_message_id: Mapped[int | None] = mapped_column(ForeignKey('chat_messages.id'), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(64), default='')
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(60), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        UniqueConstraint('user_id', 'client_request_id', name='ux_ai_turn_request'),
        CheckConstraint(_in('status', TURN_STATUSES), name='ck_ai_turn_status'),
        Index('ix_ai_turns_status_lease', 'status', 'lease_expires_at'),
    )


class AiTurnEvent(Base):
    __tablename__ = 'ai_turn_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    turn_id: Mapped[str] = mapped_column(ForeignKey('ai_turns.id'), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    scope: Mapped[str] = mapped_column(String(64), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint('turn_id', 'seq', name='ux_ai_turn_event_seq'),
        CheckConstraint('seq >= 1', name='ck_ai_turn_event_seq'),
        CheckConstraint(_in('kind', EVENT_KINDS), name='ck_ai_turn_event_kind'),
    )


class AiDraft(Base):
    __tablename__ = 'ai_drafts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    turn_id: Mapped[str | None] = mapped_column(ForeignKey('ai_turns.id'), nullable=True, index=True)
    op_index: Mapped[int] = mapped_column(Integer, default=0)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('chat_sessions.id'), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('approval_tickets.id'), nullable=True)
    ticket_item_id: Mapped[int | None] = mapped_column(ForeignKey('approval_ticket_items.id'), nullable=True, unique=True)
    kind: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int | None] = mapped_column(ForeignKey('accounting_entities.id'), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default='open')
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint('turn_id', 'op_index', name='ux_ai_draft_turn_op'),
        CheckConstraint('version >= 1', name='ck_ai_draft_version'),
        CheckConstraint(_in('status', DRAFT_STATUSES), name='ck_ai_draft_status'),
    )


class AiDraftVersion(Base):
    __tablename__ = 'ai_draft_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey('ai_drafts.id'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON_TYPE, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(64), default='')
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
    resource_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=0, autoincrement=False)
    scope_hash: Mapped[str] = mapped_column(String(64), default='')
    __table_args__ = (CheckConstraint(_in('resource_kind', SOURCE_KINDS), name='ck_chat_source_kind'),)
