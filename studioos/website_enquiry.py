"""Enquiries from the public website.

A visitor's message is untrusted. It only ever becomes a QUARANTINED inbox item (the same state as a message from an unknown
WhatsApp number): nothing is created, saved or approved until the owner releases it and a person drafts and approves it.
Everything here is plain text; nothing the visitor sends is run, fetched or trusted.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import timedelta

from sqlalchemy import func, select

from .db import IntakeItem, add_audit, now
from .form_fields import PROJECT_TYPES

SOURCE = 'website'
HONEYPOT = 'company_website'          # a field real visitors never see; bots fill it in
MAX_BODY = 20_000
LIMITS = {'name': 120, 'email': 200, 'location': 150, 'budget': 60, 'message': 2000}
PHONE = re.compile(r'\+?[\d ()\-]{7,20}')
EMAIL = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')
YES = {'on', 'true', 'yes', '1', 'y'}


class EnquiryError(ValueError):
    """A problem the visitor can fix, in words they can read."""


class Refused(Exception):
    """Too many enquiries (429), or the form is not set up (503). The visitor sees a short, calm message."""

    def __init__(self, message: str, status: int = 429):
        super().__init__(message)
        self.status = status


def enabled() -> bool:
    return os.getenv('STUDIOOS_ENQUIRY_ENABLED', 'false').strip().casefold() == 'true'


def allowed_origins() -> set[str]:
    return {item.strip().rstrip('/').casefold() for item in os.getenv('STUDIOOS_ENQUIRY_ORIGINS', '').split(',') if item.strip()}


def _limit(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _pepper() -> str:
    pepper = os.getenv('STUDIOOS_ENQUIRY_PEPPER', '').strip()
    if len(pepper) < 32 and os.getenv('STUDIOOS_ENV', '').strip().casefold() == 'production':
        raise Refused('Enquiries are not set up on this server.', 503)
    return pepper or 'studioos-enquiry-test'


def _text(value, limit: int, label: str, *, required: bool = False) -> str:
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise EnquiryError(f'{label} must be text.')
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value).strip()
    if len(cleaned) > limit:
        raise EnquiryError(f'{label} is too long (at most {limit} characters).')
    if required and not cleaned:
        raise EnquiryError(f'Please enter {label.lower()}.')
    return cleaned


def clean(data: dict) -> dict | None:
    """Check the visitor's details. Returns None for a bot (the hidden field was filled in)."""
    if (data.get(HONEYPOT) or '').strip():
        return None
    name = _text(data.get('name'), LIMITS['name'], 'Your name', required=True)
    if len(name) < 2:
        raise EnquiryError('Please enter your name.')
    phone = _text(data.get('phone'), 30, 'Your phone number')
    email = _text(data.get('email'), LIMITS['email'], 'Your email')
    if phone and not PHONE.fullmatch(phone):
        raise EnquiryError('Please enter a valid phone number.')
    if email and not EMAIL.fullmatch(email):
        raise EnquiryError('Please enter a valid email address.')
    if not phone and not email:
        raise EnquiryError('Please give a phone number or an email so we can reply.')
    project_type = _text(data.get('project_type'), 40, 'Project type')
    if project_type and project_type not in PROJECT_TYPES:
        raise EnquiryError('Please choose a project type from the list.')
    consent = str(data.get('consent') or '').strip().casefold()
    if consent not in YES:
        raise EnquiryError('Please tick the box to let us contact you about your enquiry.')
    return {
        'name': name, 'phone': phone, 'email': email, 'project_type': project_type,
        'location': _text(data.get('location'), LIMITS['location'], 'Location'),
        'budget': _text(data.get('budget'), LIMITS['budget'], 'Budget'),
        'message': _text(data.get('message'), LIMITS['message'], 'Your message'),
    }


def _digest(value: str) -> str:
    return hashlib.sha256((_pepper() + '|' + value).encode('utf-8')).hexdigest()


def render(details: dict) -> str:
    lines = ['Website enquiry']
    for key, label in (('name', 'Name'), ('phone', 'Phone'), ('email', 'Email'), ('project_type', 'Project type'),
                       ('location', 'Location'), ('budget', 'Budget'), ('message', 'Message')):
        if details[key]:
            lines.append(f'{label}: {details[key]}')
    return '\n'.join(lines)


def accept(db, data: dict, ip: str):
    """Store one enquiry as a quarantined inbox item. Returns it, or None for a bot or a repeat of the same message.

    Raises EnquiryError (fixable details) or Refused (too many, or not set up)."""
    details = clean(data)
    if details is None:
        return None
    who = _digest('ip:' + (ip or 'unknown'))[:20]
    since = now() - timedelta(hours=1)
    per_ip = db.scalar(select(func.count()).select_from(IntakeItem).where(
        IntakeItem.source == SOURCE, IntakeItem.note == 'ip:' + who, IntakeItem.created_at >= since)) or 0
    from .settings_catalog import saved_value
    if per_ip >= (saved_value('enquiry_per_ip_hour', db) or _limit('STUDIOOS_ENQUIRY_PER_IP_HOUR', 5)):
        raise Refused('Too many enquiries from this address. Please try again later or call us.')
    today = now() - timedelta(days=1)
    per_day = db.scalar(select(func.count()).select_from(IntakeItem).where(
        IntakeItem.source == SOURCE, IntakeItem.created_at >= today)) or 0
    if per_day >= (saved_value('enquiry_per_day', db) or _limit('STUDIOOS_ENQUIRY_PER_DAY', 200)):
        raise Refused('We are receiving a lot of enquiries. Please try again later or call us.')
    repeat_key = 'web:' + _digest('|'.join((details['name'].casefold(), details['phone'], details['email'].casefold(),
                                            details['message'].casefold())))[:40]
    if db.scalar(select(IntakeItem.id).where(IntakeItem.external_id == repeat_key)):
        return None                                  # the same message again: say thanks, store nothing new
    contact = details['phone'] or details['email']
    item = IntakeItem(source=SOURCE, sender=f"{details['name']} · {contact}"[:300], text=render(details),
                      external_id=repeat_key, status='quarantined', note='ip:' + who)
    db.add(item)
    db.flush()
    add_audit(db, 'website_enquiry_received', 'intake_item', item.id, 'Enquiry received from the website', actor='website')
    return item
