"""Privacy-preserving counters for chat capability gaps.

Only fixed codes are stored. Never put chat text, record identifiers, amounts or
model-supplied labels in an audit description.
"""
from datetime import datetime, timedelta, timezone
import re

from sqlalchemy import func, select

from .db import Audit, add_audit

REASONS = frozenset({'unsupported', 'unknown_report', 'access_denied', 'page_only', 'model_refused', 'ai_off', 'provider_error', 'cut_short'})
REASON_WORDS = {
    'unsupported': 'Not supported yet',
    'unknown_report': 'Report not recognized',
    'access_denied': 'Access not available',
    'page_only': 'Sent to a page',
    'model_refused': 'AI could not answer',
    'ai_off': 'AI answers turned off',
    'provider_error': 'AI service error',
    'cut_short': 'Answer cut off',
}
GAP_QUESTION = re.compile(r'^\s*(?:what (?:could|can) (?:the )?chat not answer|chat gaps)(?: this week)?\s*[?.!]?\s*$', re.I)


def record_gap(db, gap):
    from .chat_actions import ACTIONS
    from .chat_capabilities import CAPABILITIES

    if not isinstance(gap, dict) or not isinstance(gap.get('reason'), str) or gap['reason'] not in REASONS:
        return
    actions = {item['key'] for item in ACTIONS}
    action = gap.get('action') if isinstance(gap.get('action'), str) and gap['action'] in actions else 'unknown'
    report = gap.get('report')
    report = report if isinstance(report, str) and (action, report) in CAPABILITIES else 'unknown'
    description = f"{gap['reason']}|{action}|{report}"
    add_audit(db, 'chat_gap', 'chat_capability', 0, description, actor='system')


def weekly_summary(db, user):
    if getattr(user, 'role', None) != 'admin':
        return 'Only the Admin can see chat gap counts.'
    since = datetime.now(timezone.utc) - timedelta(days=7)
    rows = db.execute(select(Audit.description, func.count(Audit.id))
                      .where(Audit.action == 'chat_gap', Audit.created_at >= since)
                      .group_by(Audit.description).order_by(func.count(Audit.id).desc(), Audit.description)).all()
    if not rows:
        return 'No chat gaps were recorded in the last seven days.'
    from .chat_actions import ACTIONS
    from .chat_capabilities import CAPABILITIES
    labels = {item['key']: item['label'] for item in ACTIONS}
    lines = ['Chat gaps recorded in the last seven days:']
    for description, count in rows[:50]:
        parts = description.split('|')
        if len(parts) == 3 and parts[0] in REASONS:
            action = labels.get(parts[1], 'Unidentified request')
            report = CAPABILITIES.get((parts[1], parts[2]))
            name = f"{action} — {report['phrase']}" if report else action
            lines.append(f'- {REASON_WORDS[parts[0]]}: {name} ({count})')
    if len(rows) > 50:
        lines.append('The list is shortened.')
    return '\n'.join(lines)
