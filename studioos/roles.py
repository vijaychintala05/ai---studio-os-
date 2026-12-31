"""The one place that says which role may do what.

Every other module imports its role lists from here (a test fails if a second copy of one appears). To change who
may see money, approve, or work on sites, change it here and nowhere else.

Roles: admin (the owner), manager, architect, site_engineer, accounts, viewer. The server always re-checks these;
nothing in the browser or the AI prompt is a permission.
"""

ALL_ROLES = ('admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer')

# Money
MONEY_READ_ROLES = ('admin', 'manager', 'accounts')      # budgets, costs, rates: a site engineer never sees them
MONEY_WRITE_ROLES = ('admin', 'manager', 'accounts')
AMOUNT_ROLES = ('admin', 'accounts', 'manager')          # amounts inside Books and the chat's bookkeeping answers
PERIOD_READ_ROLES = ('admin', 'accounts', 'manager')     # month-close status
RATE_ROLES = ('admin', 'manager', 'accounts')            # time rates and what a person costs
PARTY_READ_ROLES = ('admin', 'manager', 'accounts')      # client and supplier details with money
CHART_EDIT_ROLES = MONEY_WRITE_ROLES                     # who drafts chart-of-accounts changes (plan D6: narrowing it is the owner's call)
BOOKS_ROLES = ('admin', 'accounts')                      # post to Books
TAX_ROLES = ('admin', 'accounts')                        # tax data
CONTACT_ROLES = ('admin', 'accounts', 'manager', 'architect')
SITE_EXPENSE_ROLES = ('admin', 'manager', 'site_engineer')

# Projects and work
PEOPLE_INSIGHT_ROLES = ('admin', 'manager')                  # see other staff's time and leave, and compare people
ALL_PROJECTS_ROLES = ('admin', 'manager', 'accounts')    # see every project, not just assigned ones
WORK_ROLES = ('admin', 'manager', 'architect', 'site_engineer')
TIME_LOG_ROLES = WORK_ROLES                               # add time and start a timer (Accounts and viewers do not log time)
TASK_SCREEN_ROLES = (*WORK_ROLES, 'viewer')              # roles whose navigation includes the Tasks page
CHAT_ROLES = WORK_ROLES                                  # project chat
PHOTO_ROLES = WORK_ROLES                                 # snag photos
PORTAL_STAFF_ROLES = ('admin', 'manager', 'architect')   # speak to a client for the studio
PROJECT_UPDATE_ROLES = ('admin', 'manager', 'architect')  # write a project's weekly update
CLIENT_LINK_ROLES = ('admin', 'manager')                 # see a project's portal people and make their one-time sign-in link (a manager: only on projects they can see)
STAFF_WRITE_ROLES = ('accounts', 'admin', 'architect', 'manager', 'site_engineer')
VIEW_PROPOSER_ROLES = ('admin', 'manager', 'architect', 'site_engineer', 'accounts')

# Approving and managing
RECORD_CHANGE_ANY_ROLES = ('admin', 'manager')          # change anyone's custom record when "own records only" is on
APPROVER_ROLES = ('admin', 'manager')                    # approve and save drafts
MANAGE_ROLES = ('admin', 'manager')                      # time and calendar rules
BROAD_SCOPE_ROLES = ('admin', 'manager')                 # a system or role view changes what other people see
RECORD_APPROVER_ROLES = ('manager', 'accounts')          # approvers named on graph records (Admin can always approve)
ADMIN_ONLY = ('admin',)

# People tab (phase 1). Who may open the directory and org chart (other staff see only themselves), and who may propose a
# change to a person's details or job. The owner approves; a salary stays owner only (ADMIN_ONLY) and an hourly cost
# stays with RATE_ROLES. Emergency contacts and leave are seen by PEOPLE_INSIGHT_ROLES and the person themselves.
PEOPLE_DIRECTORY_ROLES = MANAGE_ROLES
PEOPLE_EDIT_ROLES = MANAGE_ROLES

# Who may propose each kind of change. Anyone allowed here still only creates a draft; a person approves it.
PROJECT_MANAGE_ROLES = ('admin', 'manager')              # projects, clients, suppliers, form suggestions
TASK_CREATE_ROLES = ('admin', 'manager', 'architect')    # plan work: new tasks, due dates, who does what
PERSONAL_TASK_ROLES = ('admin', 'manager', 'architect', 'site_engineer', 'accounts')   # a task of one's own, in no project
TASK_UPDATE_ROLES = ('admin', 'manager', 'architect', 'site_engineer')   # progress, status, comments (site engineers propose)
SITE_UPDATE_ROLES = ('admin', 'manager', 'site_engineer')

# Simple intents that need one role list and one message. Money and owner-only intents are checked in authorize_intent.
INTENT_RULES = {
    **{intent: (PROJECT_MANAGE_ROLES, 'Manager access required') for intent in (
        'create_project', 'update_project', 'update_client', 'update_vendor', 'suggest_schema')},
    # A new client or supplier: the Books screen lets Accounts draft these too.
    **{intent: (MONEY_WRITE_ROLES, 'Manager or accounts access required') for intent in ('create_client', 'create_vendor')},
    'create_task': (TASK_CREATE_ROLES, 'Architect or manager access required'),
    'update_task': (TASK_UPDATE_ROLES, 'Task updates need a project role'),
    'task_comment': (TASK_UPDATE_ROLES, 'Task updates need a project role'),
    'site_update': (SITE_UPDATE_ROLES, 'Site access required'),
}

# The buttons on a chat task card use the same lists as the matching proposal above.
CARD_ACTION_ROLES = {
    'complete': TASK_UPDATE_ROLES,
    'comment': TASK_UPDATE_ROLES,
    'due_date': TASK_CREATE_ROLES,
    'reassign': TASK_CREATE_ROLES,
}


def role_lists() -> dict:
    """Every named role list above, for the browser: {'APPROVER_ROLES': ['admin', 'manager'], ...}.

    The page reads these at sign-in instead of retyping role arrays. They only decide which buttons and screens to show;
    the server re-checks every request."""
    known = set(ALL_ROLES)
    return {name: list(value) for name, value in sorted(globals().items())
            if name.isupper() and isinstance(value, tuple) and value and set(value) <= known}
