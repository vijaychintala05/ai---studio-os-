"""Project-scoped keyword search over approved records and indexed documents."""
from dataclasses import dataclass
from datetime import timezone
import hashlib
import json
import unicodedata

from sqlalchemy import String, case, cast, func, or_, select

from . import mcp_protocol as protocol
from .access import visible_project_ids
from .client_conversation import PROPOSERS
from .db import (
    ApprovalTicket, ApprovalTicketItem, Document, FlexibleRecord, IntakeItem,
    Project, SiteReport, Task, TicketRecordEvent,
)
from .search_routes import _like

MAX_RESULTS = 8
PER_SOURCE = 12
STOP = frozenset(('about', 'and', 'did', 'for', 'from', 'how', 'the', 'was', 'what', 'when', 'where', 'which',
                  'with', 'are', 'this', 'tell', 'mein', 'baare', 'batao'))


@dataclass(frozen=True)
class Hit:
    kind: str
    id: int
    project_id: int
    project: str
    title: str
    excerpt: str
    score: int
    timestamp: float

def _terms(value):
    plain = ''.join(c if unicodedata.category(c)[0] in 'LMN' else ' ' for c in (value or '').casefold())
    words = dict.fromkeys(plain.split())
    return [word for word in words if len(word) > 1 and word not in STOP][:8]


def _excerpt(value, words):
    text = ' '.join(str(value or '').split())
    occurrences = [position for word in words if (position := text.casefold().find(word)) >= 0]
    start = max(0, min(occurrences, default=0) - 60)
    excerpt = text[start:start + 420]
    return ('…' if start else '') + excerpt + ('…' if start + len(excerpt) < len(text) else '')


def _ranked(db, stmt, *, kind, ident, project_id, title, content, created, allowed, project, words):
    title_checks = [title.ilike(_like(word), escape='\\') for word in words]
    body_checks = [content.ilike(_like(word), escape='\\') for word in words]
    score = sum(case((match, 3), else_=0) for match in title_checks) + sum(
        case((match, 1), else_=0) for match in body_checks)
    stmt = stmt.join(Project, Project.id == project_id).where(Project.deleted_at.is_(None), or_(*title_checks, *body_checks))
    if allowed is not None:
        stmt = stmt.where(Project.id.in_(allowed))
    if project:
        stmt = stmt.where(func.lower(Project.name) == project.casefold())
    stmt = (stmt.with_only_columns(ident, Project.id, Project.name, title, content, created, score)
            .order_by(score.desc(), created.desc(), ident.desc()).limit(PER_SOURCE))
    for row_id, pid, name, heading, body, timestamp, points in db.execute(stmt):
        when = timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None else timestamp
        yield Hit(kind, row_id, pid, name, str(heading or kind)[:160], _excerpt(body, words), int(points), when.timestamp())


def _approved_text():
    # Join the document back to the exact acceptance item. A file name, a path
    # or a matching hash alone cannot make private Inbox text searchable.
    return (select(Document).join(TicketRecordEvent,
                                 (TicketRecordEvent.entity_type == 'document')
                                 & (TicketRecordEvent.entity_id == Document.id)
                                 & (TicketRecordEvent.operation == 'create'))
            .join(ApprovalTicketItem, ApprovalTicketItem.id == TicketRecordEvent.item_id)
            .join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
            .join(IntakeItem, IntakeItem.id == ApprovalTicketItem.after_data['intake_id'].as_integer())
            .where(ApprovalTicketItem.item_type == 'intake_file_accept',
                   ApprovalTicketItem.status == 'approved', ApprovalTicket.status == 'committed',
                   ApprovalTicketItem.after_data['project_id'].as_integer() == Document.project_id,
                   Document.relative_path == 'intake/' + IntakeItem.sha256,
                   Document.size_bytes == IntakeItem.size_bytes, IntakeItem.status == 'kept',
                   IntakeItem.scan.not_in(('infected', 'scan_error'))))


def search(db, user, args):
    words = _terms(args['query'])
    if not words:
        raise protocol.ToolError('Give a few words to look for, such as kitchen tiles.')
    allowed = visible_project_ids(db, user)
    project = (args.get('project') or '').strip()
    filters = {'allowed': allowed, 'project': project, 'words': words}
    found = list(_ranked(db, select(Task).where(Task.deleted_at.is_(None)),
                         kind='task', ident=Task.id, project_id=Task.project_id,
                         title=Task.title, content=Task.description, created=Task.created_at, **filters))
    found += _ranked(db, select(SiteReport).where(SiteReport.deleted_at.is_(None)),
                     kind='site_report', ident=SiteReport.id, project_id=SiteReport.project_id,
                     title=func.substr(SiteReport.note, 1, 80), content=SiteReport.note,
                     created=SiteReport.created_at, **filters)
    found += _ranked(db, select(Document), kind='document', ident=Document.id, project_id=Document.project_id,
                     title=Document.name, content=Document.name, created=Document.created_at, **filters)
    found += _ranked(db, _approved_text(), kind='document', ident=Document.id, project_id=Document.project_id,
                     title=Document.name, content=IntakeItem.text, created=Document.created_at, **filters)
    if user.role in PROPOSERS:
        found += _ranked(db, select(FlexibleRecord).where(FlexibleRecord.record_type == 'conversation_record',
                                                        FlexibleRecord.deleted_at.is_(None)),
                         kind='conversation', ident=FlexibleRecord.id, project_id=FlexibleRecord.project_id,
                         title=cast(FlexibleRecord.data['title'].as_string(), String),
                         content=cast(FlexibleRecord.data['summary'].as_string(), String),
                         created=FlexibleRecord.created_at, **filters)
    found.sort(key=lambda hit: (hit.score, hit.timestamp, bool(hit.excerpt != hit.title), hit.id), reverse=True)
    unique = {}
    for hit in found:
        unique.setdefault((hit.kind, hit.id), hit)
    return list(unique.values())[:MAX_RESULTS]



def approved_document_proof(db, user, document_id):
    """Current searchable text and its content fingerprint, reusing the acceptance join."""
    allowed = visible_project_ids(db, user)
    stmt = (_approved_text().join(Project, Project.id == Document.project_id)
            .where(Document.id == document_id, Project.deleted_at.is_(None)))
    if allowed is not None:
        stmt = stmt.where(Document.project_id.in_(allowed))
    row = db.execute(stmt.with_only_columns(Document.project_id, Document.name, Project.name,
                                           IntakeItem.sha256, IntakeItem.text).limit(1)).first()
    if row is None or not row[4]:
        return None
    project_id, title, project, digest, text = row
    payload = json.dumps([project_id, title, project, digest, text], ensure_ascii=False, separators=(',', ':'))
    return {'project_id': project_id, 'title': title, 'project': project, 'text': text,
            'version': hashlib.sha256(payload.encode('utf-8')).hexdigest()[:40]}


def document_passage(value, words):
    """Only label pages when an extractor actually retained form-feed page boundaries."""
    pages = value.split('\f')
    best = None
    for number, page in enumerate(pages, 1):
        lines = page.splitlines()
        for i, line in enumerate(lines):
            score = sum(word in line.casefold() for word in words)
            if score and (best is None or score > best[0]):
                best = (score, number, i, lines)
    if best is None:
        return {'location': 'Document title only', 'excerpt': ''}
    _, number, i, lines = best
    location = f'Extracted line {i + 1}'
    if len(pages) > 1:
        location = f'Page {number}, extracted line {i + 1}'
    return {'location': location, 'excerpt': _excerpt(' '.join(lines[i:i + 4]), words)}


def search_approved_documents(db, user, query, project='', document_ids=None):
    """Search approved extracted text using the existing index and ranker. Never include an unfiled upload."""
    words = _terms(query)
    if not words:
        return []
    stmt = _approved_text().where(IntakeItem.text.is_not(None))
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    found = _ranked(db, stmt,
                    kind='document', ident=Document.id, project_id=Document.project_id,
                    title=Document.name, content=IntakeItem.text, created=Document.created_at,
                    allowed=visible_project_ids(db, user), project=project, words=words)
    results = []
    seen = set()
    for hit in found:
        if hit.id in seen:
            continue
        seen.add(hit.id)
        proof = approved_document_proof(db, user, hit.id)
        if not proof or (project and str(proof['project']).casefold() != project.casefold()):
            continue
        current = (str(proof['title']) + ' ' + proof['text']).casefold()
        if not any(word in current for word in words):
            continue
        results.append({'id': hit.id, 'project_id': proof['project_id'], 'project': proof['project'],
                        'title': proof['title'], **document_passage(proof['text'], words),
                        'version': proof['version']})
        if len(results) == MAX_RESULTS:
            break
    return results

TOOL = protocol.Tool(
    'search_records', 'Search project records',
    'Find past agreements, site notes, task descriptions, file names and approved extracted document text. '
    'Use a few important words, for example kitchen tiles. Results have verified sources.',
    {'query': {'type': 'string', 'maxLength': 200},
     'project': {'type': 'string', 'maxLength': 200}}, ['query'], handler=search,
)


def citation_allowed(link, allowed, role):
    if link.get('kind') != 'source':
        return True
    return (type(link.get('project_id')) is int
            and (allowed is None or link['project_id'] in allowed)
            and (link.get('record_kind') != 'conversation' or role in PROPOSERS))
