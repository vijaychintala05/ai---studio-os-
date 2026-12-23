"""Messages the Admin sends to everyone at once (schema v111). Two new tables, so the upgrade is additive.

- announcements: the message, who it is for and when it goes out. It is never edited after sending, only recalled.
- announcement_acks: one row when a person taps "Got it".
Each person's copy is an ordinary notice (notification_events, kind announce:<id>), so read marks, quiet hours, phone
alerts and email work exactly as they do for every other notice.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class Announcement(Base):
    __tablename__ = 'announcements'
    id: Mapped[int] = mapped_column(primary_key=True)
    request_key: Mapped[str] = mapped_column(String(100), unique=True)      # sending twice makes one message
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    urgency: Mapped[str] = mapped_column(String(20), default='normal')
    audience: Mapped[dict] = mapped_column(JSON)                            # {'kind': 'all' | 'role' | 'project' | 'people', ...}
    needs_ack: Mapped[bool] = mapped_column(Boolean, default=False)
    pin_until: Mapped[str | None] = mapped_column(String(10), nullable=True)
    send_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AnnouncementAck(Base):
    __tablename__ = 'announcement_acks'
    announcement_id: Mapped[int] = mapped_column(ForeignKey('announcements.id'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
