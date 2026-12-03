"""Passkey (WebAuthn) tables (schema v73). All new, so the upgrade is additive.

`passkeys`: one row per registered device. Rows are revoked (`revoked_at`), never deleted.
`passkey_challenges`: a one-time random challenge, valid for a few minutes, used once.
`enrolment_links`: reserved for the Admin-issued sign-in links (the next step); only a hash of the link is stored.
`subject_type` is 'user' (staff) today; 'client_contact' is reserved for the client portal.
See PASSKEY_PLAN.md.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class Passkey(Base):
    __tablename__ = 'passkeys'
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(20), default='user')
    subject_id: Mapped[int] = mapped_column(Integer)
    credential_id: Mapped[str] = mapped_column(String(512), unique=True)      # base64url
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    user_handle: Mapped[str] = mapped_column(String(128), default='')         # base64url, same for all of one person's passkeys
    transports: Mapped[str] = mapped_column(String(200), default='')
    label: Mapped[str] = mapped_column(String(80), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (Index('ix_passkeys_subject', 'subject_type', 'subject_id'),)


class PasskeyChallenge(Base):
    __tablename__ = 'passkey_challenges'
    id: Mapped[int] = mapped_column(primary_key=True)
    challenge: Mapped[str] = mapped_column(String(128), unique=True)          # base64url; single use, short lived
    purpose: Mapped[str] = mapped_column(String(20))                          # register | login | confirm
    subject_type: Mapped[str] = mapped_column(String(20), default='')
    subject_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_handle: Mapped[str] = mapped_column(String(128), default='')       # registration only: the handle sent to the device
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EnrolmentLink(Base):
    __tablename__ = 'enrolment_links'
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    subject_type: Mapped[str] = mapped_column(String(20), default='user')
    subject_id: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(String(20))                          # first_passkey | recovery | add_device
    reason: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[str] = mapped_column(String(100), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (Index('ix_enrolment_subject', 'subject_type', 'subject_id'),)
