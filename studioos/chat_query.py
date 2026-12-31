"""Read-only chat queries over a reader's graph catalog."""
from functools import lru_cache
from hashlib import sha256
import json
import os
import re

from sqlalchemy import select

from . import chat_query_records, graph_core as graph, graph_query, universal_engine, views_core
from .chat_card_words import EMPTIED, figure_label, label
from .work_rules_core import CLOSED_TASK_STATUSES
from .db import Document, Party, Project, Task, User
from .mcp_protocol import Tool
from .party_access import visible_party_ids

MAX_ROWS = 15
MY_TASKS = {
    'en': re.compile(r'(?:what tasks are open for me|(?:show |list )?my open tasks)[?.!]*', re.I),
    'hi': re.compile(r'(?:मेरे खुले काम|मेरे कौन से काम बाकी हैं)[?.!।]*'),
    'te': re.compile(r'(?:నా పెండింగ్ పనులు|నాకు పెండింగ్‌లో ఉన్న పనులు)[?.!]*'),
    'hinglish': re.compile(r'(?:mere open tasks|mere kaunse tasks pending hain)[?.!]*', re.I),
}
SCOPE_MARKER = '\nCHAT-QUERY-SCOPE: '
READ_ALIASES = {
    'projects': 'system.project', 'tasks': 'system.task', 'clients': 'system.client',
    'suppliers': 'system.supplier', 'vendors': 'system.supplier', 'documents': 'system.document',
    'site updates': 'system.site_update', 'site reports': 'system.site_update', 'task comments': 'system.task_comment',
    'invoices': 'system.invoice', 'sales invoices': 'system.invoice', 'supplier payments': 'system.payment',
    'accounts': 'system.account', 'journals': 'system.journal', 'bills': 'system.bill', 'supplier bills': 'system.bill',
    'bank lines': 'system.bank_line', 'bank statement lines': 'system.bank_line',
}
LOCAL_READ_REQUESTS = {
    'hi': {
        'मेरे प्रोजेक्ट दिखाओ': 'system.project', 'काम दिखाओ': 'system.task',
        'फ़ाइलें दिखाओ': 'system.document', 'चालान दिखाओ': 'system.invoice',
        'साइट की जानकारी दिखाओ': 'system.site_update', 'लंबित अनुरोध दिखाओ': 'system.approval',
    },
    'te': {
        'నా ప్రాజెక్టులు చూపించండి': 'system.project', 'పనులు చూపించండి': 'system.task',
        'ఫైళ్లు చూపించండి': 'system.document', 'ఇన్వాయిస్‌లు చూపించండి': 'system.invoice',
        'సైట్ సమాచారం చూపించండి': 'system.site_update', 'పెండింగ్ అభ్యర్థనలు చూపించండి': 'system.approval',
    },
    'hinglish': {
        'mere projects dikhao': 'system.project', 'tasks dikhao': 'system.task',
        'files dikhao': 'system.document', 'invoices dikhao': 'system.invoice',
        'site updates dikhao': 'system.site_update', 'pending approvals dikhao': 'system.approval',
    },
}
PAY_FIELD = re.compile(r'(?:^|_)(?:salary|salaries|payroll|wage|wages)(?:_|$)')
DENIED = 'I could not find matching records you can see. Check the lookup details and try again.'
SYSTEM_MODELS = {
    'system.task': Task, 'system.project': Project, 'system.client': Party,
    'system.supplier': Party, 'system.document': Document, 'system.user': User,
}


def enabled():
    from .settings_catalog import saved_value
    saved = saved_value('chat_cards')
    return saved if saved is not None else os.getenv('STUDIOOS_CHAT_CARDS', 'false').strip().casefold() == 'true'


def active_projects(db, allowed):
    query = select(Project.id).where(Project.deleted_at.is_(None))
    if allowed is not None:
        query = query.where(Project.id.in_(allowed))
    return set(db.scalars(query))


def replay(db, user, stored, scopes, *, allow_without_cards=False):
    """Run a stored lookup again as this person, with their access today.

    Returns (result, changed). ``scopes`` is ``scopes_still_covered`` for the person now. Raises ValueError if chat cards
    are off, or the person's role changed or they lost a project since the lookup was made. A lookup whose data changed
    is shown fresh, never hidden."""
    if (not enabled() and not allow_without_cards) or stored['scope'] not in scopes:
        raise ValueError('Chat access changed')
    result, current = query(db, user, stored['args'])
    return result, stored['fingerprint'] != current['fingerprint']


def scope_key(role, projects):
    return sha256(json.dumps([role, sorted(projects)], separators=(',', ':')).encode()).hexdigest()


def scopes_still_covered(role, projects):
    """The saved fingerprints that prove the person has lost nothing: same role, and no project they cannot see now.

    A fingerprint cannot be read back, so this lists the ones a smaller access would have had: before the newest
    projects were added, or before the person was given one older project. A match is exact, so anything else (a lost
    project, another role, several older projects given at once) stays hidden as before."""
    return _covered(role, tuple(sorted(projects)))


@lru_cache(maxsize=64)
def _covered(role, ordered):
    smaller = [ordered[:n] for n in range(len(ordered) + 1)]
    smaller += [ordered[:n] + ordered[n + 1:] for n in range(len(ordered))]
    return frozenset(scope_key(role, projects) for projects in smaller)


class QueryResolver(graph_query.Resolver):
    def __init__(self, db, user):
        super().__init__(db, user, site=True)
        self.projects = active_projects(db, self.allowed)
        self._screen_nodes_loaded = set()

    def can_project(self, project_id):
        return self.allowed is None if project_id is None else project_id in self.projects

    def _load_screen_nodes(self, kind):
        if kind in self._screen_nodes_loaded:
            return
        if kind == 'system.document':
            from .documents_routes import visible_documents
            rows = visible_documents(user=self.user, db=self.db, limit=graph_query.MAX_BASE_ROWS + 1)
        else:
            from .main import get_projects, get_tasks
            rows = (get_tasks if kind == 'system.task' else get_projects)(user=self.user, db=self.db)
        if len(rows) > graph_query.MAX_BASE_ROWS:
            raise ValueError('The lookup exceeds the record limit.')
        fields = graph.SYSTEM_TYPES[kind]['attrs']
        label_field = graph.SYSTEM_TYPES[kind]['label']
        for row in rows:
            self._nodes[(kind, row['id'])] = {
                'type': kind, 'id': row['id'], 'label': row[label_field],
                'project_id': row.get('project_id'),
                'values': {name: row.get(name) for name in fields if name in row and name != 'relative_path'},
            }
        self._screen_nodes_loaded.add(kind)

    def system_node(self, kind, obj_id):
        if kind in ('system.task', 'system.project', 'system.document'):
            self._load_screen_nodes(kind)
            return self._nodes.get((kind, obj_id))
        return super().system_node(kind, obj_id)

    def base_rows(self, base):
        if base in chat_query_records.FIELDS:
            return chat_query_records.rows(self.db, self.user, base, self.projects, graph_query.MAX_BASE_ROWS)
        if base in ('system.task', 'system.project', 'system.document'):
            self._load_screen_nodes(base)
            return [node for (kind, _), node in self._nodes.items() if kind == base]
        model = SYSTEM_MODELS.get(base)
        if model is None:
            return [row for row in super().base_rows(base)
                    if row['project_id'] is None or self.can_project(row['project_id'])]
        query = select(model).order_by(model.id)
        if model is Party:
            query = query.where(model.deleted_at.is_(None))
        if model is Party:
            from .project_links import CLIENT_KINDS, VENDOR_KINDS
            kinds = CLIENT_KINDS if base == 'system.client' else VENDOR_KINDS
            query = query.where(Party.kind.in_(kinds))
            parties = visible_party_ids(self.db, self.user, self.projects if self.allowed is not None else None)
            if parties is not None:
                query = query.where(Party.id.in_(parties))
        elif model is User:
            query = query.where(User.active.is_(True))
            if self.user.role != 'admin':
                query = query.where(User.id == self.user.id)
        records = self.db.scalars(query.limit(graph_query.MAX_BASE_ROWS + 1)).all()
        if len(records) > graph_query.MAX_BASE_ROWS:
            raise ValueError('The lookup exceeds the record limit.')
        if model is Party:
            return [{'id': row.id, 'type': base, 'label': row.name,
                     'values': {'name': row.name, 'trade': row.trade}} for row in records]
        return [self.system_node(base, row.id) for row in records]


# The one detail a chat lookup may read through a link: the linked thing's name. Core records only, so the engine's own
# access check for that record (party, project, task, file) decides whether it is shown.
LINK_NAMES = {'system.supplier': 'name', 'system.client': 'name', 'system.user': 'display_name', 'system.project': 'name',
              'system.task': 'title', 'system.document': 'name'}


def _check_fields(catalog, base, args):
    if base in SYSTEM_MODELS:
        available = set(graph.SYSTEM_TYPES[base]['attrs']) - {'relative_path', 'gstin'}
        if base == 'system.task':
            available.add('project')
    else:
        available = {name for name, field in catalog['types'][base]['fields'].items()
                     if (base, name) not in catalog['finance_only_fields'] and field['type'] != 'reference'}
        if 'project' not in catalog['types'][base]['fields']:
            available.add('project')
        if base not in chat_query_records.FIELDS:
            available |= {f'{name}.{LINK_NAMES[field["target"]]}' for name, field in catalog['types'][base]['fields'].items()
                          if field['type'] == 'reference' and field.get('target') in LINK_NAMES
                          and (base, name) not in catalog['finance_only_fields']}
    default = graph.SYSTEM_TYPES[base]['label'] if base in SYSTEM_MODELS else next(
        (name for name in catalog['types'][base]['fields'] if name in available), 'project')
    defaults = {name: list(fields) for name, (_, fields) in chat_query_records.FIELDS.items()}
    defaults['system.site_update'].insert(0, 'project')
    defaults.update({
        'system.task': ['title', 'project', 'assignee', 'due_date', 'status', 'progress'],
        'system.project': ['name', 'stage', 'location', 'start_date'],
        'system.document': ['name', 'doc_type'],
        'system.client': ['name', 'trade'],
        'system.supplier': ['name', 'trade'],
    })
    fields = args.get('fields', defaults.get(base, [default]))
    filters = args.get('filters', [])
    if (not isinstance(fields, list) or not 1 <= len(fields) <= 8
            or any(not isinstance(field, str) or field not in available for field in fields)):
        raise ValueError('Choose readable fields.')
    if not isinstance(filters, list) or len(filters) > graph.MAX_FILTERS:
        raise ValueError('Choose a bounded list of filters.')
    for item in filters:
        if (not isinstance(item, dict) or not isinstance(item.get('path'), str)
                or item['path'] not in available or not isinstance(item.get('op'), str)):
            raise ValueError('Choose readable filter fields.')
    return fields, filters, available


CUSTOM_FORMS = {'system.task': 'task', 'system.project': 'project'}


def _add_custom_columns(db, base, result):
    """Show the firm's own extra fields next to the standard ones, read through the same reader as every screen.

    Only rows the query already allowed are touched, so the access rules are unchanged."""
    form = CUSTOM_FORMS.get(base)
    if form is None or result.get('mode') != 'list' or not result['rows']:
        return
    from . import form_fields

    values = form_fields.custom_values(db, form, [row['record_id'] for row in result['rows']])
    names = [(name, text) for name, text in form_fields.custom_labels(db, form)
             if any(item['name'] == name for found in values.values() for item in found)]
    for name, text in names:
        result['column_labels'].append(text)
        for row in result['rows']:
            found = next((item['value'] for item in values.get(row['record_id'], []) if item['name'] == name), '(none)')
            row['cells'].append(found)


def query(db, user, args):
    base = args['type']
    catalog = graph_query.report_catalog(db)
    catalog['system_bases'] = SYSTEM_MODELS
    catalog['types'].update(chat_query_records.catalog_entries(user))
    if base not in SYSTEM_MODELS and base not in catalog['types']:
        raise ValueError('Choose an available record type.')
    catalog['finance_only_fields'] = {
        (kind, name) for kind, spec in catalog['types'].items() for name, field in spec['fields'].items()
        if (not universal_engine.can_read_field(user, field)
            or (user.role != 'admin' and PAY_FIELD.search(name)))
    }
    if user.role != 'admin' and PAY_FIELD.search(base):
        raise ValueError('Choose a record type you can see.')
    fields, filters, available = _check_fields(catalog, base, args)
    if base == 'system.task':
        me = (user.username, (user.display_name or '').strip())
        filters = [{'path': 'assignee', 'op': 'in', 'value': list(dict.fromkeys(filter(None, me)))}
                   if item == {'path': 'assignee', 'op': 'eq', 'value': '$me'} else item for item in filters]
    resolver = QueryResolver(db, user)
    definition = {'key': 'chat_query', 'title': graph.node_title(catalog, base), 'base': base,
                  'columns': fields, 'filters': filters, 'limit': args.get('limit', MAX_ROWS),
                  'sort': args.get('sort', 'group')}
    aggregate = args.get('aggregate')
    group_by = args.get('group_by')
    if aggregate:
        measure = {'agg': aggregate}
        if aggregate == 'sum':
            field = args.get('sum_field')
            if field not in available:
                raise ValueError('Choose a readable field to add.')
            measure['path'] = field
        definition.update(figure=True, measures=[measure])
    if group_by:
        if aggregate not in ('count', 'sum') or group_by not in available:
            raise ValueError('Choose a readable field to group by.')
        definition.pop('figure', None)
        definition.update(group_by=[group_by], columns=[], sort='measure_desc')
    views_core.checked(catalog, definition)
    if base not in SYSTEM_MODELS and base not in chat_query_records.FIELDS:
        resolver.pushed[base] = views_core.pushable_filters(catalog, definition, universal_engine._today())
    result = views_core.run(resolver, catalog, definition, universal_engine._today())
    # Hash the visible output so replay rechecks record-level access as well as role and membership.
    _add_custom_columns(db, base, result)
    result['language'] = args.get('language', 'en')
    if base == 'system.task' and {'path': 'assignee', 'op': 'eq', 'value': '$me'} in args.get('filters', []):
        if all({'path': 'status', 'op': 'ne', 'value': status} in filters for status in CLOSED_TASK_STATUSES):
            result['filter_summary'] = 'Open tasks assigned to you'
        else:
            result['filter_summary'] = 'Tasks assigned to you'
    visible = {key: value for key, value in result.items() if key not in ('scanned', 'as_of')}
    fingerprint = sha256(json.dumps(visible, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return result, {'scope': scope_key(user.role, resolver.projects), 'args': args, 'fingerprint': fingerprint}


TOOL = Tool(
    'chat_query', 'Look up firm records',
    'Read permitted records. Use filters with path, op and value. Use count or sum for figures. Use group_by with count for a chart. '
    'Use group_by with sum and sum_field to compare totals by a readable field. '
    'For tasks use title, project, assignee, due_date, status and progress. Built-in types: '
    'system.task, system.project, system.client, system.supplier, system.document, system.user. '
    'A linked name is field.name, e.g. supplier.name. '
    'Set language to en, hi, te or hinglish to match the question. Use assignee eq $me for the signed-in person. Other bases include system.site_update, system.task_comment and system.approval. '
    'Finance staff can query system.invoice, system.payment, system.account, system.journal, system.bill and system.bank_line. Active firm-defined types use their catalog keys.',
    {
        'type': {'type': 'string', 'maxLength': 80},
        'fields': {'type': 'array', 'maxItems': 8, 'items': {'type': 'string'}},
        'filters': {'type': 'array', 'maxItems': graph.MAX_FILTERS, 'items': {
            'type': 'object', 'properties': {
                'path': {'type': 'string'}, 'op': {'type': 'string'}, 'value': {},
            }, 'required': ['path', 'op'], 'additionalProperties': False,
        }},
        'sort': {'type': 'string', 'enum': ['group', 'first_column']},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': MAX_ROWS},
        'aggregate': {'type': 'string', 'enum': ['count', 'sum']},
        'language': {'type': 'string', 'enum': ['en', 'hi', 'te', 'hinglish']},
        'group_by': {'type': 'string', 'maxLength': 80},
        'sum_field': {'type': 'string', 'maxLength': 80},
    },
    required=('type',), handler=query,
)


def my_tasks(text, project=None):
    """Recognize the common personal task-list request without a model call."""
    for language, pattern in MY_TASKS.items():
        if pattern.fullmatch(text.strip()):
            filters = [{'path': 'assignee', 'op': 'eq', 'value': '$me'},
                       *({'path': 'status', 'op': 'ne', 'value': status} for status in CLOSED_TASK_STATUSES)]
            if project:
                filters.append({'path': 'project', 'op': 'eq', 'value': project})
            return {'type': 'system.task', 'filters': filters, 'language': language}
    return None

def simple_request(text):
    text = text.strip().casefold().rstrip('.?!।').strip()
    for language, requests in LOCAL_READ_REQUESTS.items():
        if text in requests:
            return {'type': requests[text], 'language': language}
    request = re.fullmatch(r'(?:show|review|open) ticket #?([1-9][0-9]{0,17})[.!?]*', text)
    if request:
        return {'type': 'system.approval', 'filters': [
            {'path': 'ticket', 'op': 'eq', 'value': int(request[1])},
        ]}
    if re.fullmatch(r'(?:show |list )?(?:my |waiting |pending )?(?:approvals|change requests)[.!?]*', text):
        return {'type': 'system.approval'}
    request = re.fullmatch(r'(?:show|list) (?:me )?(?:all )?([a-z ]+)[.!?]*', text)
    base = READ_ALIASES.get(request[1].strip()) if request else None
    return {'type': base} if base else None


def largest_supplier_request(text):
    if re.fullmatch(r'\s*(?:which|what)\s+(?:supplier|vendor)\s+(?:do we|we)\s+owe\s+(?:the\s+)?most\s*[?.!]*\s*', text or '', re.I):
        return {'type': 'system.bill', 'aggregate': 'sum', 'sum_field': 'outstanding',
                'group_by': 'supplier_key', 'limit': 1,
                'filters': [{'path': 'outstanding', 'op': 'gt', 'value': 0}]}
    return None


def summary(result):
    language = result.get('language')
    count = label(language, 'Showing {shown} of {total} matching records.',
                  shown=len(result['rows']), total=result['matched'])
    filters = result.get('filter_summary')
    return f'{label(language, filters)}. {count}' if filters else count


def denied(language='en'):
    return label(language if isinstance(language, str) else 'en', DENIED)


def reply(result):
    language = result.get('language')
    if not result['matched']:
        return denied(language)
    if result['mode'] == 'grouped':
        return '\n'.join(f"{row['group'][0]}: {row['values'][0]}" for row in result['rows'])
    if result['mode'] == 'figure':
        return '\n'.join(f"{figure_label(language, figure['label'])}: {figure['value']}" for figure in result['figures'])
    lines = [summary(result)]
    labels = result['column_labels']
    for row in result['rows']:
        lines.append(' · '.join(f'{label(language, name)}: {value[:400]}' for name, value in zip(labels, row['cells'])))
    return '\n'.join(lines)


def refreshed_reply(result, changed):
    """The words for a lookup run again: today's answer, or a plain note when the change emptied the list."""
    if changed and not result['matched']:
        return label(result.get('language'), EMPTIED)
    return reply(result)


def answer(result, snapshot):
    from . import chat_cards

    output = {'reply': reply(result), 'query_scope': snapshot}
    try:
        cards = chat_cards.build(result)
    except ValueError:
        cards = []
    if cards:
        if result['base'] == 'system.approval' and result['mode'] == 'list' and result['matched'] == 1:
            output['approval_id'] = result['rows'][0]['record_id']
        output['record_cards'] = cards
        if result['mode'] == 'list':
            output['record_summary'] = summary(result)
    return output
