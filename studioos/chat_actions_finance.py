"""Chat action handlers for Packages 2 (Sales), 3 (Purchases & banking), and 4 (Reports and tax).

All reads call the same helpers/queries as the screens and respect role & project access.
All writes return a draft tuple (kind, data, questions, said) for approval — never direct DB writes.
Money is whole paise. Fictional data only in tests.
"""
from __future__ import annotations


from sqlalchemy import select

from .access import can_access_project, visible_project_ids
from .money_format import inr_with_paise as _rs
from .chart_of_accounts import local_today
from .db import (
    AccountingEntity, FinanceExpense, GLAccount,
    Party, Project, SalesInvoice,
)
from .security import FINANCE_READ, FINANCE_WRITE

from .roles import BOOKS_ROLES
from .roles import APPROVER_ROLES
from .roles import SITE_EXPENSE_ROLES
from .roles import PERIOD_READ_ROLES



def _reply(text: str, links: list[dict] | None = None, questions: list[str] | None = None) -> dict:
    res = {'text': text, 'links': links or []}
    if questions:
        res['questions'] = list(questions)
    return res


def _no(what: str) -> dict:
    return _reply(f'Your role does not include {what}. Ask the Admin or accounts.')


def _first_entity(db):
    # Only answers "is any company set up?". Never use it to pick a company: use entity_resolution.resolve_entity.
    return db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)).first()


# ---- Package 2: Sales ---------------------------------------------------------------------------------------

def handle_sales_summary(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing the sales summary')
    companies = list(db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)))
    if not companies:
        return _reply('No company is set up in Books yet.')
    if len(companies) != 1:
        return _reply('Sales totals depend on the company. Open Sales and choose a company.',
                      [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])
    ent = companies[0]
    from .sales_routes import sales_summary
    data = sales_summary(entity_id=ent.id, user=user, db=db)
    return _reply(
        f'Sales summary for {ent.name}: posted invoice receipts and client advances collected this month '
        f'{_rs(int(data["collected_paise"]))}; unallocated client advances {_rs(int(data["unallocated_advance_paise"]))}.',
        [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
    )


def handle_sales_quotes_list(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing quotations')
    from .sales_routes import list_quotes
    quotes = list_quotes(entity_id=None, user=user, db=db)['quotes']
    if not quotes:
        return _reply('There are no quotations yet.', [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])
    lines = [f'Quotations ({min(len(quotes), 10)} shown):']
    for quote in quotes[:10]:
        status = 'accepted' if quote['accepted'] else 'not marked accepted'
        lines.append(f"- {quote['quote_number']} (version {quote['version']}, {status}): {_rs(quote['total_paise'])}")
    if len(quotes) > 10:
        lines.append('The list is shortened; open Sales to see all quotations.')
    return _reply('\n'.join(lines), [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])


def handle_sales_unbilled_expenses(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing unbilled expenses')
    result = _reply('Unbilled expenses depend on the company and client. Open Sales and choose both to see the eligible expenses.',
                    [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])
    result['gap'] = {'reason': 'page_only', 'action': 'sales_unbilled_expenses'}
    return result


def handle_sales_draft(db, user, action_key: str, fields: dict, source_id: int):
    if user is None or user.role not in FINANCE_WRITE:
        return _no('drafting sales documents')
    return _reply(
        'No draft was created. Open Sales to enter the details and send the change for approval.',
        [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
    )


# ---- Package 3: Purchases & banking -------------------------------------------------------------------------

def handle_bills_due(db, user, *, week_only: bool = False, calendar_week: bool = False) -> dict:
    if user is None or user.role not in BOOKS_ROLES:
        return _no('viewing bills due')
    ent = _first_entity(db)
    if ent is None:
        return _reply('No company is set up for accounting yet. Open Accounting and setup to set one up.',
                      [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    from .books_routes import bills_due
    data = bills_due(user=user, db=db)
    overdue = data.get('overdue') or []
    week = data.get('due_this_week') or []
    later = data.get('due_later') or []
    if calendar_week:
        from datetime import date, timedelta
        today = date.fromisoformat(data['today'])
        end = (today + timedelta(days=6 - today.weekday())).isoformat()
        week = [row for row in week if row.get('due_date') and row['due_date'] <= end]
    lines = ([f"Bills due from {data['today']} through {end} across companies:"] if calendar_week else
             [f"Bills due from today through seven days from today across companies (as of {data.get('today', 'today')}):"] if week_only else
             [f'Bills due: {len(overdue)} overdue, {len(week)} due from today through seven days from today, {len(later)} due later, across companies.'])
    selected = week if week_only else overdue + week + later
    for row in selected[:20]:
        lines.append(f"- {row.get('supplier_name') or 'Supplier'} · {row.get('invoice_number') or 'bill'} · due {row.get('due_date') or 'not set'} · outstanding {_rs(int(row['owed_paise']))}")
    if not selected:
        lines.append('No unpaid bills found for this period.')
    if len(selected) > 20:
        lines.append('The list is shortened; open Books for all bills.')
    return _reply('\n'.join(lines), [{'label': 'Open Books', 'view': 'books', 'kind': 'screen'}])


def handle_my_petty_cash_and_claims(db, user) -> dict:
    if user is None:
        return _no('viewing your petty cash and reimbursements')
    from .db import FinancePettyCashAccount
    from .staff_reimbursements import amount_owed
    accts = list(db.scalars(select(FinancePettyCashAccount).where(FinancePettyCashAccount.user_id == user.id)))
    owed = int(amount_owed(db, user.id))
    if not accts:
        return _reply(f'You do not have a petty cash account yet. Your posted staff reimbursement balance is {_rs(owed)}.')
    lines = ['Your petty cash accounts:']
    for a in accts:
        lines.append(f'- Account #{a.account_id} (entity #{a.entity_id})')
    lines.append(f'Your posted staff reimbursement balance is {_rs(owed)}.')
    return _reply('\n'.join(lines))


def _choose_project(db, user, wanted):
    """(project, None), or (None, a reply that asks which one). A hidden project reads the same as a missing one."""
    visible = visible_project_ids(db, user)
    query = select(Project).where(Project.deleted_at.is_(None))
    if visible is not None:
        query = query.where(Project.id.in_(visible or {-1}))
    projects = list(db.scalars(query.order_by(Project.name)))
    link = [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}]
    wanted = str(wanted or '').strip()
    if not wanted:
        if not projects:
            return None, _reply('No projects are available to you yet.', link)
        return None, _reply('Which project? ' + ', '.join(p.name for p in projects[:20]), link, ['project'])
    matches = [p for p in projects if str(p.id) == wanted or p.name.casefold() == wanted.casefold()]
    if len(matches) != 1:
        return None, _reply('I could not find that project. Which project?', link, ['project'])
    return matches[0], None


def handle_project_accounting(db, user, project_name: str = '') -> dict:
    """The project page's Money section in words, from the same reader (financial_statements.project_accounting_summary)."""
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing project accounting')
    project, question = _choose_project(db, user, project_name)
    if project is None:
        if question.get('questions'):
            question['clarify_ops'] = {'action': 'books_project_accounting', 'missing': 'project', 'fields': {}}
        return question
    from .financial_statements import project_accounting_summary

    data = project_accounting_summary(db, project.id)
    cash, pnl = data['cash'], data['pnl']
    contract, left = project.contract_value_paise, data['budget_remaining_paise']
    lines = [f"Money summary for {project.name}:",
             f"- Client contract value: {'not decided' if contract is None else _rs(contract)}",
             f"- Approved budget: {'not decided' if data['budget_undecided'] else _rs(data['budget_paise'])}",
             f"- Costs so far: {_rs(data['actual_cost_paise'])} (staff time {_rs(data['staff_time_paise'])})",
             f"- Ordered, not yet billed: {_rs(data['po_remaining_paise'])}"]
    if left is not None:
        lines.append(f"- Budget left after orders: {_rs(left)}" if left >= 0 else f"- Over budget after orders by {_rs(-left)}")
    lines += [f"- Supplier bills: {_rs(data['bills_total_paise'])}; owed to suppliers {_rs(cash['owed_to_suppliers_paise'])}",
              f"- Invoiced to the client: {_rs(data['invoiced_paise'])}; received {_rs(data['received_paise'])}"
              + (f" and TDS held back {_rs(data['tds_withheld_paise'])}" if data['tds_withheld_paise'] else '')
              + f"; owed by the client {_rs(data['receivable_paise'])}",
              f"- Net profit in Books (invoiced less costs): {_rs(pnl['net_profit_paise'])}",
              f"- Cash position: {_rs(cash['cash_position_paise'])} "
              f"(received {_rs(cash['cash_in_paise'])}, paid out {_rs(cash['paid_out_paise'])})"]
    for label, key in (('Client advance not yet used', 'client_advances_unused_paise'),
                       ('Supplier advances not yet set against a bill', 'supplier_advances_open_paise'),
                       ('Staff claims not yet paid back', 'staff_claims_unpaid_paise')):
        if cash[key]:
            lines.append(f'- {label}: {_rs(cash[key])}')
    if project.company_id is None:
        lines.append('This project has no company yet, so Books has no entries for it.')
    lines.append('Approved entries only, the same figures as the Money section of the project page.')
    return _reply('\n'.join(lines), [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}])


# ---- Package 4: Reports and tax -------------------------------------------------------------------------------

def handle_books_report(db, user, report_kind: str = 'pnl', company=None) -> dict:
    if user is None or user.role not in BOOKS_ROLES:
        return _no('viewing financial reports')
    from .chat_capabilities import CAPABILITIES, normalize_books_report
    rk = str(report_kind or 'pnl').strip().lower().replace('_', ' ')
    report = normalize_books_report(rk)
    if report is None:
        result = _reply('I cannot read that financial report in chat yet. Open Reports and tax to review it.',
                        [{'label': 'Open Reports and tax', 'view': 'reports', 'kind': 'screen'}])
        result['gap'] = {'reason': 'unknown_report', 'action': 'books_reports'}
        return result
    if CAPABILITIES[('books_reports', report)]['status'] == 'page':
        name = CAPABILITIES[('books_reports', report)]['phrase']
        result = _reply(f'The chat cannot show {name} yet. Open Reports and tax and choose the report there.',
                        [{'label': 'Open Reports and tax', 'view': 'reports', 'kind': 'screen'}])
        result['gap'] = {'reason': 'page_only', 'action': 'books_reports', 'report': report}
        return result
    if CAPABILITIES[('books_reports', report)]['status'] != 'chat':
        result = _reply('The chat cannot show this report yet. Open Reports and tax to continue.',
                        [{'label': 'Open Reports and tax', 'view': 'reports', 'kind': 'screen'}])
        result['gap'] = {'reason': 'unsupported', 'action': 'books_reports', 'report': report}
        return result
    from .universal_routes import companies
    entities = companies(user=user, db=db)
    if not entities:
        return _reply('No company is set up for accounting yet. Open Accounting and setup to set one up.',
                      [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    matches = [row for row in entities if company is None or str(row['id']) == str(company) or row['name'].casefold() == str(company).strip().casefold()]
    if len(matches) != 1:
        message = ('Which company? ' + ', '.join(row['name'] for row in entities[:20]) if company is None
                   else 'I could not find a unique company. Which company?')
        result = _reply(message, [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}], ['company'])
        result['clarify_books_report'] = rk
        return result
    from types import SimpleNamespace
    ent = SimpleNamespace(**matches[0])
    today = local_today().isoformat()
    from .chart_of_accounts import fy_start as _fy_start
    fy_start = _fy_start().isoformat()
    if report == 'trial_balance':
        from .accounting_kernel import trial_balance
        tb = trial_balance(db, ent.id)
        accounts = tb.get('accounts') or []
        dr = sum(r.get('debit_paise', 0) for r in accounts)
        cr = sum(r.get('credit_paise', 0) for r in accounts)
        return _reply(
            f'Trial balance for {ent.name}: Total Debits {_rs(dr)}, Total Credits {_rs(cr)} ({len(accounts)} accounts).',
            [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
        )
    if report != 'pnl':
        result = _reply('The chat cannot show this report yet. Open Reports and tax to continue.',
                        [{'label': 'Open Reports and tax', 'view': 'reports', 'kind': 'screen'}])
        result['gap'] = {'reason': 'unsupported', 'action': 'books_reports', 'report': report}
        return result
    from .financial_statements import profit_and_loss
    pnl = profit_and_loss(db, ent.id, date_from=fy_start, date_to=today)
    return _reply(
        f'Profit & Loss for {ent.name} ({fy_start} to {today}): '
        f'Income {_rs(pnl.get("total_income_paise", 0))}, '
        f'Expenses {_rs(pnl.get("total_expense_paise", 0))}, '
        f'Net {_rs(pnl.get("net_profit_paise", 0))}.',
        [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
    )


def handle_period_and_tax_read(db, user, *, include_periods=True, include_tax=True) -> dict:
    if user is None or user.role not in PERIOD_READ_ROLES:
        return _no('viewing period locks and tax rules')
    from . import period_routes, universal_routes
    if not include_periods:
        links = ([{'label': 'Open Tax rules', 'view': 'taxrules', 'kind': 'screen'}]
                 if user.role in BOOKS_ROLES else [])
        result = _reply('Open Tax rules to review GST and TDS rules.' if links else
                        'Ask the Admin or accounts to review GST and TDS rules.', links)
        result['gap'] = {'reason': 'page_only', 'action': 'period_and_tax_read'}
        return result
    companies = universal_routes.companies(user=user, db=db)
    if not companies:
        return _reply('No company is set up for accounting yet.',
                      [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    lines = ['Period locks by company:']
    for company in companies[:20]:
        rows = period_routes.locks(entity_id=company['id'], user=user, db=db)
        count = sum(1 for row in rows if row['open'])
        lines.append(f"- {company['name']}: {count} active area lock(s).")
    if len(companies) > 20:
        lines.append('The company list is shortened.')
    links = []
    if include_tax and user.role in BOOKS_ROLES:
        lines.append('Open Tax rules to review GST and TDS rules.')
        links.append({'label': 'Open Tax rules', 'view': 'taxrules', 'kind': 'screen'})
    elif include_tax:
        lines.append('Ask the Admin or accounts to review GST and TDS rules.')
    result = _reply('\n'.join(lines), links)
    if include_tax:
        result['gap'] = {'reason': 'page_only', 'action': 'period_and_tax_read'}
    return result


def handle_ledger_read(db, user, action_key: str, fields: dict):
    """Use the same access checks and report readers as the finance screens."""
    if user is None or user.role not in FINANCE_READ:
        return _no('viewing the ledger')
    from . import universal_routes as routes
    from .chat_capabilities import CAPABILITIES

    link = [{'label': 'Open Chart of accounts', 'view': 'chart', 'kind': 'screen'}]
    report = str(fields.get('report') or '').strip().lower().replace(' ', '_').replace('-', '_')
    if report == 'chart_of_accounts':
        report = 'chart'
    capability = CAPABILITIES.get((action_key, report))
    if capability is None or capability['status'] != 'chat':
        result = _reply('I cannot read that ledger report in chat yet. Open Accounting and setup.',
                        [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
        result['gap'] = {'reason': 'unknown_report', 'action': action_key, 'report': report}
        return result
    if report == 'parties':
        from fastapi import HTTPException
        from .books_routes import party_page
        from .party_access import visible_party_ids
        allowed = visible_project_ids(db, user)
        party_ids = visible_party_ids(db, user, allowed)
        query = select(Party).where(Party.deleted_at.is_(None))
        if party_ids is not None:
            query = query.where(Party.id.in_(party_ids or {-1}))
        parties = list(db.scalars(query.order_by(Party.name)))
        party = fields.get('party') or fields.get('party_id')
        link = [{'label': 'Open Books and cash', 'view': 'books', 'kind': 'screen'}] if user.role in BOOKS_ROLES else []
        matches = [row for row in parties if party is not None and
                   (str(row.id) == str(party) or row.name.casefold() == str(party).strip().casefold())]
        if len(matches) != 1:
            text = 'Which contact should I check?' if not party else 'I could not find a unique contact. Which contact?'
            if parties:
                text += ' ' + ', '.join(row.name for row in parties[:20])
                if len(parties) > 20:
                    text += ' (first 20 shown)'
            elif not party:
                text = 'No contacts are available to you yet.'
                return _reply(text, link)
            result = _reply(text, link, ['party'])
            result['clarify_party'] = True
            return result
        try:
            data = party_page(party_id=matches[0].id, user=user, db=db)
        except HTTPException:
            return _reply('I could not find that contact.', link)
        name = data['party']['name']
        if 'owed_paise' not in data:
            return _reply(f'{name}: no supplier balance is available in this view.', link)
        return _reply(f"{name}: supplier bills outstanding across companies {_rs(int(data['owed_paise']))}.", link)
    if report == 'project_costs':
        link = [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}]
        project, result = _choose_project(db, user, fields.get('project') or fields.get('project_id'))
        if project is None:
            if result.get('questions'):
                result['clarify_project'] = True
            return result
        data = routes.project_posted_costs(project_id=project.id, user=user, db=db)
        entries = data.get('entries') or []
        lines = [f"Posted costs for {project.name}: {_rs(int(data['posted_material_expense_net_paise']))}."]
        lines.extend(f"- Journal #{row['journal_id']}: {row['side']} {_rs(int(row['amount_paise']))}" for row in entries[:20])
        lines.append(f"Basis: {data['basis']}.")
        if len(entries) > 20 or data.get('truncated'):
            lines.append('The entry list is shortened.')
        return _reply('\n'.join(lines), link)
    if report == 'watchlist':
        rows = routes.account_watchlist(user=user, db=db).get('accounts') or []
        if not rows:
            return _reply('You are not watching any accounts. Open an account page in Chart of accounts and choose Watch this account.', link)
        lines = [f'Accounts you watch ({len(rows)}):']
        for r in rows[:20]:
            tail = f" — {_rs(int(r['balance_paise']))} {r.get('side') or ''}".rstrip() if r.get('balance_paise') is not None else ''
            lines.append(f"- {r['code']}: {r['name']}{' (inactive)' if r.get('active') is False else ''}{tail}")
        return _reply('\n'.join(lines), link)
    companies = routes.companies(user=user, db=db)
    if not companies:
        return _reply('No company is set up for accounting yet. Open Accounting and setup to set one up.',
                      [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    company = fields.get('company') or fields.get('entity_id')
    if company is not None:
        matches = [c for c in companies if str(c['id']) == str(company) or c['name'].casefold() == str(company).casefold()]
    else:
        matches = companies
    if not matches:
        return _reply('I could not find that company.', link)
    if len(matches) != 1:
        result = _reply('Which company? ' + ', '.join(c['name'] for c in companies), link, ['company'])
        result['clarify_company'] = report
        bank = fields.get('bank') or fields.get('bank_id')
        if report == 'bank_book' and isinstance(bank, (str, int)) and len(str(bank)) <= 200:
            result['clarify_fields'] = {'bank': str(bank)}
        if report == 'general_ledger':
            result['clarify_fields'] = {key: str(fields[key]) for key in ('account', 'start_date', 'end_date')
                                        if isinstance(fields.get(key), (str, int)) and len(str(fields[key])) <= 200}
        return result
    entity = matches[0]
    if report == 'chart':
        data = routes.chart_of_accounts_report(entity_id=entity['id'], user=user, db=db)
        rows = data.get('accounts') or []
        if not rows:
            return _reply('No chart of accounts yet. Open Chart of accounts to set one up for approval.', link)
        lines = [f"Chart of accounts for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- {r['code']}: {r['name']}" for r in rows[:50])
        if len(rows) > 50:
            lines.append('Open Chart of accounts to see the full chart.')
        return _reply('\n'.join(lines), link)
    if report == 'account_page':
        from fastapi import HTTPException
        accounts = routes.chart_of_accounts_report(entity_id=entity['id'], user=user, db=db).get('accounts') or []
        account = fields.get('account') or fields.get('account_id')
        found = [row for row in accounts if account is not None and str(account).strip().casefold() in
                 (str(row['id']).casefold(), str(row['code']).casefold(), str(row['name']).casefold())]
        if len(found) != 1:
            text = 'Which account? ' if account is None else 'I could not find a unique account. Which account? '
            return _reply(text + ', '.join(f"{row['code']} {row['name']}" for row in accounts[:20]), link, ['account'])
        try:
            data = routes.account_details_report(entity_id=entity['id'], account_id=found[0]['id'], limit=5, user=user, db=db)
        except HTTPException as error:
            return _reply(f'The account page could not be read: {error.detail}', link)
        acc = data['account']
        lines = [f"{acc.get('display_code') or acc['code']} {acc['name']} — {' › '.join(c['name'] for c in data['breadcrumb'])}"]
        if data.get('purposes'):
            lines.append('Used as: ' + ', '.join(data['purposes']) + '.')
        lines.append('Where it is used: ' + ('; '.join(u['text'] for u in data['where_used']) + '.' if data['where_used'] else 'nothing depends on it, so it can be made inactive.'))
        if data.get('sub_accounts'):
            lines.append(f"It has {len(data['sub_accounts'])} sub-accounts.")
        last = (data.get('history') or [None])[0]
        if last:
            lines.append(f"Last changed {(last.get('when') or '')[:10]} by {last.get('by') or 'someone'} (ticket #{last['ticket_id']}).")
        return _reply('\n'.join(lines), link)
    if report == 'general_ledger':
        from fastapi import HTTPException
        accounts = routes.chart_of_accounts_report(entity_id=entity['id'], user=user, db=db).get('accounts') or []
        ledger_link = [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}]
        if not accounts:
            return _reply('No chart of accounts is set up for this company yet.', ledger_link)
        account = fields.get('account') or fields.get('account_id')
        matches = [row for row in accounts if account is not None and str(account).strip().casefold() in
                   (str(row['id']).casefold(), str(row['code']).casefold(), str(row['name']).casefold())]
        if len(matches) != 1:
            text = 'Which account? ' if account is None else 'I could not find a unique account. Which account? '
            answer = _reply(text + ', '.join(f"{row['code']} {row['name']}" for row in accounts[:20]), ledger_link, ['account'])
            answer['clarify_account'] = {'company': entity['id'], **{key: fields[key] for key in ('start_date', 'end_date') if isinstance(fields.get(key), str) and len(fields[key]) <= 20}}
            return answer
        try:
            data = routes.general_ledger_report(entity_id=entity['id'], account_id=matches[0]['id'],
                                                start_date=fields.get('start_date') or None, end_date=fields.get('end_date') or None,
                                                user=user, db=db)
        except HTTPException as error:
            return _reply(f'The general ledger could not be read: {error.detail}', ledger_link)
        entries = data.get('entries') or []
        period = f"{data.get('start_date') or 'beginning'} to {data.get('end_date') or 'latest'}"
        lines = [f"General ledger for {data['account_code']} {data['account_name']} ({period}; {min(len(entries), 50)} entries shown):"]
        lines.extend(f"- {row['posted_date_utc']} journal #{row['journal_id']}: {row['side']} {_rs(int(row['amount_paise']))}" for row in entries[:50])
        if not entries:
            lines.append('No entries found for this account in the selected period.')
        lines.append(f"Opening (debit positive): {_rs(int(data['opening_signed_debit_paise']))}; debits {_rs(int(data['debit_paise']))}; credits {_rs(int(data['credit_paise']))}; closing (debit positive): {_rs(int(data['closing_signed_debit_paise']))}.")
        lines.append(f"Basis: {data['basis']}")
        if len(entries) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), ledger_link)
    if report == 'payables':
        data = routes.payable_register(entity_id=entity['id'], user=user, db=db)
        rows = (data.get('bills') or []) + (data.get('direct_bills') or [])
        lines = [f"Payables for {entity['name']} ({min(len(rows), 50)} bills shown):"]
        lines.extend(f"- {r.get('invoice_number') or 'Bill'}: outstanding {_rs(int(r.get('outstanding_paise') or 0))}" for r in rows[:50])
        lines.append(f"Total outstanding: {_rs(int(data.get('outstanding_total_paise') or 0))}.")
        if data.get('basis'):
            lines.append(f"Basis: {data['basis']}.")
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for the full list.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'banks':
        from .chat_query_records import masked_bank_identifier
        rows = routes.banks(entity_id=entity['id'], user=user, db=db)
        lines = [f"Banks for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- {row['name']} ({masked_bank_identifier(row.get('masked_identifier')) or 'no identifier'})" for row in rows[:50])
        if not rows:
            lines.append('No banks are set up yet.')
        if len(rows) > 50:
            lines.append('The list is shortened.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'bank_book':
        banks = routes.banks(entity_id=entity['id'], user=user, db=db)
        ledger_link = [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}]
        if not banks:
            return _reply('No banks are set up for this company yet.', ledger_link)
        bank = fields.get('bank') or fields.get('bank_id')
        if bank is None or not str(bank).strip():
            answer = _reply('Which bank? ' + ', '.join(row['name'] for row in banks[:20]), ledger_link, ['bank'])
            answer['clarify_bank'] = {'report': report, 'company': entity['id']}
            return answer
        matches = [row for row in banks if str(row['id']) == str(bank) or row['name'].casefold() == str(bank).strip().casefold()]
        if len(matches) != 1:
            answer = _reply('I could not find a unique bank. Which bank?', ledger_link, ['bank'])
            answer['clarify_bank'] = {'report': report, 'company': entity['id']}
            return answer
        data = routes.bank_book(bank_id=matches[0]['id'], user=user, db=db)
        rows = data.get('movements') or []
        lines = [f"Bank book for {data['bank']} ({min(len(rows), 50)} movements shown):"]
        lines.extend(f"- Journal #{row['journal_id']}: {row['side']} {_rs(int(row['amount_paise']))}" for row in rows[:50])
        if not rows:
            lines.append('No bank-book movements found.')
        lines.append(f"Net book balance (debit positive): {_rs(int(data.get('book_net_paise') or 0))}.")
        if data.get('note'):
            lines.append(data['note'])
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), ledger_link)
    if report == 'closed_periods':
        rows = routes.closed_periods(entity_id=entity['id'], user=user, db=db)
        lines = [f"Closed periods for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- {row['period']}" for row in rows[:50])
        if not rows:
            lines.append('No accounting periods are closed yet.')
        if len(rows) > 50:
            lines.append('The list is shortened.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'staff_claims':
        rows = routes.staff_claims(entity_id=entity['id'], user=user, db=db)
        lines = [f"Open staff claims for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- {row.get('staff') or 'Staff'} · {row['date']} · {_rs(int(row['amount_paise']))}" for row in rows[:50])
        if not rows:
            lines.append('No open staff claims found.')
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'reversals':
        rows = routes.reversal_register(entity_id=entity['id'], user=user, db=db)
        lines = [f"Reversals for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- Journal #{row['original_journal_id']} reversed by #{row['reversing_journal_id']}: {row['reason']}" for row in rows[:50])
        if not rows:
            lines.append('No reversals found.')
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'journals':
        rows = routes.journal_register(entity_id=entity['id'], user=user, db=db, limit=51, offset=0)
        lines = [f"Journals for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- Journal #{row['id']}: {row['status']} ({row['source_event']})" for row in rows[:50])
        if not rows:
            lines.append('No journals found.')
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'advances':
        data = routes.supplier_advances(entity_id=entity['id'], user=user, db=db)
        rows = data.get('advances') or []
        lines = [f"Supplier advances for {entity['name']} ({min(len(rows), 50)} shown):"]
        lines.extend(f"- Advance #{row['id']}: {_rs(int(row['amount_paise']))}, unallocated {_rs(int(row['unallocated_paise']))}" for row in rows[:50])
        if not rows:
            lines.append('No supplier advances found.')
        if len(rows) > 50:
            lines.append('The list is shortened; open Accounting and setup for more.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report == 'integrity':
        from fastapi import HTTPException
        try:
            data = routes.financial_integrity_report(entity_id=entity['id'], user=user, db=db)
        except HTTPException:
            return _reply('The ledger integrity check could not be completed. Open Accounting and setup for details.',
                          [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
        findings = data.get('findings') or []
        if data.get('passed') is True and not data.get('truncated'):
            lines = [f"The ledger integrity check for {entity['name']} found no issues in its checks."]
        else:
            lines = [f"The ledger integrity check for {entity['name']} needs review ({len(findings)} findings)."]
            lines.extend(f"- {row.get('message', 'Review this finding')}" for row in findings[:20])
            if len(findings) > 20 or data.get('truncated'):
                lines.append('The findings shown are incomplete; open Accounting and setup for details.')
        return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    if report != 'trial_balance':
        result = _reply('The chat cannot show this report yet. Open Accounting and setup to continue.',
                        [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
        result['gap'] = {'reason': 'unsupported', 'action': action_key, 'report': report}
        return result
    data = routes.trial_balance(entity_id=entity['id'], user=user, db=db)
    rows = data.get('accounts') or []
    debit = sum(int(r.get('debit_paise') or 0) for r in rows)
    credit = sum(int(r.get('credit_paise') or 0) for r in rows)
    lines = [f"Trial balance for {entity['name']} ({min(len(rows), 50)} of {len(rows)} accounts shown):"]
    lines.extend(f"- {r['code']}: {r['name']} — debit {_rs(int(r.get('debit_paise') or 0))}, credit {_rs(int(r.get('credit_paise') or 0))}" for r in rows[:50])
    lines.append(f'Total debits {_rs(debit)}, total credits {_rs(credit)}.')
    if data.get('basis'):
        lines.append(f"Basis: {data['basis']}.")
    if len(rows) > 50:
        lines.append('The list is shortened; open the ledger to see the full report.')
    return _reply('\n'.join(lines), [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])


def dispatch_finance_action(db, user, action_key: str, fields: dict, source_id: int):
    """Dispatch Packages 2, 3, and 4 actions from run_ai_action."""
    if action_key in ('books_ledger_query', 'ledger_reports'):
        return handle_ledger_read(db, user, action_key, fields or {})
    if action_key == 'sales_summary':
        return handle_sales_summary(db, user)
    if action_key == 'sales_quotes_list':
        return handle_sales_quotes_list(db, user)
    if action_key == 'sales_unbilled_expenses':
        return handle_sales_unbilled_expenses(db, user)
    if action_key in ('draft_sales_quote', 'draft_sales_invoice', 'draft_sales_credit_note', 'draft_sales_advance'):
        result = handle_sales_draft(db, user, action_key, fields, source_id)
        if isinstance(result, dict) and result.get('links'):
            result['gap'] = {'reason': 'page_only', 'action': action_key}
        return result
    if action_key == 'books_bills_due':
        return handle_bills_due(db, user)
    if action_key == 'books_project_accounting':
        return handle_project_accounting(db, user, str((fields or {}).get('project') or ''))
    if action_key == 'my_petty_cash_and_claims':
        return handle_my_petty_cash_and_claims(db, user)
    if action_key == 'books_reports':
        return handle_books_report(db, user, str((fields or {}).get('report') or 'pnl'), (fields or {}).get('company'))
    if action_key == 'period_and_tax_read':
        return handle_period_and_tax_read(db, user)
    return None
