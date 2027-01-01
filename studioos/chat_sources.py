"""Which records an AI reply used, and whether the person may still see them (AI Chat V2, PR6).

Plain agent prose is not access-filtered when it is read back. So when the agent answers, we write down the records
its lookups touched (``chat_message_sources``). Later, when the conversation is shown again or sent back to the model
as context, a reply that used a record the person can no longer see is hidden for that person.

Rules this file follows:
* Chat messages are never edited or deleted. Hiding happens only in what is returned; the stored row stays as it was.
* Failing to write the list of sources must never break a reply (``record_sources`` swallows its own errors).
* An old reply with no recorded sources is shown exactly as before.
* No new access rule is made here. Projects use ``access.can_access_project``; money records use the same role list
  the AI workspace uses for its money tables (``roles.MONEY_READ_ROLES``).

Source kinds (``ai_turn_models.SOURCE_KINDS``):
* ``project``  id > 0: one project (its tasks and site reports count as that project).
              id = 0, key ``scope``: an answer built from all the projects the person could see at that moment
              (for example a count). It is checked with the saved access fingerprint, ``scope_hash``.
* ``finance``  key = the money table or report used; needs a role that may read money.
* ``sop``: an effective, approved procedure and the recorded revision, rechecked on every read.
* ``scope``: reserved for future sources.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy import select

log = logging.getLogger(__name__)

HIDDEN_NOTICE = 'Part of this answer used records you can no longer see, so it is hidden.'
MAX_PROJECT_SOURCES = 50       # one reply never records more than this many projects (a wide listing becomes "scope")
PROJECT_TABLES = ('projects', 'tasks', 'site_reports', 'quotations', 'purchase_orders', 'credit_notes', 'client_advances',
                  'write_offs', 'expenses', 'task_comments', 'project_chat', 'client_messages', 'client_decisions')


# ---- collecting (while the agent works) ---------------------------------------------------------------------------

def note(sink: dict, kind: str, resource_id: int = 0, key: str = '') -> None:
    sink.setdefault('sources', set()).add((kind, int(resource_id or 0), str(key or '')[:60]))


def approved_sop(data) -> bool:
    """One publication rule for the V2 procedure lookup and its stored sources."""
    from .chart_of_accounts import local_today
    from .validators import day_or_none
    data = data or {}
    if data.get('sop_status') != 'Approved':
        return False
    effective = data.get('effective_date')
    if not effective:
        return True
    day = day_or_none(effective)
    return day is not None and day <= local_today()


def sop_revisions(db, ids) -> dict:
    from sqlalchemy import func
    from .db import UniversalRecordRevision
    ids = list(ids)
    if not ids:
        return {}
    versions = dict(db.execute(select(UniversalRecordRevision.record_id, func.max(UniversalRecordRevision.version))
                               .where(UniversalRecordRevision.record_id.in_(ids))
                               .group_by(UniversalRecordRevision.record_id)).all())
    return {i: versions.get(i) or 1 for i in ids}


def note_tool(sink: dict, ws, name: str, args: dict, payload: dict) -> None:
    """Record what one lookup touched. Never raises: a problem here is only a missing source, not a broken answer."""
    try:
        if name == 'sample':
            tables = {str((args or {}).get('table') or '')}
        else:
            words = set(re.findall(r'[a-z_][a-z0-9_]*', str((args or {}).get('sql') or '').lower()))
            tables = words & set(ws.tables)
        tables &= set(ws.tables)
        if not tables:
            return
        if 'record_sop' in tables:
            # Aggregates and joins can omit record IDs. Retain every contributing candidate
            # from the approved workspace rather than trusting the model's SELECT columns.
            for record_id, revision in getattr(ws, 'sop_revisions', {}).items():
                note(sink, 'sop', record_id, f'rev:{revision}')
        specs = _specs()
        for table in sorted(tables):
            if str(specs.get(table)).startswith(('finance', 'quotes', 'lines_')) or table == 'purchase_orders':
                note(sink, 'finance', 0, table)
        # Project records include the firm's own dynamically defined tables. Approved SOP text
        # has its own revision and access recheck above; all other custom records use project scope.
        custom_record_tables = {table for table in tables if table.startswith('record_') and table != 'record_sop'}
        if not (tables & set(PROJECT_TABLES) or any(specs.get(table) == 'project_records' for table in tables)
                or custom_record_tables):
            return
        columns = [str(c) for c in payload.get('columns') or []]
        wanted = [i for i, c in enumerate(columns) if c == 'project_id' or (c == 'id' and tables == {'projects'})]
        ids = set()
        for row in payload.get('rows') or []:
            for i in wanted:
                value = row[i] if i < len(row) else None
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    ids.add(value)
        if ids and len(ids | {i for (k, i, _) in sink.get('sources', ()) if k == 'project'}) <= MAX_PROJECT_SOURCES:
            for project_id in sorted(ids):
                note(sink, 'project', project_id)
        else:
            note(sink, 'project', 0, 'scope')
    except Exception:
        log.warning('chat source collection failed', exc_info=True)


def _specs() -> dict:
    from . import data_workspace
    return {spec.name: spec.scope for spec in data_workspace.TABLES}


# ---- recording (when the reply is stored) -------------------------------------------------------------------------

def current_scope(db, user) -> str:
    """The person's access as one fingerprint, the same one chat history already uses for saved lookups."""
    from . import chat_query
    from .access import visible_project_ids
    from .db import Project
    permitted = visible_project_ids(db, user)
    active = select(Project.id).where(Project.deleted_at.is_(None))
    if permitted is not None:
        active = active.where(Project.id.in_(permitted))
    return chat_query.scope_key(user.role, set(db.scalars(active)))


def covered_scopes(db, user) -> frozenset:
    """The saved fingerprints that still hold for this person: they have lost no project since, and have the same role."""
    from . import chat_query
    from .access import visible_project_ids
    return chat_query.scopes_still_covered(user.role, chat_query.active_projects(db, visible_project_ids(db, user)))


def record_sources(db, message_id: int, sources, scope_hash: str = '') -> int:
    """Store what records the reply ``message_id`` used. Returns how many were written; never raises."""
    from .ai_turn_models import ChatMessageSource, SOURCE_KINDS
    try:
        rows = {(k, int(i or 0), str(key or '')[:60]) for (k, i, key) in (sources or ()) if k in SOURCE_KINDS}
        if not rows or not message_id:
            return 0
        with db.begin_nested():          # a failure undoes only this, never the reply around it
            have = set(db.execute(select(ChatMessageSource.resource_kind, ChatMessageSource.resource_id,
                                         ChatMessageSource.resource_key).where(ChatMessageSource.message_id == message_id)).all())
            rows -= {tuple(r) for r in have}      # recording twice is harmless
            for kind, resource_id, key in sorted(rows):
                db.add(ChatMessageSource(message_id=message_id, resource_kind=kind, resource_id=resource_id,
                                         resource_key=key, scope_hash=scope_hash if (kind, resource_id) == ('project', 0) else ''))
            db.flush()
        return len(rows)
    except Exception:
        log.warning('chat source recording failed', exc_info=True)
        return 0


# ---- reading (access check) ---------------------------------------------------------------------------------------

def _visible(db, user, row, ctx: dict) -> bool:
    from .access import can_access_project, sees_all_projects
    from .db import Project
    from .roles import MONEY_READ_ROLES
    if row.resource_kind == 'scope' and row.resource_key.startswith('document_text:'):
        from .chat_search import approved_document_proof
        proofs = ctx.setdefault('approved_documents', {})
        if row.resource_id not in proofs:
            proofs[row.resource_id] = approved_document_proof(db, user, row.resource_id)
        proof = proofs[row.resource_id]
        return bool(proof and row.resource_key == 'document_text:' + proof['version'])
    if row.resource_kind == 'scope' and row.resource_key.startswith('approved_leave:'):
        from .roles import PEOPLE_DIRECTORY_ROLES
        return bool(user.id == row.resource_id and
                    (row.resource_key == 'approved_leave:own' or user.role in PEOPLE_DIRECTORY_ROLES))
    if row.resource_kind == 'project':
        if row.resource_id > 0:
            project = db.get(Project, row.resource_id)
            return bool(project and not project.deleted_at and can_access_project(db, user, row.resource_id))
        if sees_all_projects(user):
            return True
        if 'scopes' not in ctx:
            ctx['scopes'] = covered_scopes(db, user)
        return row.scope_hash in ctx['scopes']
    if row.resource_kind == 'scope' and row.resource_key == 'team_capacity':
        from .roles import APPROVER_ROLES, WORK_ROLES
        return user.id == row.resource_id and user.role in APPROVER_ROLES and user.role in WORK_ROLES
    if row.resource_kind == 'finance' and row.resource_key in ('books_ageing', 'books_performance', 'open_report'):
        from .db import AccountingEntity
        from .roles import BOOKS_ROLES
        return user.role in BOOKS_ROLES and db.get(AccountingEntity, row.resource_id) is not None
    if row.resource_kind == 'finance':
        if getattr(user, 'role', None) not in MONEY_READ_ROLES:
            return False
        if row.resource_key.startswith('client_statement:'):
            from .db import AccountingEntity, Party
            from .party_access import visible_party_ids
            from .project_links import CLIENT_KINDS
            from .security import FINANCE_READ
            company = row.resource_key.partition(':')[2]
            if user.role not in FINANCE_READ or not company.isdecimal() or not db.get(AccountingEntity, int(company)):
                return False
            visible = visible_party_ids(db, user)
            party = db.get(Party, row.resource_id)
            return bool(party and not party.deleted_at and party.kind in CLIENT_KINDS
                        and (visible is None or party.id in visible))
        return True
    if row.resource_kind == 'sop':
        from .db import FlexibleRecord, RecordType
        from .universal_engine import can_read_record
        record = db.get(FlexibleRecord, row.resource_id)
        record_type = db.get(RecordType, 'sop')
        if not (record and record.record_type == 'sop' and record_type and record_type.status == 'active'
                and can_read_record(db, user, record_type, record) and approved_sop(record.data)):
            return False
        # Old replies stored a human-readable label ending in "rev N". A truncated or
        # unknown revision cannot establish that this answer is still about the approved text.
        match = re.fullmatch(r'(?:rev:|.* rev )(\d+)', row.resource_key or '')
        return bool(match and int(match.group(1)) == sop_revisions(db, [record.id])[record.id])
    return True


def _label(db, row) -> str:
    if row.resource_kind == 'scope' and row.resource_key.startswith('document_text:'):
        from .db import Document
        document = db.get(Document, row.resource_id)
        return f'Approved document: {document.name}' if document else 'Approved document'
    if row.resource_kind == 'scope' and row.resource_key.startswith('approved_leave:'):
        return 'People calendar · approved leave'
    from .db import Project
    if row.resource_kind == 'project':
        if row.resource_id > 0:
            project = db.get(Project, row.resource_id)
            return f'Project: {project.name}' if project else 'Project'
        return 'Your projects'
    if row.resource_kind == 'finance':
        if row.resource_key.startswith('client_statement:'):
            from .db import AccountingEntity
            company = db.get(AccountingEntity, int(row.resource_key.partition(':')[2]))
            return f'Client statement · {company.name}'
        return 'Finance: ' + (row.resource_key or 'records').replace('_', ' ')
    if row.resource_kind == 'sop':
        from .db import FlexibleRecord
        record = db.get(FlexibleRecord, row.resource_id)
        data = (record.data or {}) if record else {}
        return f"SOP: {data.get('sop_code') or 'SOP'} {data.get('title') or ''} v{data.get('sop_version') or '?'} rev {sop_revisions(db, [record.id])[record.id]}".strip()
    return (row.resource_kind + (': ' + row.resource_key if row.resource_key else '')).capitalize()


def session_sources(db, user, session_id: str) -> dict[int, dict]:
    """For every assistant reply of one conversation that has recorded sources:
    ``{message_id: {'hidden': bool, 'labels': [visible plain labels]}}``. Replies with no sources are absent."""
    from .ai_turn_models import ChatMessageSource
    from .db import ChatMessage
    rows = db.scalars(select(ChatMessageSource).join(ChatMessage, ChatMessage.id == ChatMessageSource.message_id)
                      .where(ChatMessage.session_id == session_id).order_by(ChatMessageSource.message_id)).all()
    out: dict[int, dict] = {}
    ctx: dict = {}
    for row in rows:
        entry = out.setdefault(row.message_id, {'hidden': False, 'labels': []})
        if _visible(db, user, row, ctx):
            label = _label(db, row)
            if label not in entry['labels']:
                entry['labels'].append(label)
        else:
            entry['hidden'] = True
    return out


def visible_sources(db, user, message_id: int) -> list[dict]:
    """The recorded sources of one reply that ``user`` can still see now, as ``{kind, id, key, label}``."""
    from .ai_turn_models import ChatMessageSource
    rows = db.scalars(select(ChatMessageSource).where(ChatMessageSource.message_id == message_id)
                      .order_by(ChatMessageSource.resource_kind, ChatMessageSource.resource_id,
                                ChatMessageSource.resource_key)).all()
    ctx: dict = {}
    return [{'kind': r.resource_kind, 'id': r.resource_id, 'key': r.resource_key, 'label': _label(db, r)}
            for r in rows if _visible(db, user, r, ctx)]


def hidden_message_ids(db, user, session_id: str, info: dict | None = None) -> set[int]:
    """Replies of this conversation that must be hidden from ``user`` now. Fails closed: if the check itself breaks,
    every reply that has recorded sources is hidden rather than shown unchecked. ``info`` is an already computed
    ``session_sources`` result (so the history reads the sources once)."""
    try:
        with db.begin_nested():     # a savepoint: a failed query (on PostgreSQL it poisons the transaction) is undone, so the fallback can run
            info = session_sources(db, user, session_id) if info is None else info
            return {mid for mid, entry in info.items() if entry['hidden']}
    except Exception:
        log.warning('chat source check failed', exc_info=True)
        from .ai_turn_models import ChatMessageSource
        from .db import ChatMessage
        return set(db.scalars(select(ChatMessageSource.message_id).join(
            ChatMessage, ChatMessage.id == ChatMessageSource.message_id).where(ChatMessage.session_id == session_id)))
