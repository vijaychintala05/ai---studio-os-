"""Sensy reads what a screen shows, and searches the words in the person's own data copy.

``read_screen`` runs one of a fixed list of the app's own GET screens for the person who is chatting. The screen's own
role checks (``permit``) run exactly as they do in the browser, and so does every check inside the screen, so Sensy is
never shown more than that person can open. Nothing is added to the list by the model, nothing is written (the session
cannot commit and is rolled back), and pay, passwords, keys and account numbers are removed from every answer.

``find_words`` searches the private read-only copy (``data_workspace``), so it inherits that copy's access rules.
"""
from __future__ import annotations

import inspect
import json
import re

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.params import Depends as DependsParam, Param
from sqlalchemy import select

from . import chat_sources
from .roles import MONEY_READ_ROLES
from .security import current_user

READ = 'read_screen'
FIND = 'find_words'
ROWS_PER_PAGE = 20
MAX_CHARS = 9_000

# name: (path, what it shows, which id it takes, how its reply is re-checked later, words that make it worth offering)
# id: '' none, 'project' or 'bank' (given by the model), 'entity' (the company; filled in when there is only one).
SCREENS: dict[str, tuple[str, str, str, str, str]] = {
    'people': ('/api/people', 'staff list: job title, department, team, manager, work location, joining date, status', '',
               'all', r'\bteams?\b|job title|designation|department|reports? to|employee code|joining date|staff list|work location' + r'|టీమ్|బృందం|హోదా|విభాగం|team lo'),
    'leave_inbox': ('/api/people/requests', 'leave waiting for a decision, and my own leave and claim requests', '', 'all',
                    r'leave request|pending leave|approve.{0,20}leave|leave.{0,20}approv|my requests' + r'|సెలవు.{0,40}(అభ్యర్థన|ఆమోద)|(అభ్యర్థన|ఆమోద).{0,40}సెలవు'),
    'team_leave': ('/api/people/leave', 'who is on leave this month', '', 'all', r'team leave|who.{0,20}on leave|leave calendar' + r'|సెలవు|selavu'),
    'work_calendar': ('/api/people/calendar', 'weekly offs, holidays and working days', '', '',
                      r'holiday|weekly off|working days?|work calendar' + r'|పండుగ|హాలిడే|panduga'),
    'announcements': ('/api/announcements/mine', 'announcements on my Home', '', '', r'announcement|notice|broadcast' + r'|ప్రకటన|నోటీస్|అనౌన్స్'),
    'approvals': ('/api/tickets', 'approval tickets: drafts and changes waiting for or already decided', '', 'all',
                  r'approv|waiting for me|pending|ticket|मंज़ूरी|ఆమోద' + r'|అప్రూవల్|పెండింగ్'),
    'notifications': ('/api/notifications/mine', 'my notifications and reminders', '', '', r'notification|remind|alert' + r'|నోటిఫికేషన్|రిమైండర్|గుర్తుచేయ'),
    'project_updates': ('/api/projects/{project_id}/updates', 'the written updates on one project', 'project', 'project',
                        r'\bupdates?\b' + r'|అప్‌?‌?డేట్'),
    'waiting_on_client': ('/api/projects/{project_id}/waiting', 'what one project is waiting on the client for', 'project',
                          'project', r'waiting on|waiting for.{0,20}client|client.{0,20}(pending|approval)' + r'|క్లయింట్.{0,40}(ఎదురు|పెండింగ్|ఆగ)'),
    'site': ('/api/site/home', 'site work for one project: site check answers, snags, site reports with workers and materials, photos',
             'project', 'project', r'site (check|report|work|visit)|check ?list|inspection|snags?|workers?|labou?r|material|photos?|साइट|సైట్' + r'|తనిఖీ|కూలీ|కార్మిక|మెటీరియల్|ఫోటో'),
    'stages': ('/api/work/projects/{project_id}/structure', 'stages and task structure of one project', 'project', 'project',
               r'\bstages?\b|\bphases?\b' + r'|దశ|స్టేజ్'),
    'project_team': ('/api/projects/{project_id}/members', 'who is on one project', 'project', 'project',
                     r'who.{0,20}(is|are) on|project team|members?\b' + r'|ఎవరు.{0,30}(టీమ్|ప్రాజెక్ట్)|ఎవరెవరు'),
    'documents': ('/api/documents', 'files in the document library (names and categories)', '', 'all',
                  r'documents?|\bfiles?\b' + r'|ఫైల్|డాక్యుమెంట్|పత్ర'),
    'schedule': ('/api/work/projects/{project_id}/schedule', 'schedule of one project', 'project', 'project',
                 r'schedule|timeline|critical path|milestone' + r'|షెడ్యూల్'),
    'workload': ('/api/work/workload', 'planned hours per person for the coming weeks', '', 'all',
                 r'workload|over ?loaded|who is (free|busy)|bandwidth' + r'|పనిభారం|ఎవరు.{0,20}(ఖాళీ|బిజీ)'),
    'petty_cash': ('/api/petty-cash/mine', 'my petty cash', '', 'money', r'petty ?cash|imprest' + r'|చిల్లర|పెట్టీ క్యాష్'),
    'my_claims': ('/api/reimbursements/mine', 'my expense claims', '', 'money', r'reimburs|\bclaims?\b|my expense' + r'|రీయింబర్స్|క్లెయిమ్'),
    'items': ('/api/books/items', 'items and their rates', '', 'money', r'\bitems?\b|price list|item rate|\brates? of\b' + r'|ఐటమ్|ఐటెమ్|ధరల'),
    'purchase_orders': ('/api/books/orders-list', 'purchase orders', '', 'money', r'purchase order|\bpos?\b' + r'|పర్చేజ్|కొనుగోలు ఆర్డర్'),
    'bills': ('/api/books/bills-list', 'supplier bills', '', 'money', r'\bbills?\b' + r'|బిల్లు|బిల్'),
    'payments_made': ('/api/books/payments-made', 'payments made to suppliers and staff', '', 'money', r'payments? made|\bpaid\b' + r'|చెల్లించ|చెల్లింపు'),
    'journals_and_transfers': ('/api/books/journals-and-transfers', 'journals and bank transfers', '', 'money',
                               r'journal|transfer'),
    'fixed_assets': ('/api/books/fixed-assets', 'fixed assets', 'entity', 'money', r'fixed asset|depreciat|\bassets?\b'),
    'stock': ('/api/finance-ledger/inventory/{entity_id}', 'stock in hand and orders whose goods can come in', 'entity', 'money',
              r'\bstock\b|inventory|goods received|स्टॉक|స్టాక్' + r'|సరుకు'),
    'banks': ('/api/finance-ledger/banks/{entity_id}', 'bank and cash accounts (gives bank ids)', 'entity', 'money',
              r'\bbanks?\b|cash account' + r'|బ్యాంక్'),
    'bank_lines': ('/api/finance-ledger/bank-statement-lines/{bank_id}', 'bank statement lines of one bank', 'bank', 'money',
                   r'statement|bank (line|entr|transaction)|reconcil' + r'|బ్యాంక్.{0,30}(స్టేట్‌?మెంట్|లావాదేవీ)'),
    'ledger_journals': ('/api/finance-ledger/journals/{entity_id}', 'the journal register', 'entity', 'money', r'journal|posting'),
    'staff_claims': ('/api/finance-ledger/staff-claims/{entity_id}', 'staff claims still to be paid', 'entity', 'money',
                     r'staff claim|reimburs'),
    'supplier_advances': ('/api/finance-ledger/advances/{entity_id}', 'advances paid to suppliers', 'entity', 'money',
                          r'advance' + r'|అడ్వాన్స్'),
    'trial_balance': ('/api/books/reports/trial-balance', 'trial balance', 'entity', 'money', r'trial balance'),
    'balance_sheet': ('/api/books/reports/balance-sheet', 'balance sheet', 'entity', 'money', r'balance ?sheet' + r'|బ్యాలెన్స్ షీట్'),
    'gst_summary': ('/api/books/reports/gstr3b', 'GST summary (GSTR-3B figures)', 'entity', 'money', r'\bgst' + r'|జీఎస్టీ'),
    'tds': ('/api/books/reports/tds-register', 'TDS register', 'entity', 'money', r'\btds\b' + r'|టీడీఎస్'),
    'waiting': ('/api/waiting', 'everything waiting for this person to act on', '', 'all',
        r"waiting (for|on) me|needs? my|my inbox|to decide|నా కోసం|నేను.{0,30}(చూడాలి|ఆమోదించాలి)"),
    'activity': ('/api/activity', 'who did what and when in the app', '', 'all',
        r"who (changed|did|added|deleted|approved)|activity|history|ఎవరు.{0,30}(మార్చ|చేశ|తీసేశ)"),
    'attendance_today': ('/api/attendance/board', "today's check-ins of the team", '', 'all',
        r"checked in|attendance today|who is in|హాజరు|వచ్చారు"),
    'inbox_uploads': ('/api/intake/items', 'files and messages waiting to be filed', '', 'all',
        r"uploaded|unfiled|upload inbox|అప్‌?లోడ్"),
    'project_budget': ('/api/budgets/project/{project_id}/money', 'budget and money position of one project', 'project', 'money',
        r"budget|బడ్జెట్"),
    'project_costs': ('/api/finance-ledger/project-costs/{project_id}', 'costs posted to one project', 'project', 'money',
        r"project costs?|cost(s|ed)? so far|spent on|ఖర్చు"),
    'unbilled_time': ('/api/sales/unbilled-time', 'time on one project not yet billed', 'project', 'money',
        r"unbilled|not (yet )?billed"),
    'quotations_list': ('/api/sales/quotes', 'quotations', '', 'money',
        r"quotes?\b|quotations?|కొటేషన్"),
    'invoices_list': ('/api/sales/invoices', 'client invoices and what is due on them', '', 'money',
        r"invoices?|ఇన్‌?వాయిస్"),
    'payables': ('/api/finance-ledger/payables/{entity_id}', 'what is owed to suppliers', 'entity', 'money',
        r"payables?|we owe|to be paid|బాకీ"),
    'supplier_payments': ('/api/finance-ledger/supplier-payments/{entity_id}', 'register of payments to suppliers', 'entity', 'money',
        r"supplier payments?|vendor payments?"),
    'staff_payments': ('/api/finance-ledger/staff-payments/{entity_id}', 'register of claim payments to staff', 'entity', 'money',
        r"staff payments?|paid to staff"),
    'reversals': ('/api/finance-ledger/reversals/{entity_id}', 'reversed entries', 'entity', 'money',
        r"revers(ed|al)"),
    'closed_periods': ('/api/finance-ledger/closed-periods/{entity_id}', 'accounting periods that are closed', 'entity', 'money',
        r"closed (period|month|year)|period (is )?(closed|locked)"),
    'chart_of_accounts': ('/api/finance-ledger/chart/{entity_id}', 'chart of accounts', 'entity', 'money',
        r"chart of accounts|account codes?|ledger accounts?"),
    'recurring': ('/api/books/recurring', 'recurring entries', '', 'money',
        r"recurring|every month"),
    'profit_loss': ('/api/books/reports/pnl', 'profit and loss', 'entity', 'money',
        r"profit|p ?& ?l|\bpnl\b|లాభం|నష్టం"),
    'cash_flow': ('/api/books/reports/cash-flow', 'cash flow', 'entity', 'money',
        r"cash ?flow"),
    'report_tags': ('/api/books/tags', 'reporting tags and their options', 'entity', 'money', r'reporting tags?'),
    'journal_templates': ('/api/books/journal-templates', 'saved journal templates', 'entity', 'money', r'journal templates?'),
    'saved_reports': ('/api/books/reports/saved', 'saved Books reports', '', 'money', r'saved reports?'),
    'account_watchlist': ('/api/finance-ledger/watchlist', 'accounts on the watchlist', '', 'money', r'watch ?list'),
    'period_locks': ('/api/period/locks', 'locked months by area', 'entity', 'money', r'(month|period).{0,10}lock|lock.{0,20}(month|period)'),
    'legal_holds': ('/api/period/holds', 'legal holds on projects', '', 'money', r'legal holds?'),
    'tax_profile': ('/api/period/tax-profiles', 'GST registration history of one supplier or client', 'party', 'money',
                    r'registration type|tax profile'),
    'undeposited': ('/api/books/deposits/pending', 'receipts not yet taken to the bank', 'bank', 'money', r'undeposited|not (yet )?deposited'),
    'bank_summary': ('/api/books/bank-dashboard/{bank_id}', 'one bank: balances, lines set aside, last reconciled period', 'bank',
                     'money', r'reconciled|bank balance|set aside'),
    'bank_rules': ('/api/books/bank-feed/{bank_id}', 'one bank: unsorted statement lines and matching rules', 'bank', 'money',
                   r'bank (rules?|feed)|uncategori[sz]ed'),
    'bank_matches': ('/api/finance-ledger/bank-reconciliations/{bank_id}', 'one bank: statement lines matched to entries', 'bank',
                     'money', r'\bmatched\b|reconciliations?'),
    'expenses': ('/api/books/expenses', 'recorded expenses, newest first, with ids', '', 'money', r'\bexpenses?\b'),
    'expense': ('/api/books/expenses/{expense_id}/details', 'one expense: lines, journal, receipts and history', 'expense', 'money',
                r'expense.{0,30}(detail|line|receipt|histor|who)'),
    'contact': ('/api/books/parties/{party_id}', 'one supplier or client: bills, advances, credits, refunds, orders', 'party', 'party',
                r'(supplier|vendor|contractor|client).{0,30}(owe|advance|credit|refund|balance|account|detail)'),
    'client_statement': ('/api/sales/clients/{client_id}/statement', 'statement of account for one client', 'client', 'money',
                         r'statement of account|client statement|refund'),
    'invoice_payments': ('/api/sales/invoices/{invoice_id}/payment-history', 'what has been applied to one client invoice', 'invoice',
                         'money', r'invoice.{0,30}(paid|payment|credit|histor)'),
    'project_budgets': ('/api/budgets/project/{project_id}', 'budgets of one project and any overruns', 'project', 'money',
                        r'budgets?|over ?spen[dt]'),
    'person_leave': ('/api/people/{person_id}/leave', "one person's leave balance and attendance for a month", 'person', 'all',
                     r'leave balance|attendance.{0,30}(correct|month|history)|how many leaves?'),
    'deleted_tasks': ('/api/work/recycle', 'deleted tasks that can still be restored', '', 'all', r'deleted tasks?|recycle'),
    'snag': ('/api/site/snags/{record_id}', 'one snag with its steps and photos', 'snag', 'all', r'snag.{0,30}(histor|step|photo|who|detail)'),
    'running_timer': ('/api/time/timer', 'my running timer', '', '', r'\btimer\b'),
    'quiet_hours': ('/api/notifications/quiet-hours', 'my notification quiet hours', '', '', r'quiet hours'),
    'email_notices': ('/api/notifications/email', 'my email notification choice', '', '', r'email (notification|alert)'),
    'my_summaries': ('/api/improve/summaries/mine', 'summaries sent to me', '', '', r'summar(y|ies) (sent|you sent)|my summar'),
    'improvement_ideas': ('/api/improve/suggestions', 'suggested improvements to the app', '', 'all', r'improvement|suggestion'),
    'saved_dashboards': ('/api/viewspecs', 'saved dashboards and views', '', 'all', r'dashboards?|saved views?'),
    'documents_due': ('/api/universal/documents/due', 'generated documents due for one project', 'project', 'project',
                      r'documents? (is |are )?due'),
    'issued_documents': ('/api/universal/documents/issued-history', 'generated documents issued for one project', 'project',
                         'project', r'issued (documents?|report)|documents? issued'),
    'workflow_notices': ('/api/universal/workflow-notices', 'notices raised by workflows', '', 'all', r'workflow notices?'),
}

# the screen's own parameter, where it is not "<id kind>_id"
_ID_PARAMS = {'snag': 'record_id'}


def id_param(takes: str) -> str:
    return _ID_PARAMS.get(takes, f'{takes}_id')


_HIDDEN_WORDS = {'password', 'passwd', 'secret', 'token', 'otp', 'totp', 'salary', 'salaries', 'ctc', 'aadhaar', 'aadhar',
                 'pan', 'ifsc', 'credential', 'credentials', 'apikey'}
_HIDDEN_PARTS = ('pay_history', 'account_number', 'account_no', 'masked_number', 'masked_identifier', 'api_key', 'feed_url', 'push_endpoint')
_FIND_ASKS = re.compile(r'\b(search|find|mention(s|ed)?|anywhere|everywhere|look (it )?up|which .{0,20}(says?|has)|did (anyone|we|i) '
                        r'(say|write|note))\b|\b(vetuku|vethuku|vetakandi)\b|खोज|ढूंढ|వెతుకు|వెతక|వెదక', re.IGNORECASE)


# Screens are offered only to a message that asks something. "Add an expense for cement" is a change, not a question,
# and must not pay for the extra tool.
_ASKING = re.compile(r'\?\s*$|^\s*(what|which|who|whose|when|where|why|how|show|list|any|is|are|do|does|did|has|have|can|'
                     r'tell|give|open|read|check|see|summar)\b|\b(kya|kaun|kitna|kitne|kab|kahan|dikhao|batao)\b|'
                     # Telugu, in its own script and as typed in English letters.
                     r'\b(evaru|entha|enta|enni|eppudu|ekkada|emiti|enti|ela|cheppu|chupinchu|choopinchu|unda|undha|unnaya|unnara)\b|'
                     r'ఏమి|ఏంటి|ఏది|ఏవి|ఎవర|ఎంత|ఎన్ని|ఎప్పుడు|ఎక్కడ|ఎలా|చూపి|చెప్ప|ఉందా|ఉన్నాయా|ఉన్నారా', re.IGNORECASE)


def is_asking(message: str) -> bool:
    return bool(_ASKING.search((message or '').strip()))


def screen_names(message: str) -> list[str]:
    """The screens this message could be about. A screen's words only decide whether it is offered, never who may open it."""
    if not is_asking(message):
        return []
    return [name for name, spec in SCREENS.items() if re.search(spec[4], message, re.IGNORECASE)]


def asks_to_find(message: str) -> bool:
    return bool(_FIND_ASKS.search(message or ''))


def tool_for(names: list[str]) -> dict:
    lines = '; '.join(f'{n}: {SCREENS[n][1]}' + (f' (id = {SCREENS[n][2]} id)' if SCREENS[n][2] not in ('', 'entity') else '')
                      for n in names)
    return {'name': READ, 'description': 'Read what one of the app screens shows this person. ' + lines + '.',
            'parameters': {'type': 'object', 'required': ['screen'], 'properties': {
                'screen': {'type': 'string', 'enum': names},
                'id': {'type': 'integer'},
                'match': {'type': 'string', 'description': 'Keep only rows containing these words'},
                'page': {'type': 'integer', 'minimum': 1}}}}


FIND_SPEC = {'name': FIND, 'description': 'Search the words in every table you can query (titles, notes, comments, chat, names). '
             'Returns where they appear.',
             'parameters': {'type': 'object', 'required': ['words'], 'properties': {'words': {'type': 'string', 'maxLength': 100}}}}


# ---- running a screen -------------------------------------------------------------------------------------------------

def _routes(routes, prefix='', inherited=()):
    """(full path, route, dependencies added by include_router) for every route. Handles nested and copied routers."""
    from fastapi.routing import APIRoute
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route, inherited
            continue
        inner, context = getattr(route, 'original_router', None), getattr(route, 'include_context', None)
        if inner is not None and context is not None:
            yield from _routes(inner.routes, prefix + (getattr(context, 'prefix', '') or ''),
                               inherited + tuple(getattr(context, 'dependencies', None) or ()))


def _route(path: str):
    from .main import app      # imported late: main imports the chat
    for full, route, inherited in _routes(app.routes):
        if full == path and 'GET' in (route.methods or ()):
            return route, inherited
    raise LookupError(path)


class _CannotRun(Exception):
    pass


def _resolve(call, user, db):
    """What FastAPI would have passed for this dependency. Anything this does not understand is refused."""
    if call is current_user:
        return user
    # Several route files open their own session under one of these two names. The screen gets the read-only one.
    if getattr(call, '__name__', '') in ('get_db', '_db') and getattr(call, '__module__', '').startswith('studioos.'):
        return db
    if inspect.isgeneratorfunction(call) or inspect.iscoroutinefunction(call):
        raise _CannotRun()
    kwargs = {}
    for name, param in inspect.signature(call).parameters.items():
        if not isinstance(param.default, DependsParam):
            raise _CannotRun()
        kwargs[name] = _resolve(param.default.dependency, user, db)
    return call(**kwargs)


def _run(path: str, user, db, given: dict):
    route, inherited = _route(path)
    # Router-level and route-level checks first: these are what refuse a role (403) before the screen runs.
    for dependency in inherited:
        _resolve(dependency.dependency, user, db)
    for dependant in route.dependant.dependencies:
        _resolve(dependant.call, user, db)
    handler = route.endpoint
    if inspect.iscoroutinefunction(handler):
        raise _CannotRun()
    kwargs = {}
    for name, param in inspect.signature(handler).parameters.items():
        default = param.default
        if isinstance(default, DependsParam):
            kwargs[name] = _resolve(default.dependency, user, db)
        elif name in given:
            kwargs[name] = given[name]
        elif isinstance(default, Param):
            if default.is_required():
                raise _CannotRun()
            kwargs[name] = default.get_default(call_default_factory=True)
        elif default is not inspect.Parameter.empty:
            kwargs[name] = default
        else:
            raise _CannotRun()
    return jsonable_encoder(handler(**kwargs))


def _hidden(key: str) -> bool:
    low = str(key).casefold()
    return any(part in low for part in _HIDDEN_PARTS) or bool(_HIDDEN_WORDS & set(re.split(r'[^a-z]+', low)))


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if not _hidden(k)}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _shorten(value, words, page, rows, left_out, where='', inside_row=False):
    """A page of each list, with a note of what was left out. ``words`` filter the outer lists only."""
    if isinstance(value, dict):
        return {k: _shorten(v, words, page, rows, left_out, f'{where}.{k}' if where else str(k), inside_row)
                for k, v in value.items()}
    if not isinstance(value, list):
        return value[:400] if isinstance(value, str) else value
    items = value
    if words and not inside_row:
        items = [v for v in items
                 if all(w in json.dumps(v, ensure_ascii=False, default=str).casefold() for w in words)]
    start = (page - 1) * rows if not inside_row else 0
    part = items[start:start + rows]
    if len(part) < len(items):
        left_out[where or 'rows'] = {'total': len(items), 'shown': len(part)}
    return [_shorten(v, words, page, rows, left_out, where, True) for v in part]


def _entity(db, given) -> tuple[int | None, list]:
    from .db import AccountingEntity
    firms = list(db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)))
    ids = [f.id for f in firms]
    chosen = given if given in ids else (ids[0] if ids else None)
    return chosen, [{'id': f.id, 'name': f.name} for f in firms] if len(firms) > 1 else []


def read_screen(user, args: dict, sink: dict) -> dict:
    """One screen for this person, or a plain sentence saying why not."""
    from .db import SessionLocal
    name = str((args or {}).get('screen') or '')
    if name not in SCREENS or user is None:
        return {'error': 'There is no screen called that.'}
    path, _, takes, kind, _words = SCREENS[name]
    try:
        ident = int(args['id']) if args.get('id') not in (None, '') else None
        page = max(int(args.get('page') or 1), 1)
    except (TypeError, ValueError):
        return {'error': 'The id and the page are whole numbers.'}
    words = [w for w in str(args.get('match') or '').casefold().split() if w]
    with SessionLocal() as db:
        db.commit = db.flush      # a screen is only read here: nothing it does can be saved
        try:
            given, firms = {}, []
            if takes == 'entity':
                entity, firms = _entity(db, ident)
                if entity is None:
                    return {'error': 'No company is set up in Books yet.'}
                given['entity_id'] = entity
            elif takes:
                if ident is None:
                    return {'error': f'Give the {takes} id. Look it up first.'}
                given[id_param(takes)] = ident
            payload = _run(path, user, db, given)
        except HTTPException as error:
            if error.status_code in (401, 403):
                return {'error': 'This person is not allowed to open that screen.'}
            return {'error': str(error.detail)[:300]}
        except (_CannotRun, LookupError):
            return {'error': 'That screen cannot be read from the chat.'}
        finally:
            db.rollback()
    payload = _clean(payload)
    rows = ROWS_PER_PAGE
    while True:
        left_out: dict = {}
        out = {'screen': name, 'data': _shorten(payload, words, page, rows, left_out)}
        if firms:
            out['companies'] = firms
        if left_out:
            out['left_out'] = left_out
            out['note'] = 'Only part of the list is here. Use match or page for the rest, and say so if you counted from it.'
        if len(json.dumps(out, ensure_ascii=False, default=str)) <= MAX_CHARS or rows <= 1:
            break
        rows //= 2
    if len(json.dumps(out, ensure_ascii=False, default=str)) > MAX_CHARS:
        return {'error': 'That screen holds too much to read at once. Use match with a name or a date.'}
    if kind == 'party':      # suppliers and clients: amounts only for the roles that see them there
        kind = 'money' if user.role in MONEY_READ_ROLES else 'all'
    _note(sink, name, kind, ident)
    return out


def _note(sink: dict, name: str, kind: str, ident: int | None) -> None:
    """So a later reading of this reply is hidden from someone who has since lost the access."""
    if kind == 'money':
        chat_sources.note(sink, 'finance', 0, name)
        chat_sources.note(sink, 'project', 0, 'scope')
    elif kind == 'project' and ident:
        chat_sources.note(sink, 'project', ident)
    elif kind == 'all':
        chat_sources.note(sink, 'project', 0, 'scope')


# ---- searching the person's own copy ----------------------------------------------------------------------------------

def find_words(ws, args: dict, sink: dict) -> dict:
    from . import data_workspace as dw
    words = [w for w in str((args or {}).get('words') or '').split() if w][:5]
    if not words:
        return {'error': 'Give a word or two to look for.'}
    found, searched = {}, 0
    for table, columns in ws.tables.items():
        if len(found) >= 8:
            break
        text = ' || \' \' || '.join(f'COALESCE("{c}", \'\')' for c in columns)
        where = ' AND '.join(f'({text}) LIKE \'%{w}%\' ESCAPE \'\\\'' for w in (_like(w) for w in words))
        keys = [c for c in ('id', 'project_id') if c in columns]
        try:
            result = dw.query(ws, f'SELECT * FROM "{table}" WHERE {where}', max_rows=4)
        except dw.QueryError:
            continue
        searched += 1
        rows = []
        for row in result.get('rows') or []:
            record = dict(zip(result.get('columns') or [], row))
            hit = next((f'{k}: {str(v)[:160]}' for k, v in record.items()
                        if isinstance(v, str) and any(w.casefold() in v.casefold() for w in words)), '')
            rows.append({**{k: record.get(k) for k in keys}, 'text': hit})
        if rows:
            found[table] = rows
            chat_sources.note_tool(sink, ws, 'query', {'sql': f'SELECT * FROM {table}'}, result)
    out = {'found': found, 'searched_tables': searched}
    if not found:
        out['note'] = 'Nothing in the tables you can read has all these words.'
    return out


def _like(word: str) -> str:
    """A word made safe inside a quoted LIKE pattern."""
    return word.replace(';', '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_').replace("'", "''")
