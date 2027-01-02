"""Server-built chat cards with a bounded component tree and separate data model."""
import datetime as dt
import re

from .approval_facts import day_words
from .chat_card_words import figure_label, label
from .work_rules_core import CLOSED_TASK_STATUSES

ISO_DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
MAX_DEPTH = 5
MAX_NODES = 36
MAX_TEXT = 400
MAX_CARDS = 15
VIEWS = {
    'system.task': 'tasks', 'system.project': 'projects', 'system.document': 'documents',
    'system.site_update': 'site', 'system.task_comment': 'tasks', 'system.approval': 'tickets',
    'system.invoice': 'sales', 'system.payment': 'books',
    'system.client': 'projects', 'system.supplier': 'projects', 'system.user': 'account',
}
SCREENS = frozenset((*VIEWS.values(), 'universal', 'tickets', 'books', 'site'))
CONTAINERS = frozenset(('Card', 'Row', 'Column', 'List', 'Table'))
TEXT_COMPONENTS = frozenset(('Text', 'Badge', 'Link', 'Button'))
DATA_KEY = re.compile(r'v[0-9]{1,3}')


def validate_card(card):
    """Reject unknown components, unexpected properties and unresolved bindings."""
    if not isinstance(card, dict) or set(card) != {'component', 'dataModel'}:
        raise ValueError('Invalid card envelope.')
    data = card['dataModel']
    if not isinstance(data, dict) or len(data) > MAX_NODES or any(
        not isinstance(key, str) or not DATA_KEY.fullmatch(key)
        or not isinstance(value, str) or len(value) > MAX_TEXT for key, value in data.items()
    ):
        raise ValueError('Invalid card data.')
    nodes = 0

    def walk(node, depth):
        nonlocal nodes
        nodes += 1
        if (nodes > MAX_NODES or depth > MAX_DEPTH or not isinstance(node, dict)
                or not isinstance(node.get('type'), str)):
            raise ValueError('Invalid card component.')
        kind = node['type']
        if kind in CONTAINERS:
            if set(node) != {'type', 'children'} or not isinstance(node['children'], list):
                raise ValueError('Invalid card children.')
            for child in node['children']:
                walk(child, depth + 1)
            return
        if kind == 'Chart':
            if set(node) != {'type', 'text', 'series'} or not isinstance(node['series'], list) or not 1 <= len(node['series']) <= MAX_CARDS:
                raise ValueError('Invalid chart series.')
            for point in node['series']:
                if (not isinstance(point, dict) or set(point) != {'label', 'count'}
                        or not isinstance(point['label'], str) or not point['label'].startswith('/')
                        or point['label'][1:] not in data
                        or type(point['count']) is not int or not 0 <= point['count'] <= 50000):
                    raise ValueError('Invalid chart point.')
        elif kind == 'Progress':
            if (set(node) != {'type', 'value', 'text'} or type(node['value']) is not int
                    or not 0 <= node['value'] <= 100):
                raise ValueError('Invalid card progress.')
        elif kind == 'Link':
            if set(node) not in ({'type', 'text', 'view'}, {'type', 'text', 'view', 'recordId'}):
                raise ValueError('Invalid card link.')
            if not isinstance(node['view'], str) or node['view'] not in SCREENS:
                raise ValueError('Invalid card destination.')
            if 'recordId' in node and (node['view'] not in ('projects', 'tasks', 'documents')
                                       or type(node['recordId']) is not int or node['recordId'] < 1):
                raise ValueError('Invalid card record link.')
        elif kind == 'Button':
            props = {'type', 'text', 'token', 'action', 'cardId'}
            if node.get('action') != 'complete':
                props.add('field')
            if (set(node) != props or node['action'] not in ('complete', 'due_date', 'reassign', 'comment')
                    or type(node['cardId']) is not int or node['cardId'] < 1
                    or not isinstance(node['token'], str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{43}', node['token'])):
                raise ValueError('Invalid card action.')
            if 'field' in node and (not isinstance(node['field'], str) or not node['field'].startswith('/')
                                    or node['field'][1:] not in data):
                raise ValueError('Invalid action field binding.')
        elif kind not in TEXT_COMPONENTS or set(node) != {'type', 'text'}:
            raise ValueError('Unknown card component.')
        binding = node['text']
        if not isinstance(binding, str) or not binding.startswith('/') or binding[1:] not in data:
            raise ValueError('Invalid card text binding.')

    walk(card['component'], 1)
    if card['component']['type'] != 'Card':
        raise ValueError('A card must have a Card root.')
    return card


def _card(title, fields, *, view=None, record_id=None, status=None, progress=None, overdue=False, language='en'):
    data = {}

    def bound(kind, text, **props):
        key = f'v{len(data)}'
        data[key] = str(text)[:MAX_TEXT]
        return {'type': kind, 'text': f'/{key}', **props}

    nodes = [bound('Text', title)]
    if status:
        nodes.append(bound('Badge', status))
    if overdue:
        nodes.append(bound('Badge', label(language, 'Overdue')))
    nodes.extend({'type': 'Row', 'children': [bound('Text', label(language, name)), bound('Text', value)]}
                 for name, value in fields)
    if progress is not None:
        nodes.append(bound('Progress', label(language, '{n}% complete', n=progress), value=progress))
    if view:
        props = {'recordId': record_id} if record_id else {}
        nodes.append(bound('Link', label(language, 'Open'), view=view, **props))
    return validate_card({'component': {'type': 'Card', 'children': nodes}, 'dataModel': data})


def build(result):
    """Use only values projected by the governed query."""
    if not result['matched']:
        return []
    language = result.get('language', 'en')
    translated_title = label(language, result['title'])
    if result['mode'] == 'grouped':
        data = {'v0': label(language, result['group_labels'][0])}
        series = []
        for index, row in enumerate(result['rows'], 1):
            if index > MAX_CARDS:
                break
            key = f'v{index}'
            data[key] = row['group'][0][:MAX_TEXT]
            series.append({'label': f'/{key}', 'count': int(row['numbers'][0])})
        return [validate_card({'component': {'type': 'Card', 'children': [
            {'type': 'Text', 'text': '/v0'}, {'type': 'Chart', 'text': '/v0', 'series': series},
        ]}, 'dataModel': data})]
    if result['mode'] == 'figure':
        return [_card(translated_title, [(figure_label(language, item['label']), item['value']) for item in result['figures']], language=language)]
    base = result['base']
    view = VIEWS.get(base, 'universal')
    labels = result['column_labels']
    cards = []
    for row in result['rows'][:MAX_CARDS]:
        fields = list(zip(labels, row['cells']))
        values = dict(fields)
        title = (values.get('title') or values.get('name') or values.get('display name') or values.get('invoice number')
                 or values.get('payment reference') or f"{translated_title} #{row['record_id']}")
        fields = [(label, value) for label, value in fields if value != '(none)'
                  and label not in ('title', 'name', 'display name', 'invoice number', 'payment reference')]
        status, progress, overdue = None, None, False
        if base == 'system.task':
            status = values.get('status')
            raw = values.get('progress', '')
            if raw.isascii() and raw.isdecimal() and len(raw) <= 3 and 0 <= int(raw) <= 100:
                progress = int(raw)
            due = values.get('due date', '')
            try:
                overdue = status is not None and status not in CLOSED_TASK_STATUSES and dt.date.fromisoformat(due) < dt.date.fromisoformat(result['as_of'])
            except ValueError:
                pass
            fields = [(label, value) for label, value in fields if label not in ('status', 'progress')]
        if base == 'system.approval':              # every one of these waits: its number and name say which
            fields = [(label, value) for label, value in fields if label != 'status']
        fields = [(name, day_words(value) if ISO_DAY.fullmatch(value) else value) for name, value in fields]
        record_id = row['record_id'] if base in ('system.task', 'system.project', 'system.document') else None
        cards.append(_card(title, fields, view=view, record_id=record_id, status=status,
                           progress=progress, overdue=overdue, language=language))
    return cards


A2UI_VERSION = 'v0.9.1'
A2UI_CATALOG = 'https://studioos.local/a2ui/chat-cards/v1'


def a2ui_messages(cards, message_id):
    """Encode the validated StudioOS catalog in the A2UI v0.9.1 envelope."""
    messages = []
    for index, card in enumerate(cards[:MAX_CARDS]):
        try:
            validate_card(card)
        except ValueError:
            continue
        surface_id = f'chat-{message_id}-{index}'
        components = []

        def add(node):
            component_id = 'root' if not components else f'node-{len(components)}'
            component = {'id': component_id, 'component': node['type']}
            components.append(component)
            for key, value in node.items():
                if key == 'children':
                    component[key] = [add(child) for child in value]
                elif key in ('text', 'field'):
                    component[key] = {'path': value}
                elif key == 'series':
                    component[key] = [{'label': {'path': point['label']}, 'count': point['count']}
                                      for point in value]
                elif key != 'type':
                    component[key] = value
            return component_id

        add(card['component'])
        messages.extend([
            {'version': A2UI_VERSION, 'createSurface': {'surfaceId': surface_id, 'catalogId': A2UI_CATALOG}},
            {'version': A2UI_VERSION, 'updateDataModel': {'surfaceId': surface_id, 'value': card['dataModel']}},
            {'version': A2UI_VERSION, 'updateComponents': {'surfaceId': surface_id, 'components': components}},
        ])
    return messages
