"""Opt-in Ask Studio jobs. Store opaque, unique markers, never the source or rendered card."""
import hashlib
import os

from sqlalchemy import select

from . import ai_turns, chat_briefing, settings_catalog as settings
from .db import AccountingEntity, IntakeItem, JobRun, SessionLocal, SummaryDelivery, User, now
from .roles import BOOKS_ROLES, SITE_UPDATE_ROLES, WORK_ROLES

SCOPES = {
    'staff': 'Staff · personal work',
    'site': 'Site · assigned work and deadlines',
    'finance': 'Books · receivables and payables',
    'leave': 'Approved leave · overlapping deadlines',
    'blockers': 'Site reports · open dependencies',
    'intake': 'Upload recovery · own unlinked photos and PDFs',
}
JOBS = {'ask_auto_' + key: key for key in SCOPES}
EVENTS = {'leave', 'blockers', 'intake'}
MARKER = 'Open Ask Studio to review current information.'


def server_enabled():
    return os.getenv('STUDIOOS_CHAT_AUTOMATIONS', '').strip().lower() in {'1', 'true'}


def enabled():
    return server_enabled() and ai_turns.enabled()


def _context(db, key):
    if not enabled() or settings.value('chat_auto_' + key + '_paused', db):
        return None
    owner = chat_briefing._owner(db)
    if not owner:
        return None
    if key in ('leave', 'blockers'):
        env, pause = ('STUDIOOS_CHAT_LEAVE_CONFLICTS', 'chat_leave_preview_paused') if key == 'leave' else (
            'STUDIOOS_CHAT_SITE_BLOCKERS', 'chat_site_preview_paused')
        if os.getenv(env, '').strip().lower() not in {'1', 'true'} or settings.value(pause, db):
            return None
        return owner, owner, None
    uid = settings.value('chat_auto_' + key + '_recipient', db)
    user = db.get(User, uid) if uid else None
    roles = {'site': SITE_UPDATE_ROLES, 'staff': WORK_ROLES, 'finance': BOOKS_ROLES, 'intake': BOOKS_ROLES}
    if not user or not user.active or user.role not in roles[key]:
        return None
    company = None
    if key == 'finance':
        company = db.get(AccountingEntity, settings.value('chat_auto_company_id', db))
        if not company:
            return None
    return owner, user, company


def _scope(ctx):
    owner, user, company = ctx
    return f'{owner.id}:{user.id}:{user.role}:{company.id if company else 0}'


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def _slot(key, local, ctx):
    period = local.date().isoformat()
    if key in EVENTS:
        period += f' {local.hour:02}:{local.minute // 15 * 15:02}'
    return 'v1:' + period + '/' + _digest(_scope(ctx))


def _card(db, key, ctx, today):
    from . import chat_alerts
    _, user, company = ctx
    if key == 'leave':
        return chat_alerts._approved_leave_conflicts(db, user, today)
    if key == 'blockers':
        return chat_alerts._site_blocker_preview(db, user, today)
    view = 'mywork'
    if key == 'intake':
        from .intake_wiring import visible
        query = select(IntakeItem).where(
            IntakeItem.uploaded_by == user.id, IntakeItem.ticket_id.is_(None), IntakeItem.status == 'new',
            IntakeItem.media_type.in_(('application/pdf', 'image/jpeg', 'image/png'))
        ).order_by(IntakeItem.id.desc()).limit(8)
        ids = [str(row.id) for row in db.scalars(query) if visible(db, user, row)]
        if not ids:
            return None
        text = ('Check Inbox uploads #' + ', #'.join(ids) +
                '. No linked draft. Check Tickets and choose the project before retrying. Do not upload again.')
        view = 'inbox'
    elif key == 'finance':
        from .agent_pilot import books_ageing
        lines = [company.name + ' · ' + today.isoformat()]
        for report, label in [('ar_ageing', 'Receivables'), ('ap_ageing', 'Payables')]:
            result = books_ageing(db, user, {'report': report, 'company': company.name,
                                           'as_of': today.isoformat()}, {})
            if result.get('company') != company.name or not result.get('rows'):
                lines.append(label + ' unavailable. Check the company in Books.')
            else:
                lines.append(label + ': ' + result['rows'][-1][1])
        text, view = '\n'.join(lines), 'books'
    else:
        from .mywork_routes import build_brief_for_user
        brief = build_brief_for_user(db, user, today=today, hour=settings.value('chat_brief_hour', db), allow_ai=False)
        text = brief.get('text') or 'No current work summary is available. Check My work.'
        if key == 'site':
            from . import rhythm, rhythm_core
            due = [row for row in rhythm.person_todos(db, user, today) if row['reason'] == 'overdue']
            text += '\n' + ('\n'.join(rhythm_core.item_line(row) for row in due[:5]) if due else 'No overdue items returned.')
            if len(due) > 5:
                text += '\nOpen My work for the remaining deadlines.'
    return {'key': 'ask_auto_' + key, 'title': SCOPES[key], 'text': text, 'view': view, 'read_only': True}


def _marker(key, ctx, card):
    # Scheduled briefings are rebuilt on read. Event cards disappear as soon as their evidence changes.
    source = card['text'] if key in EVENTS else ''
    return 'ask-auto:v1:' + key + ':' + _digest(_scope(ctx) + '/' + source)


def run(job, local, *, requested_by=None, expected_scope=None):
    key = JOBS[job]
    with SessionLocal() as db:
        db.info['write_source'] = 'job:' + job
        ctx = _context(db, key)
        if not ctx:
            return {'job': job, 'outcome': 'paused'}
        if ((requested_by is not None and requested_by != ctx[0].id)
                or (expected_scope is not None and expected_scope != _scope(ctx))):
            return {'job': job, 'outcome': 'reviewer_unavailable'}
        slot = _slot(key, local, ctx)
        if requested_by is None and db.scalar(select(JobRun.id).where(
                JobRun.job == job, JobRun.detail == slot).limit(1)) is not None:
            return {'job': job, 'outcome': 'already_checked'}
        try:
            original_scope = _scope(ctx)
            card = _card(db, key, ctx, local.date())
            # A report may take time. Recheck owner, recipient, company and pause before delivery.
            db.expire_all()
            ctx = _context(db, key)
            if not ctx or _scope(ctx) != original_scope:
                db.rollback()
                return {'job': job, 'outcome': 'reviewer_unavailable'}
            outcome = 'clear'
            if card:
                created = chat_briefing._insert_delivery(db, ctx[1].id, local.date(),
                    key=_marker(key, ctx, card), marker=MARKER)
                outcome = 'ok' if created else 'already_prepared'
            db.add(JobRun(job=job, finished_at=now(), outcome=outcome, detail=slot))
            db.commit()
        except Exception:
            db.rollback()
            outcome = 'failed'
            db.add(JobRun(job=job, finished_at=now(), outcome=outcome, detail=slot))
            db.commit()
        return {'job': job, 'outcome': outcome}


def tick(local):
    if not enabled():
        return []
    results = []
    for job, key in JOBS.items():
        try:
            with SessionLocal() as db:
                if key not in EVENTS and local.hour < settings.value('chat_brief_hour', db):
                    continue
                ctx = _context(db, key)
                if not ctx:
                    continue
                scope = _scope(ctx)
            result = run(job, local, expected_scope=scope)
            if result['outcome'] != 'already_checked':
                results.append(result)
        except Exception:
            results.append({'job': job, 'outcome': 'failed'})
    return results


def cards(db, user, today):
    if not enabled() or not user.active:
        return []
    keys = set(db.scalars(select(SummaryDelivery.summary_key).where(
        SummaryDelivery.user_id == user.id, SummaryDelivery.period == today.isoformat(),
        SummaryDelivery.summary_key.startswith('ask-auto:v1:'))))
    output = []
    for key in SCOPES:
        if not any(k.startswith('ask-auto:v1:' + key + ':') for k in keys):
            continue
        ctx = _context(db, key)
        if not ctx or ctx[1].id != user.id:
            continue
        try:
            with db.begin_nested():
                card = _card(db, key, ctx, today)
                if card and _marker(key, ctx, card) in keys:
                    output.append(card)
        except Exception:
            # No fallback to stored content, even if a reader is temporarily unavailable.
            continue
    return output


def status(db, user, local):
    owner = chat_briefing._owner(db) if enabled() else None
    result = []
    for job, key in JOBS.items():
        ctx = _context(db, key)
        runs = db.scalars(select(JobRun).where(JobRun.job == job).order_by(JobRun.id.desc()).limit(5)).all()
        result.append({'job': job, 'scope': SCOPES[key], 'server_enabled': enabled(),
                       'paused': settings.value('chat_auto_' + key + '_paused', db),
                       'ready': bool(ctx), 'can_retry': bool(ctx and owner and owner.id == user.id),
                       'recipient': (ctx[1].display_name or ctx[1].username) if ctx else None,
                       'company': ctx[2].name if ctx and ctx[2] else None,
                       'schedule': 'Every 15 minutes' if key in EVENTS else f"{settings.value('chat_brief_hour', db):02}:00 daily",
                       'runs': [{'on': row.detail.split('/')[0].removeprefix('v1:'), 'outcome': row.outcome}
                                for row in runs]})
    return result
