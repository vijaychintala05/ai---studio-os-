"""Every setting StudioOS has, in one list: what it is called, what it does, where its value comes from, and who
may change it. The Settings > All settings screen, its API (settings_routes.py) and the code that uses each setting
all read this file, so a setting is described once.

Where a value comes from, in order:
  1. saved here: the Admin changed it on the All settings screen (a row in the settings table, with an audit entry);
  2. the server: the server's settings file (an STUDIOOS_* environment variable), as before this screen existed;
  3. the default written below.
A few settings are a ceiling set on the server: the screen can lower them, never raise them (the daily AI spending
limit). Passwords, keys, the paid-AI master switch, two-factor and passkey-only sign-in stay on the server and are only
shown as "set" or "not set" (or their plain value, when it is not a secret). Nothing here is a business record:
changing a setting never changes a project, a task or an entry in the books.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

# How a setting is changed.
PANEL = 'panel'        # the Admin changes it on the All settings screen
SERVER = 'server'      # only in the server's settings file; shown read-only
SCREEN = 'screen'      # changed on its own screen; All settings links there
REQUEST = 'request'    # changed by an approved change request, drafted from All settings

GROUPS = (
    ('ai', 'AI and spending', 'What the AI may do and how much it may spend.'),
    ('chat', 'Chat', 'How the chat answers and drafts changes.'),
    ('money', 'Money and Books', 'Limits, numbering and how money entries are checked.'),
    ('work', 'Projects and tasks', 'Working time, deleted work and views.'),
    ('notices', 'Email and notices', 'Where notices go and when the daily jobs run.'),
    ('connections', 'Outside connections', 'Other AI tools, the website enquiry form and the client portal.'),
    ('backups', 'Backups and safety copies', 'How often copies are made and how many are kept.'),
    ('security', 'Sign-in and security', 'Time limits and wrong-password pauses. Passwords, two-factor and passkey switches stay on the server.'),
    ('server', 'Server setup', 'Addresses, folders and the time zone the server runs in.'),
)
GROUP_IDS = tuple(g[0] for g in GROUPS)
KINDS = ('bool', 'int', 'decimal', 'money', 'choice', 'text', 'url', 'list')

_URL = re.compile(r'https?://[A-Za-z0-9.-]+(?::\d{1,5})?')
_PREFIX = re.compile(r'[A-Z][A-Z0-9-]{0,7}')


@dataclass(frozen=True)
class Setting:
    key: str
    group: str
    label: str
    help: str
    kind: str = 'text'
    edit: str = SERVER
    default: object = None
    env: str | None = None
    config_key: str | None = None      # the settings-table row; defaults to 'panel.<key>'
    low: object = None
    high: object = None
    choices: tuple = ()                # ((value, label), ...)
    pattern: re.Pattern | None = None
    secret: bool = False               # never shown, only "set" or "not set"
    ceiling: bool = False              # the server's value is the highest allowed
    view: str | None = None            # SCREEN: the screen that changes it
    request: dict = field(default_factory=dict)   # REQUEST: {'url', 'kind', 'key'}
    unit: str = ''
    note: str = ''                     # one plain line shown under the value (for example what else must be on)
    words: str = ''                    # other words people type to find it
    pick: str = ''                     # a number that stands for a 'user', an 'admin' or a 'company': chosen by name
    place: tuple = ()                  # SCREEN: (the screen's own tab key, tab) or ('#', element id) to open it at the right spot

    @property
    def store_key(self) -> str:
        return self.config_key or f'panel.{self.key}'


def _s(*args, **kw) -> Setting:
    return Setting(*args, **kw)


CHAT_GUIDANCE = (
    ('chat_guidance_studio', 'Studio guidance'),
    ('chat_guidance_design', 'Design guidance'),
    ('chat_guidance_site', 'Site guidance'),
    ('chat_guidance_accounts', 'Accounts guidance'),
)


SETTINGS: tuple[Setting, ...] = (
    # ---- AI and spending
    _s('ai_provider', 'ai', 'Which AI answers, and its keys', 'Connect an AI, paste its key and test it.', edit=SCREEN, view='settings'),
    _s('ai_daily_cap_usd', 'ai', 'Daily AI spending limit', 'AI calls stop for the day once this much is reserved. '
       'You can lower the server\'s limit here, but not raise it.', kind='decimal', edit=PANEL, env='STUDIOOS_DAILY_USD_CAP',
       low=Decimal('0.10'), high=Decimal('1000'), ceiling=True, unit='US dollars a day'),
    _s('ai_max_prompt_bytes', 'ai', 'Largest question sent to the AI', 'Bigger lets the agent see more at once but costs more '
       'per question. The default, 30,000, leaves the agent chat room for its lookups.', kind='int', edit=PANEL, env='STUDIOOS_MAX_PROMPT_BYTES',
       default=30000, low=5000, high=200000, unit='bytes'),
    _s('ai_max_output_tokens', 'ai', 'Longest AI reply', 'The most the AI may write back in one reply.', kind='int', edit=PANEL,
       env='STUDIOOS_MAX_OUTPUT_TOKENS', default=1800, low=200, high=8000, unit='tokens'),
    _s('ai_prompt_cache', 'ai', 'Reuse Claude\'s prompt cache', 'Repeat questions to Claude are quicker and cost less. Needs cache prices for '
       'the model on the server.', kind='bool', edit=PANEL, env='STUDIOOS_CLAUDE_PROMPT_CACHE', default=False),
    _s('ai_quick_claude', 'ai', 'Quicker Claude answers', 'Claude thinks less before each chat reply. Faster and cheaper, but it may ask '
       'more questions or miss a detail in a long request. For Claude 5 models.', kind='bool', edit=PANEL, env='STUDIOOS_CLAUDE_QUICK', default=False),
    _s('ai_brief', 'ai', 'AI summary on My work', 'Each person\'s My work page gets a short AI-written summary of their day.',
       kind='bool', edit=PANEL, config_key='mywork_ai_brief', default=False),
    _s('ai_brief_calls_per_day', 'ai', 'AI summaries a person can ask for each day', 'Limits how often the My work summary is '
       'written again.', kind='int', edit=PANEL, default=3, low=1, high=20),
    _s('ai_reader', 'ai', 'AI reader (bills and receipts)', 'Which fields the AI reads from photos and how much it may spend.',
       edit=SCREEN, view='aireader'),
    _s('ai_checks', 'ai', 'Automatic checks', 'Checks and helpers that run by themselves.', edit=SCREEN, view='agents'),
    _s('ai_live', 'ai', 'Paid AI master switch', 'The server must allow paid AI before any paid AI call is made. Kept on the '
       'server so a stolen login cannot start spending.', kind='bool', env='STUDIOOS_ALLOW_LIVE_AI', default=False),
    _s('ai_rate_model', 'ai', 'Model the prices are for', 'AI calls are refused unless prices are set for the exact model.',
       env='STUDIOOS_RATE_MODEL', default=''),
    _s('ai_input_price', 'ai', 'Price of what is sent to the AI', 'US dollars for each million tokens sent.',
       env='STUDIOOS_INPUT_USD_PER_1M', default=''),
    _s('ai_output_price', 'ai', 'Price of what the AI writes back', 'US dollars for each million tokens received.',
       env='STUDIOOS_OUTPUT_USD_PER_1M', default=''),

    # ---- Chat
    *(_s(key, 'chat', label,
         'Optional wording and format preferences for Ask Sensy. Do not include private information.',
         kind='guidance', edit=PANEL, default='',
         note='Studio preferences apply first. Your team preferences take priority on wording and format.')
      for key, label in CHAT_GUIDANCE),
    _s('chat_leave_preview_paused', 'chat', 'Warning about deadlines during leave switched off',
       'On hides it. It warns the owner when someone on approved leave has work due. The server must allow it first.',
       kind='bool', edit=PANEL, default=False),
    *(_s('chat_auto_' + key + '_paused', 'chat', label[0].upper() + label[1:] + ' switched off',
         'On means it does not run. When it runs, it shows in StudioOS only, to the person chosen below. The server must allow it too.',
         kind='bool', edit=PANEL, default=True)
      for key, label in (('staff', 'staff briefing'), ('site', 'site briefing'), ('finance', 'Books briefing'),
                         ('leave', 'leave conflict scans'), ('blockers', 'site blocker scans'),
                         ('intake', 'upload recovery scans'))),
    *(_s('chat_auto_' + key + '_recipient', 'chat', 'Who gets the ' + label[0].lower() + label[1:],
         'One person. They see only what they may open.',
         pick='user', kind='int', edit=PANEL, default=0, low=0, high=2147483647)
      for key, label in (('staff', 'Staff briefing'), ('site', 'Site briefing'), ('finance', 'Books briefing'),
                         ('intake', 'Upload recovery'))),
    _s('chat_auto_company_id', 'chat', 'Company in the Books briefing',
       'The briefing is about one company.',
       pick='company', kind='int', edit=PANEL, default=0, low=0, high=2147483647),
    _s('chat_brief_paused', 'chat', 'Daily Ask Sensy briefing switched off',
       'On means no briefing is prepared. The briefing shows in StudioOS only; it sends no messages and uses no paid AI.',
       kind='bool', edit=PANEL, default=True),
    _s('chat_brief_owner_id', 'chat', 'Who gets the daily briefing',
       'An owner account.',
       pick='admin', kind='int', edit=PANEL, default=0, low=0, high=2147483647),
    _s('chat_brief_hour', 'chat', 'Time of the daily briefing',
       'Prepare the in-app briefing each day at this hour in the studio time zone (24-hour clock).',
       kind='int', edit=PANEL, default=9, low=0, high=23),
    _s('chat_site_preview_paused', 'chat', 'List of possible site blockers switched off',
       'On hides it from the owner. The server must allow it first.',
       kind='bool', edit=PANEL, default=False),
    _s('chat_agent', 'chat', 'Agent chat', 'The chat works as an agent: it looks things up and drafts changes for you to '
       'approve.', kind='bool', edit=PANEL, env='STUDIOOS_AGENT_CHAT', default=False,
       note='Needs "Agent drafts" and "Cards in chat" on too.'),
    _s('chat_agent_drafts', 'chat', 'Agent drafts', 'The agent may draft change requests from the chat.', kind='bool',
       edit=PANEL, env='STUDIOOS_AGENT_DRAFTS', default=False),
    _s('chat_cards', 'chat', 'Cards in chat', 'Answers come as cards with buttons instead of plain text.', kind='bool',
       edit=PANEL, env='STUDIOOS_CHAT_CARDS', default=False),
    _s('chat_tools', 'chat', 'Lookups in chat', 'The chat may look up records before it answers (OpenAI models).', kind='bool',
       edit=PANEL, env='STUDIOOS_CHAT_TOOLS', default=True),
    _s('chat_max_tool_rounds', 'chat', 'Lookups per question', 'How many lookups the chat may make for one question.',
       kind='int', edit=PANEL, env='STUDIOOS_MAX_TOOL_ROUNDS', default=4, low=1, high=8),
    _s('chat_conversation', 'chat', 'Talk-it-through replies', 'The chat may answer in a conversation instead of only '
       'drafting.', kind='bool', edit=PANEL, env='STUDIOOS_CHAT_CONVERSATION', default=False),
    _s('chat_bill_photos', 'chat', 'Read bill photos in chat', 'A supplier bill photo sent in the chat is read by the AI '
       'and drafted as a supplier bill for approval. The photo itself goes to the AI provider.', kind='bool', edit=PANEL,
       default=True, note='Needs the paid AI master switch on the server and an AI that '
       'reads photos (Claude, OpenAI or Gemini).'),
    _s('chat_file_photos', 'chat', 'Sensy reads stored photos and scans', 'When someone asks about a stored photo or '
       'scanned page, the picture itself is sent to the AI provider to be read. Names and numbers in a picture cannot be '
       'hidden first.', kind='bool', edit=PANEL, default=False, note='Needs the paid AI master switch on the server and '
       'an AI that reads photos (Claude, OpenAI or Gemini).'),

    # ---- Projects and tasks
    _s('trade_list', 'work', 'Trade list', 'The trades your firm uses, one on each line. Projects, tasks, suppliers and checklists pick their trades '
       'from this list. Leave it empty to type any name.', kind='list', edit=PANEL, default='', words='carpenter electrician contractor work type'),

    # ---- Money and Books
    _s('expense_no_vendor_limit', 'money', 'Largest expense without a supplier', 'An expense above this must name a '
       'registered supplier.', kind='money', edit=PANEL, config_key='expense_no_vendor_limit_paise', default=200_000,
       low=0, high=10 ** 11),
    _s('doc_prefix_quote', 'money', 'Quote number prefix', 'Used for the next quote number StudioOS suggests, for example '
       'QT/26-27/001.', kind='text', edit=PANEL, default='QT', pattern=_PREFIX),
    _s('doc_prefix_invoice', 'money', 'Invoice number prefix', 'Used for the next invoice number StudioOS suggests.',
       kind='text', edit=PANEL, default='INV', pattern=_PREFIX),
    _s('doc_prefix_credit_note', 'money', 'Credit note number prefix', 'Used for the next credit note number StudioOS suggests.',
       kind='text', edit=PANEL, default='CN', pattern=_PREFIX),
    _s('budget_breach_mode', 'money', 'When a budget is passed', 'Warn and ask for a note, or stop the entry.', kind='choice',
       edit=REQUEST, config_key='budget_breach_mode', default='warn', choices=(('warn', 'Warn only'), ('block', 'Stop the entry')),
       request={'url': '/api/budgets/propose', 'kind': 'budget_setting', 'key': 'budget_breach_mode'}),
    _s('approval_limits', 'money', 'Manager approval limits', 'How much a Manager may approve per entry and per month.',
       edit=SCREEN, view='team', place=('#', 'approvalLimitPanel'), words='spending limit manager'),
    _s('approval_rules', 'money', 'Who approves what', 'Approval rules for change requests.', edit=SCREEN, view='approvalrules', words='permission who can approve'),
    _s('tax_settings', 'money', 'GST and TDS settings', 'Registration, rates and thresholds.', edit=SCREEN, view='taxtools', words='gst state company registration gstin tds'),
    _s('tax_rules', 'money', 'Tax rules', 'Rates and sections used to work out tax.', edit=SCREEN, view='taxrules', words='gst rate slab tds section'),
    _s('purchase_path', 'money', 'Purchase path', 'Whether purchases go through orders and goods receipts.', edit=SCREEN,
       view='findetail', place=('fdSection', 'path'), words='purchase order bill typed entries'),
    _s('company', 'money', 'Company and bank accounts', 'The company\'s name, its GST state and its bank accounts.', edit=SCREEN,
       view='ledger', words='company name set up bank account gst state new company'),
    _s('gst_state', 'money', 'Company GST state', 'The state the company is registered in. It decides CGST and SGST, or IGST.', edit=SCREEN,
       view='taxtools', words='gst state code place of supply gstin'),
    _s('rounding', 'money', 'Rounding on invoices', 'Invoices are rounded to the whole rupee, and the difference goes to one account.', edit=SCREEN,
       view='chart', words='rounding round off whole rupee paise default accounts'),
    _s('stock_tracking', 'money', 'Stock tracking', 'Switch on to record goods received, stock held and materials sent to site.', edit=SCREEN,
       view='findetail', place=('fdSection', 'stock'), words='stock inventory goods received grn material warehouse'),
    _s('bank_rules', 'money', 'Bank matching rules', 'How bank lines are matched and sorted.', edit=SCREEN, view='bankfeed'),
    _s('period_close', 'money', 'Locked months', 'Which months are closed for changes.', edit=SCREEN, view='periodclose', place=('pcSection', 'locks'), words='close lock month year'),
    _s('pdf_look', 'money', 'Document look', 'Logo, colour and layouts of invoices, bills and statements.', edit=SCREEN,
       view='pdflook', words='logo letterhead colour address company name template'),

    # ---- Projects and tasks
    _s('project_controls', 'work', 'Project money controls and codes', 'Budget rules, default margin and the project code '
       'prefix.', edit=SCREEN, view='settings'),
    _s('task_controls', 'work', 'Task controls', 'Task code prefix, default view, evidence and checklists.', edit=SCREEN,
       view='settings'),
    _s('work_restore_days', 'work', 'How long deleted work can be restored', 'Deleted tasks and stages can be brought back '
       'for this many days.', kind='int', edit=PANEL, config_key='work_restore_days', default=30, low=1, high=3650, unit='days'),
    _s('working_time', 'work', 'Working days, hours and holidays', 'Week off, daily and weekly limits, holidays.',
       edit=SCREEN, view='worktime'),
    _s('view_auto_approve', 'work', 'Save personal views without approval', 'A view only its maker sees is saved straight '
       'away. Views that show money still need approval.', kind='choice', edit=REQUEST, config_key='view_auto_approve_personal',
       default='on', choices=(('on', 'Yes'), ('off', 'No, ask for approval')),
       request={'url': '/api/viewspecs/propose', 'kind': 'view_setting', 'key': 'view_auto_approve_personal'}),
    _s('record_types', 'work', 'Record types and fields', 'Kinds of record and the fields each one has.', edit=SCREEN,
       view='newtypes'),

    # ---- Email and notices
    _s('app_url', 'notices', 'Address people open', 'Used for the buttons in emails and in calendar entries, for example '
       'https://app.example.com.', kind='url', edit=PANEL, env='STUDIOOS_APP_URL', default=''),
    _s('jobs_hour', 'notices', 'Hour the daily jobs run', 'Morning notices, reminders and daily checks run at this hour '
       '(24-hour clock, studio time).', kind='int', edit=PANEL, env='STUDIOOS_JOBS_HOUR', default=7, low=0, high=23),
    _s('client_email', 'notices', 'Email invoices and quotes to clients', 'When on, Books can email an invoice or quote, '
       'as a PDF, to the address on the client\u2019s record. Needs the mail server.', kind='bool', edit=PANEL, default=False),
    _s('client_reminders', 'notices', 'Remind clients about unpaid invoices', 'When on (with the setting above), clients are '
       'emailed 3 days before an invoice is due, then 1, 7, 15 and 30 days after, until it is paid.', kind='bool', edit=PANEL,
       default=False),
    _s('portal_invoices', 'notices', 'Show invoices in the client portal', 'When on, a signed-in client sees their own project\u2019s '
       'invoices, what is still due and their receipts. They cannot change anything.', kind='bool', edit=PANEL, default=False),
    _s('portal_client_emails', 'notices', 'Email clients about their portal', 'When on, a client who signs in with an email address gets '
       'one short email when a file waits for their answer or you reply to them: at most one an hour, with the project\u2019s name and the '
       'way in, and never what was written. Needs email set up for the client portal.', kind='bool', edit=PANEL, default=True),
    _s('my_notices', 'notices', 'My quiet hours, email and calendar', 'Each person chooses these for themselves.',
       edit=SCREEN, view='mysettings'),
    _s('attendance_office', 'work', 'Office place and check-in times', 'Where the office is, when the day starts and when a check-in is late.',
       edit=SCREEN, view='attendance'),
    _s('announcements', 'notices', 'Message everyone', 'Send one message to the whole studio, a role or a project team.',
       edit=SCREEN, view='announcements'),
    _s('smtp_host', 'notices', 'Mail server', 'The mail server that sends notices.', env='STUDIOOS_SMTP_HOST', default=''),
    _s('smtp_from', 'notices', 'Mail sent from', 'The address notices come from.', env='STUDIOOS_SMTP_FROM', default=''),
    _s('smtp_password', 'notices', 'Mail server password', 'Kept on the server.', env='STUDIOOS_SMTP_PASSWORD', secret=True),
    _s('push_key', 'notices', 'Phone alerts key', 'Needed for phone alerts.', env='STUDIOOS_VAPID_PRIVATE_KEY', secret=True),

    # ---- Outside connections
    _s('mcp_enabled', 'connections', 'Let other AI tools connect', 'Other AI apps can read StudioOS with a personal key.',
       kind='bool', env='STUDIOOS_MCP_ENABLED', default=False),
    _s('mcp_keep_days', 'connections', 'Keep the outside-AI log for', 'Days to keep the record of what other AI tools read.',
       kind='int', edit=PANEL, env='STUDIOOS_MCP_KEEP_DAYS', default=90, low=7, high=3650, unit='days'),
    _s('mcp_max_per_minute', 'connections', 'Outside-AI requests a minute', 'Most requests one key may make in a minute.',
       kind='int', edit=PANEL, env='STUDIOOS_MCP_MAX_PER_MINUTE', default=60, low=1, high=600),
    _s('enquiry_enabled', 'connections', 'Website enquiry form', 'Enquiries from your website arrive in the Inbox.',
       kind='bool', env='STUDIOOS_ENQUIRY_ENABLED', default=False),
    _s('enquiry_per_day', 'connections', 'Website enquiries a day', 'Most enquiries accepted in a day, to stop floods.',
       kind='int', edit=PANEL, env='STUDIOOS_ENQUIRY_PER_DAY', default=200, low=1, high=5000),
    _s('enquiry_per_ip_hour', 'connections', 'Website enquiries from one address an hour', 'Stops one sender filling the Inbox.',
       kind='int', edit=PANEL, env='STUDIOOS_ENQUIRY_PER_IP_HOUR', default=5, low=1, high=100),
    _s('intake_senders', 'connections', 'Known senders for the Inbox', 'Whose files and mails are sorted automatically.',
       edit=SCREEN, view='admintools'),
    _s('portal_sender', 'connections', 'Client portal messages', 'How the client portal sends sign-in codes.',
       env='STUDIOOS_PORTAL_SENDER', default='off'),
    _s('whatsapp_secret', 'connections', 'WhatsApp key', 'Kept on the server.', env='STUDIOOS_WHATSAPP_APP_SECRET', secret=True),

    # ---- Backups and safety copies
    _s('snapshots_keep', 'backups', 'Copies kept before an upgrade', 'A safety copy is made before every database upgrade; '
       'older ones are removed.', kind='int', edit=PANEL, env='STUDIOOS_SNAPSHOTS_KEEP', default=20, low=3, high=200),
    _s('backup_every_hours', 'backups', 'Backup every', 'Hours between backups (the backup service reads the server file).',
       kind='int', env='STUDIOOS_BACKUP_EVERY_HOURS', default=6, unit='hours'),
    _s('backup_keep_daily', 'backups', 'Daily backups kept', 'The backup service reads the server file.', kind='int',
       env='STUDIOOS_KEEP_DAILY', default=14),
    _s('data_safety', 'backups', 'Backups and restore', 'Backup health, restore drills and recovery.', edit=SCREEN, view='safety'),

    # ---- Sign-in and security. Time limits and wrong-password pauses can be changed here, inside safe bounds.
    # Two-factor, passkey-only sign-in and every secret stay on the server: a mistake there could lock everyone out,
    # and the production start-up check already insists on two-factor for the Admin.
    _s('idle_minutes', 'security', 'Sign out after no activity', 'Minutes of no activity before a person is signed out.',
       kind='int', edit=PANEL, env='STUDIOOS_IDLE_MINUTES', default=30, low=5, high=720, unit='minutes'),
    _s('login_max_per_user', 'security', 'Wrong passwords before a pause', 'Wrong passwords or codes one person may '
       'enter before sign-in pauses for them.', kind='int', edit=PANEL, env='STUDIOOS_LOGIN_MAX_PER_USER', default=6,
       low=3, high=20),
    _s('login_max_per_ip', 'security', 'Wrong passwords from one address', 'Wrong passwords or codes from one network '
       'address before sign-in pauses there. Everyone in one office often shares an address, so keep this well above '
       'the per-person limit.', kind='int', edit=PANEL, env='STUDIOOS_LOGIN_MAX_PER_IP', default=30, low=10, high=200),
    _s('require_admin_2fa', 'security', 'Admin must use two-factor sign-in', 'The Admin needs a code from an authenticator app as well as the password.', kind='bool',
       env='STUDIOOS_REQUIRE_ADMIN_2FA', default=False,
       note='Kept on the server: StudioOS will not start with real data unless it is on, so this screen could only weaken it.'),
    _s('passwordless', 'security', 'Passkey sign-in', 'Staff may sign in with a passkey.', env='STUDIOOS_PASSWORDLESS', default='',
       note='Kept on the server: switching to passkey-only before everyone has a passkey would lock people out, so start-up checks it first.'),
    _s('portal_session_hours', 'security', 'Client portal sign-in lasts', 'How long a client stays signed in to their project portal. '
       'Applies to the next sign-in.', kind='int', edit=PANEL, env='STUDIOOS_PORTAL_SESSION_HOURS',
       default=8, low=1, high=72, unit='hours'),
    _s('portal_idle_minutes', 'security', 'Client portal signs out after', 'A client who does nothing for this long is signed out.', kind='int', edit=PANEL, env='STUDIOOS_PORTAL_IDLE_MINUTES',
       default=120, low=10, high=720, unit='minutes'),
    _s('team', 'security', 'People and roles', 'Who can use StudioOS and what each role may do.', edit=SCREEN, view='team'),
    _s('admin_password', 'security', 'First Admin password', 'Kept on the server.', env='STUDIOOS_ADMIN_PASSWORD', secret=True),
    _s('two_factor_key', 'security', 'Two-factor key file', 'Kept on the server.', env='STUDIOOS_2FA_KEY_FILE', secret=True),

    # ---- Server setup
    _s('timezone', 'server', 'Studio time zone', 'Dates in the books and on screens follow this.', env='STUDIOOS_TIMEZONE',
       default='Asia/Kolkata'),
    _s('public_host', 'server', 'Public web address', 'The address outside connectors use to reach StudioOS.', env='STUDIOOS_PUBLIC_HOST', default=''),
    _s('portal_domain', 'server', 'Client portal address', 'Each project portal opens at its own name under this address.', env='STUDIOOS_PORTAL_DOMAIN', default=''),
    _s('nas_root', 'server', 'NAS project folder', 'Where project documents are read from.', env='STUDIOOS_NAS_ROOT', default=''),
    _s('environment', 'server', 'Server type', 'production, test or development.', env='STUDIOOS_ENV', default='development'),
    _s('scheduler', 'server', 'Daily jobs runner', 'on or off.', env='STUDIOOS_SCHEDULER', default='on'),
    _s('system_check', 'server', 'System check', 'Health and diagnostics.', edit=SCREEN, view='selfcheck'),
)

BY_KEY = {s.key: s for s in SETTINGS}


# ---------------------------------------------------------------- reading values

def parse(spec: Setting, raw) -> object:
    """A typed value from text (the server file or the settings table), or raise ValueError with plain words."""
    if spec.kind == 'guidance':
        if not isinstance(raw, str):
            raise ValueError(f'{spec.label} must be text.')
        if any(ord(char) < 32 and char not in '\n\t\r' for char in raw):
            raise ValueError(f'{spec.label} contains an unsupported control character.')
    text = str(raw).strip()
    if spec.kind == 'list':
        names = {}
        for line in text.splitlines():
            name = ' '.join(line.split())
            if not name:
                continue
            if len(name) > 80:
                raise ValueError(f'{spec.label}: use up to 80 characters on each line.')
            names.setdefault(name.casefold(), name)          # the same name twice is one entry
        if len(names) > 60:
            raise ValueError(f'{spec.label}: use up to 60 lines.')
        return '\n'.join(names.values())
    if spec.kind == 'bool':
        low = text.casefold()
        if low in ('true', '1', 'yes', 'on'):
            return True
        if low in ('false', '0', 'no', 'off', ''):
            return False
        raise ValueError(f'{spec.label} must be on or off.')
    if spec.kind in ('int', 'money'):
        if not re.fullmatch(r'-?\d{1,13}', text):
            raise ValueError(f'{spec.label} must be a whole number.')
        value = int(text)
    elif spec.kind == 'decimal':
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise ValueError(f'{spec.label} must be a number.') from None
        if not value.is_finite():
            raise ValueError(f'{spec.label} must be a number.')
    elif spec.kind == 'choice':
        if text not in {c[0] for c in spec.choices}:
            raise ValueError(f'{spec.label} must be one of: ' + ', '.join(c[1] for c in spec.choices) + '.')
        return text
    elif spec.kind == 'url':
        text = text.rstrip('/')
        if text and not _URL.fullmatch(text):
            raise ValueError(f'{spec.label} must be a web address like https://app.example.com (no path).')
        return text
    else:
        if spec.pattern is not None and not spec.pattern.fullmatch(text):
            raise ValueError(f'{spec.label} must be 1 to 8 capital letters, digits or dashes, starting with a letter.')
        if len(text) > 200:
            raise ValueError(f'{spec.label} is too long.')
        return text
    if (spec.low is not None and value < spec.low) or (spec.high is not None and value > spec.high):
        raise ValueError(f'{spec.label} must be from {_show(spec, spec.low)} to {_show(spec, spec.high)}.')
    return value


def _show(spec: Setting, value) -> str:
    if spec.kind == 'money' and isinstance(value, int):
        from .money_format import inr
        return inr(value, always_decimals=True)
    return str(value)


def _server(spec: Setting):
    """The server's value, or None when it is not set or cannot be read."""
    if not spec.env:
        return None
    raw = os.getenv(spec.env)
    if raw is None or raw.strip() == '':
        return None
    try:
        return parse(spec, raw)
    except ValueError:
        return None


def _saved(spec: Setting, db=None):
    """The value saved on the All settings screen, or None. Never raises: a missing table falls back to the server."""
    if spec.edit not in (PANEL, REQUEST):
        return None
    from .db import Config
    try:
        if db is not None:
            row = db.get(Config, spec.store_key)
            raw = row.value if row else None
        else:
            from .db import SessionLocal
            with SessionLocal() as own:
                row = own.get(Config, spec.store_key)
                raw = row.value if row else None
    except Exception:
        return None
    if raw is None:
        return None
    try:
        return parse(spec, raw)
    except ValueError:
        return None


def saved_value(key: str, db=None):
    """The value saved on the All settings screen, or None when the Admin has not set one there.

    Code that already reads the server file keeps doing so (and keeps its own checks); it asks this first."""
    return _saved(BY_KEY[key], db)


_BY_ENV = None


def saved_for_env(env_name: str, db):
    """The value saved on the All settings screen for the setting read from this server-file name, or None.

    For code that reads a limit by its STUDIOOS_* name. Needs the caller's own database session, so a request never
    opens a second connection just to read a setting."""
    global _BY_ENV
    if _BY_ENV is None:
        _BY_ENV = {spec.env: spec for spec in SETTINGS if spec.env}
    spec = _BY_ENV.get(env_name)
    if spec is None or db is None:
        return None
    return _saved(spec, db)


def source_and_value(key: str, db=None) -> tuple[str, object]:
    """('saved' | 'server' | 'default', value). A ceiling setting never goes above the server's value."""
    spec = BY_KEY[key]
    server = _server(spec)
    saved = _saved(spec, db)
    if saved is not None:
        if spec.ceiling:
            if server is None:
                return 'default', spec.default        # no server limit: the screen cannot create one
            if server < saved:
                return 'server', server
        return 'saved', saved
    if server is not None:
        return 'server', server
    return 'default', spec.default


def value(key: str, db=None):
    """The value the app uses now."""
    return source_and_value(key, db)[1]



# ---------------------------------------------------------------- changing values (Admin, All settings screen)

def to_text(spec: Setting, v) -> str:
    if spec.kind == 'bool':
        return 'true' if v else 'false'
    return str(v)


def save(db, key: str, raw) -> tuple[object, object]:
    """Check and save a value typed on the screen. Returns (old value, new value). Raises ValueError or KeyError."""
    spec = BY_KEY[key]
    if spec.edit != PANEL:
        raise PermissionError(_why_not(spec))
    new = parse(spec, raw if not isinstance(raw, bool) else ('true' if raw else 'false'))
    if spec.ceiling:
        server = _server(spec)
        if server is None:
            raise ValueError(f'{spec.label} must first be set on the server; this screen can only lower it.')
        if new > server:
            raise ValueError(f'{spec.label} cannot be higher than the server\'s limit ({server}).')
    from .db import Config
    old = value(key, db)
    row = db.get(Config, spec.store_key)
    text = to_text(spec, new)
    if row:
        row.value = text
    else:
        db.add(Config(key=spec.store_key, value=text))
    db.flush()
    return old, new


def reset(db, key: str) -> object:
    """Remove the value saved on the screen, so the server's value or the default applies again. Returns the old value."""
    spec = BY_KEY[key]
    if spec.edit != PANEL:
        raise PermissionError(_why_not(spec))
    from .db import Config
    old = value(key, db)
    row = db.get(Config, spec.store_key)
    if row:
        db.delete(row)
        db.flush()
    return old


def _why_not(spec: Setting) -> str:
    if spec.edit == SCREEN:
        return f'{spec.label} is changed on its own screen.'
    if spec.edit == REQUEST:
        return f'{spec.label} is changed by an approved change request.'
    return f'{spec.label} is set in the server\'s settings file.'


def display(spec: Setting, v) -> str:
    """Plain words for a value."""
    if v is None or v == '':
        return 'Not set'
    if spec.kind == 'bool':
        return 'On' if v else 'Off'
    if spec.kind == 'money':
        return _show(spec, v)
    if spec.kind == 'choice':
        return dict(spec.choices).get(v, str(v))
    if spec.kind == 'int' and isinstance(v, int):
        return f'{v:,}' + (f' {spec.unit}' if spec.unit else '')
    if spec.unit:
        return f'{v} {spec.unit}'
    return str(v)


def _pick_choices(db, pick: str) -> list[dict]:
    from sqlalchemy import select
    from .db import AccountingEntity, User
    if pick == 'company':
        rows = [(c.id, c.name) for c in db.scalars(select(AccountingEntity).order_by(AccountingEntity.name))]
    else:
        q = select(User).where(User.active.is_(True)).order_by(User.display_name, User.username)
        rows = [(u.id, u.display_name or u.username) for u in db.scalars(q.where(User.role == 'admin') if pick == 'admin' else q)]
    return [{'value': '0', 'label': 'Nobody' if pick != 'company' else 'None'}, *({'value': str(i), 'label': n} for i, n in rows)]


def describe(spec: Setting, db=None) -> dict:
    """One setting as the All settings screen shows it. Secrets show only whether they are set."""
    out = {'key': spec.key, 'group': spec.group, 'label': spec.label, 'help': spec.help, 'kind': spec.kind,
           'edit': spec.edit, 'note': spec.note, 'words': spec.words, 'unit': spec.unit, 'env': spec.env or None}   # the name, never its value
    if spec.edit == SCREEN:
        return {**out, 'view': spec.view, 'place': list(spec.place)}
    if spec.secret:
        is_set = bool((os.getenv(spec.env) or '').strip()) if spec.env else False
        return {**out, 'secret': True, 'source': 'server' if is_set else 'default',
                'shown': 'Set on the server' if is_set else 'Not set'}
    source, v = source_and_value(spec.key, db)
    if spec.edit == SERVER and source == 'default' and spec.env and (os.getenv(spec.env) or '').strip():
        source, v = 'server', os.getenv(spec.env).strip()          # a value this list cannot read is still shown as typed
    out.update({'source': source, 'value': _json(v), 'shown': display(spec, v), 'default': _json(spec.default),
                'default_shown': display(spec, spec.default), 'ceiling': spec.ceiling})
    if spec.edit == PANEL:
        server = _server(spec)
        out['server_shown'] = display(spec, server) if server is not None else None
        out.update({'low': _json(spec.low), 'high': _json(spec.high)})
    if spec.choices:
        out['choices'] = [{'value': c[0], 'label': c[1]} for c in spec.choices]
    if spec.pick and db is not None:
        out['choices'] = _pick_choices(db, spec.pick)
        out['shown'] = next((c['label'] for c in out['choices'] if str(c['value']) == str(out['value'])), out['shown'])
    if spec.edit == REQUEST:
        out['request'] = dict(spec.request)
    return out


def _json(v):
    if isinstance(v, Decimal):
        return str(v)
    return v


def catalog(db=None) -> dict:
    """Every setting, in its group, for the All settings screen (Admin only)."""
    groups = []
    for gid, title, about in GROUPS:
        items = [describe(s, db) for s in SETTINGS if s.group == gid]
        groups.append({'id': gid, 'title': title, 'about': about, 'settings': items})
    counts = {k: sum(1 for s in SETTINGS if s.edit == k) for k in (PANEL, SERVER, SCREEN, REQUEST)}
    return {'groups': groups, 'counts': counts}
