"""The field registry: every field a project, task or person create form carries, defined once.

Pure data and tiny helpers with no imports, so the forms, the screens, the approval tickets, the chat's data catalog and
`graph_core` (which loads this file by path in database-free tests) all read the same definitions.

One row per field. A row says:
  label      what people read, in plain English (a test fails if a screen retypes it)
  kind       text | textarea | date | select | email | tel | project | person | password
  max        longest text accepted for an extra field (None for a core field)
  required   whether the form insists on it from the start (the owner can make an extra field required or optional later)
  core       True for the columns the create form always has; False for the extra columns saved on the record itself
  options    the name of a list the server supplies ('project_types' or 'priorities'), for a select
  ticket_key the key an approval ticket uses when it differs from the form's name (the task form's project_id is 'project')

To add a field to a form: add one row here, add the column and its migration (see AGENTS.md), and nothing else. The
approval ticket's allowed keys, the form specs (`form_fields.form_specs`), the browser's forms and the chat catalog follow.
"""


def _row(key, label, kind, max=None, required=False, core=False, options=None, ticket_key=None):
    return {'key': key, 'label': label, 'kind': kind, 'max': max, 'required': required, 'core': core,
            'options': options, 'ticket_key': ticket_key or key}


REGISTRY = {
    'project': (
        _row('name', 'Project name', 'text', required=True, core=True),
        _row('location', 'Location', 'text', core=True),
        _row('client_phone', 'Client phone', 'tel', core=True),
        _row('start_date', 'Start date', 'date', 30),
        _row('end_date', 'Target end date', 'date', 30),
        _row('project_code', 'Project code', 'text', 40),
        _row('project_type', 'Project type', 'text', 60, options='project_types'),
        _row('manager', 'Project manager', 'text', 150),
        _row('description', 'Description', 'textarea', 2000),
    ),
    'task': (
        _row('project_id', 'Project', 'project', required=True, core=True, ticket_key='project'),
        _row('title', 'Task title', 'text', required=True, core=True),
        _row('assignee', 'Assignee', 'person', core=True),
        _row('due_date', 'Due date', 'date', core=True),
        _row('priority', 'Priority', 'select', 20, options='priorities'),
        _row('start_date', 'Start date', 'date', 30),
        _row('description', 'Description', 'textarea', 2000),
    ),
    'person': (
        _row('username', 'Username', 'text', required=True, core=True),
        _row('display_name', 'Display name', 'text', required=True, core=True),
        _row('role', 'Role', 'select', required=True, core=True),
        _row('password', 'Password', 'password', required=True, core=True),
        _row('email', 'Email', 'email', 200),
        _row('phone', 'Phone', 'tel', 20),
        _row('designation', 'Designation', 'text', 100),
        _row('department', 'Department', 'text', 100),
        _row('joining_date', 'Joining date', 'date', 30),
    ),
}

# Keys an approval ticket may carry for a create form that are not fields a person fills in on the form itself
# (they come from pickers, the review editor or the server).
TICKET_ONLY_KEYS = {
    'project': ('client', 'amount_paise', 'stage', 'company_id', 'client_id', 'custom', 'service_type', 'cost_centre',
                'contract_value_paise', 'contract_status', 'budget_status', 'project_plan', 'milestones'),
    'task': ('progress', 'custom'),
    'person': (),
}


def extra_fields(form):
    """{key: (label, kind, max length)} for the extra columns saved on the record itself."""
    return {row['key']: (row['label'], row['kind'], row['max']) for row in REGISTRY[form] if not row['core']}


def core_fields(form):
    """((key, label, kind, required), ...) for the columns every create form has."""
    return tuple((row['key'], row['label'], row['kind'], row['required']) for row in REGISTRY[form] if row['core'])


def ticket_keys(form):
    """Every key a create-form approval ticket may carry: the form's own fields plus the ticket-only keys."""
    return frozenset(row['ticket_key'] for row in REGISTRY[form]) | frozenset(TICKET_ONLY_KEYS[form])


def label_of(form, key):
    return next((row['label'] for row in REGISTRY[form] if key in (row['key'], row['ticket_key'])), None)


PROJECT_FIELDS = extra_fields('project')
TASK_FIELDS = extra_fields('task')
PERSON_FIELDS = extra_fields('person')
