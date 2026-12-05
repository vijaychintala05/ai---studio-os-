"""The extra columns each create form saves on the record itself: (label, kind, max length).

Pure data with no imports, so the forms, the screens and the chat's data catalog all read the same definitions.
"""

# Names used by both the chat card and the approvals Inbox.
SHARED_LABELS = {'title': 'Title'}

PROJECT_FIELDS = {
    'start_date': ('Start date', 'date', 30),
    'end_date': ('Target end date', 'date', 30),
    'project_code': ('Project code', 'text', 40),
    'project_type': ('Project type', 'text', 60),
    'manager': ('Project manager', 'text', 150),
    'description': ('Description', 'textarea', 2000),
}
TASK_FIELDS = {
    'priority': ('Priority', 'select', 20),
    'start_date': ('Start date', 'date', 30),
    'description': ('Description', 'textarea', 2000),
}
PERSON_FIELDS = {
    'email': ('Email', 'email', 200),
    'phone': ('Phone', 'tel', 20),
    'designation': ('Designation', 'text', 100),
    'department': ('Department', 'text', 100),
    'joining_date': ('Joining date', 'date', 30),
}
