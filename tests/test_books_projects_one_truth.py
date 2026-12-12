"""Books and Projects must tell the same story about the same project, client or supplier (BOOKS_PROJECTS_GAPS.md).

Each test makes something in one area and reads it back in the other. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import FinancePurchaseOrder, Party, Project, SessionLocal

from .conftest import write
from .test_books_ageing_due_date import _day, _invoice
from .test_v098_universal_accounting import propose as books_propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def ok(admin, ticket_id):
    r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    assert r.status_code == 200, r.text
    return r.json()


def propose(admin, kind, data):
    """A typed business proposal (project, client, supplier, task), as the screens send it."""
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})
    assert r.status_code == 200, r.text
    return r.json()


def books_client(admin, name):
    r = write(admin, 'post', '/api/books/clients', {'name': name, 'gst_treatment': 'unregistered'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        return db.scalar(select(Party.id).where(Party.name == name)), r.json()['ticket_id']


def project_row(admin, pid):
    return next(p for p in admin.get('/api/projects').json() if p['id'] == pid)


def money(admin, pid):
    return admin.get(f'/api/projects/{pid}/page').json()['data']['money']


def bill(admin, entity, vid, pid, number, amount, po_id=None):
    cement = _acc_by_code(entity, 'CEMENT')
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'po_id': po_id,
        'bill_date': _day(0), 'due_date': _day(30), 'payment_terms_days': 30, 'supply_type': 'intra',
        'tds_section': '', 'tds_paise': 0, 'amount_paise': amount,
        'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement',
                   'amount_paise': amount, 'tax_rate_bps': 0}]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])


# E1 ---------------------------------------------------------------------------------------------------------
def test_an_order_billed_through_the_bill_form_is_not_counted_twice(admin):
    entity, pid, vid = _setup_with_chart(admin)
    save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                                    'po_number': 'ONE-PO-1', 'amount_paise': 1_000_000}))
    with SessionLocal() as db:
        po_id = db.scalar(select(FinancePurchaseOrder.id).where(FinancePurchaseOrder.po_number == 'ONE-PO-1'))
    assert money(admin, pid)['committed_paise'] == 1_000_000

    bill(admin, entity, vid, pid, 'ONE-BILL-1', 400_000, po_id=po_id)
    m = money(admin, pid)
    assert (m['cost_to_date_paise'], m['committed_paise'], m['known_costs_paise']) == (400_000, 600_000, 1_000_000)

    bill(admin, entity, vid, pid, 'ONE-BILL-2', 600_000, po_id=po_id)
    m = money(admin, pid)
    assert (m['cost_to_date_paise'], m['committed_paise'], m['known_costs_paise']) == (1_000_000, 0, 1_000_000)
    budgets = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    assert budgets['commitments_paise'] == 0
    accounting = admin.get(f'/api/books/projects/{pid}/accounting').json()
    assert accounting['po_remaining_paise'] == m['committed_paise']


# F1, F2 ------------------------------------------------------------------------------------------------------
def test_a_client_who_owes_money_cannot_be_undone(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid, ticket = books_client(admin, 'Fictional Owing Client')
    _invoice(admin, entity, cid, pid, 'ONE-UNDO-1', invoice_days_ago=0, due_in=30)
    undo = write(admin, 'post', f'/api/tickets/{ticket}/reverse', {'reason': 'Fictional: entered by mistake'})
    assert undo.status_code == 409 and 'sales invoices' in undo.text, undo.text
    assert admin.get(f'/api/books/parties/{cid}').status_code == 200


def test_a_client_with_nothing_linked_can_still_be_undone(admin):
    cid, ticket = books_client(admin, 'Fictional Spare Client')
    undo = write(admin, 'post', f'/api/tickets/{ticket}/reverse', {'reason': 'Fictional: entered by mistake'})
    assert undo.status_code == 200, undo.text
    ok(admin, undo.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{cid}').status_code == 404


def test_a_project_with_files_or_a_draft_waiting_cannot_be_undone(admin):
    from studioos.db import Document

    made = write(admin, 'post', '/api/projects', {'name': 'Fictional Undo Project', 'budget': ''})
    ok(admin, made.json()['ticket_id'])
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.name == 'Fictional Undo Project'))
        db.add(Document(project_id=pid, name='plan.pdf', relative_path='fictional/undo/plan.pdf'))
        db.commit()
    undo = write(admin, 'post', f'/api/tickets/{made.json()["ticket_id"]}/reverse', {'reason': 'Fictional: entered twice'})
    assert undo.status_code == 409 and 'files' in undo.text, undo.text

    other = write(admin, 'post', '/api/projects', {'name': 'Fictional Draft Project', 'budget': ''})
    ok(admin, other.json()['ticket_id'])
    with SessionLocal() as db:
        pid2 = db.scalar(select(Project.id).where(Project.name == 'Fictional Draft Project'))
    propose(admin, 'update_project', {'id': pid2, 'location': 'Fictional Nagar'})
    undo = write(admin, 'post', f'/api/tickets/{other.json()["ticket_id"]}/reverse', {'reason': 'Fictional: entered twice'})
    assert undo.status_code == 409 and 'drafts waiting' in undo.text, undo.text


# B1, B3 ------------------------------------------------------------------------------------------------------
def _new_project(admin, name, **extra):
    made = write(admin, 'post', '/api/projects', {'name': name, **extra})
    assert made.status_code == 200, made.text
    ok(admin, made.json()['ticket_id'])
    with SessionLocal() as db:
        return db.scalar(select(Project.id).where(Project.name == name))


def test_a_budget_change_shows_the_same_on_every_screen(admin):
    entity, _, _ = _setup_with_chart(admin)
    pid = _new_project(admin, 'Fictional Budget Project', budget='500000', company_id=entity)
    ok(admin, propose(admin, 'update_project', {'id': pid, 'amount_paise': 90_000_000})['ticket_id'])
    page = admin.get(f'/api/projects/{pid}/page').json()
    budgets = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    home = admin.get('/api/books/home').json()
    books = next(p for c in home['companies'] for p in c['projects'] if p['id'] == pid)
    assert page['project']['approved_budget_paise'] == budgets['approved_budget_paise'] == books['budget_paise'] == 90_000_000
    assert page['project']['budget_status'] == 'revised'
    from studioos.db import Audit
    with SessionLocal() as db:
        notes = db.scalars(select(Audit.description).where(Audit.action == 'budget_change', Audit.entity_id == pid)).all()
    assert notes and 'changed from' in notes[-1]


def test_the_project_page_form_keeps_budget_and_contract_value_apart():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'projectpage.js').read_text(encoding='utf-8')
    assert 'Approved budget (₹)' in js and 'Client contract value (₹)' in js
    assert "'contract_value_paise'" in js and 'approved_budget_paise' in js
    assert '<span>Contract value (₹)</span><input name="budget"' not in js


# B2, G3, G4, G5 ----------------------------------------------------------------------------------------------
def test_only_one_reader_reads_the_raw_project_budget_column():
    """A project's budget is read through project_budget.effective_budget_paise (or budget_position), never
    straight from Project.budget_paise, so every screen, chat answer and report shows the same figure."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / 'studioos'
    pattern = re.compile(r'(?<!approved_)(?<!new_)(?<!previous_)\b(\w+)\.budget_paise\b(?!\s*=[^=])')
    # Other tables that also have a budget_paise column: a Work budget breach and a recurring budget.
    other_tables = {('budget_routes.py', 'b'), ('business_notices.py', 'breach'), ('recurring_budgets.py', 'b')}
    found = []
    for path in sorted(root.glob('*.py')):
        if path.name == 'project_budget.py':
            continue
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            for match in pattern.finditer(line):
                if (path.name, match.group(1)) not in other_tables:
                    found.append(f'{path.name}:{number}: {line.strip()}')
    assert not found, 'Read the budget with effective_budget_paise():\n' + '\n'.join(found)


def test_over_budget_means_the_same_in_the_budget_screen_chat_and_connector(admin):
    from studioos.chat_alerts import _finance_alerts
    from studioos.chart_of_accounts import local_today
    from studioos.db import User

    entity, pid, vid = _setup_with_chart(admin)
    ok(admin, propose(admin, 'update_project', {'id': pid, 'amount_paise': 500_000})['ticket_id'])
    # Nothing posted yet, but an order larger than the budget: over budget on known costs.
    save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                                    'po_number': 'ONE-PO-OVER', 'amount_paise': 900_000}))
    screen = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    assert screen['over_budget'] is True and screen['remaining_paise'] == -400_000
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.role == 'admin'))
        over, _ = _finance_alerts(db, owner, local_today())
        name = db.get(Project, pid).name
    assert name in over
    accounting = admin.get(f'/api/books/projects/{pid}/accounting').json()
    assert accounting['budget_remaining_paise'] == screen['remaining_paise'] and accounting['over_budget'] is True
    work = admin.get(f'/api/budgets/project/{pid}/money').json()
    assert work['approved_budget_paise'] == 500_000
    assert work['contract_value_paise'] == admin.get(f'/api/projects/{pid}/page').json()['project']['contract_value_paise']


# A1, A2, I1 --------------------------------------------------------------------------------------------------
def test_the_first_client_billed_becomes_the_projects_client(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid, _ = books_client(admin, 'Fictional First Client')
    other, _ = books_client(admin, 'Zeta Independent Owners')
    assert project_row(admin, pid)['client_id'] is None
    _invoice(admin, entity, cid, pid, 'ONE-LINK-1', invoice_days_ago=0, due_in=30)
    row = project_row(admin, pid)
    assert row['client_id'] == cid and row['client'] == 'Fictional First Client'
    assert admin.get(f'/api/projects/{pid}/page').json()['project']['client_name'] == 'Fictional First Client'

    # A second, different client can no longer be billed on the same project.
    import pytest
    with pytest.raises(AssertionError, match="client is Fictional First Client"):
        _invoice(admin, entity, other, pid, 'ONE-LINK-2', invoice_days_ago=0, due_in=30)


def test_a_billable_expense_follows_the_projects_client(admin):
    from .test_finance_expense import expense_data

    entity, pid, _ = _setup_with_chart(admin)
    cid, _ = books_client(admin, 'Fictional First Client')
    other, _ = books_client(admin, 'Zeta Independent Owners')
    _invoice(admin, entity, cid, pid, 'ONE-BILLABLE-1', invoice_days_ago=0, due_in=30)
    data = expense_data(admin, entity, project_id=pid, amount_paise=50_000, note='Fictional courier',
                        date=_day(0), request_key='fictional-billable-mismatch-1')
    data.update(billable=True, customer_id=other)
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_expense', 'data': data, 'evidence': 'Fictional'})
    assert r.status_code in (400, 422) and 'Fictional First Client' in r.text, r.text


# A3, A4, H1 --------------------------------------------------------------------------------------------------
def test_renaming_a_client_renames_it_on_every_screen(admin):
    entity, _, _ = _setup_with_chart(admin)
    pid = _new_project(admin, 'Fictional Rename Project', client='Kapoor Household Trust', company_id=entity, budget='')
    with SessionLocal() as db:
        cid = db.get(Project, pid).client_id
    assert cid is not None
    ok(admin, propose(admin, 'update_client', {'id': cid, 'name': 'Kapoor Renamed Trust', 'phone': '9876543210'})['ticket_id'])
    with SessionLocal() as db:
        project = db.get(Project, pid)
        assert (project.client, project.client_phone) == ('Kapoor Renamed Trust', '9876543210')
    assert project_row(admin, pid)['client'] == 'Kapoor Renamed Trust'
    assert next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)['client'] == 'Kapoor Renamed Trust'
    found = admin.get('/api/search?q=Renamed').json()['groups']['projects']
    assert [row['id'] for row in found] == [pid]


def test_typing_a_client_on_an_existing_project_links_a_contact(admin):
    entity, _, _ = _setup_with_chart(admin)
    cid, _ = books_client(admin, 'Fictional Typed Client')
    pid = _new_project(admin, 'Fictional Typed Project', company_id=entity, budget='')
    ok(admin, propose(admin, 'update_project', {'id': pid, 'client': 'Fictional Typed Client'})['ticket_id'])
    assert project_row(admin, pid)['client_id'] == cid
    pid2 = _new_project(admin, 'Fictional Typed Project Two', company_id=entity, budget='')
    ok(admin, propose(admin, 'update_project', {'id': pid2, 'client': 'Brand New Owners'})['ticket_id'])
    with SessionLocal() as db:
        party = db.get(Party, db.get(Project, pid2).client_id)
        assert party is not None and party.name == 'Brand New Owners' and party.kind == 'client'


# A8, I2 ------------------------------------------------------------------------------------------------------
def test_the_client_kinds_are_written_once():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / 'studioos'
    retyped = re.compile(r"'client',\s*'customer'|\bkind\s*[!=]=\s*'client'")
    found = [f'{path.name}:{n}' for path in root.glob('*.py') if path.name != 'project_links.py'
             for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1) if retyped.search(line)]
    assert not found, 'Import CLIENT_KINDS from project_links instead: ' + ', '.join(found)


# D1, D2 ------------------------------------------------------------------------------------------------------
def test_a_project_at_handover_and_closure_is_no_longer_active(admin):
    pid = _new_project(admin, 'Fictional Closing Project', budget='')
    before = admin.get('/api/summary').json()
    ok(admin, propose(admin, 'update_project', {'id': pid, 'stage': 'Handover and closure'})['ticket_id'])
    after = admin.get('/api/summary').json()
    assert after['total_projects'] == before['total_projects']
    assert after['projects'] == before['projects'] - 1


# C1 ----------------------------------------------------------------------------------------------------------
def test_books_pickers_list_projects_waiting_for_a_company():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    books = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js'
    script = ("const state = {user: {role: 'admin'}}; const document = {addEventListener() {}};"
              "const esc = v => String(v ?? ''); let render = () => {}; let switchView = () => {};\n"
              + books.read_text(encoding='utf-8') +
              "\nprocess.stdout.write(JSON.stringify(bkBillLineRow({accounts: [], projects: ["
              "{id: 1, name: 'Fictional With Company', company_id: 7}, {id: 2, name: 'Fictional No Company', company_id: null}]}, 7)));")
    html = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    assert '<option value="1">Fictional With Company</option>' in html
    assert 'Fictional No Company (no company yet)' in html and 'disabled' in html


# A6, E2 ------------------------------------------------------------------------------------------------------
def test_people_shows_the_client_and_the_suppliers_books_has_on_the_project(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cid, _ = books_client(admin, 'Fictional First Client')
    _invoice(admin, entity, cid, pid, 'ONE-PEOPLE-1', invoice_days_ago=0, due_in=30)
    bill(admin, entity, vid, pid, 'ONE-PEOPLE-BILL', 100_000)
    people = admin.get(f'/api/projects/{pid}/page').json()['data']['people']
    assert people['client'] == {'id': cid, 'name': 'Fictional First Client'}
    listed = [c['party_id'] for c in people['contacts']] + [s['id'] for s in people['books_suppliers']]
    assert listed.count(vid) == 1, people
    with SessionLocal() as db:
        other = Party(kind='vendor', name='Fictional Order Only Supplier')
        db.add(other); db.commit(); other_id = other.id
    save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': other_id, 'project_id': pid,
                                                    'po_number': 'ONE-PEOPLE-PO', 'amount_paise': 100_000}))
    people = admin.get(f'/api/projects/{pid}/page').json()['data']['people']
    listed = [c['party_id'] for c in people['contacts']] + [s['id'] for s in people['books_suppliers']]
    assert other_id in listed, people
    supplier_page = admin.get(f'/api/books/parties/{vid}').json()
    assert pid in [p['id'] for p in supplier_page['projects']]


# A7 ----------------------------------------------------------------------------------------------------------
def test_a_client_can_be_edited_from_books_and_projects_follow(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cid, _ = books_client(admin, 'Fictional Edit Client')
    _invoice(admin, entity, cid, pid, 'ONE-EDIT-1', invoice_days_ago=0, due_in=30)
    r = write(admin, 'post', f'/api/books/parties/{cid}/edit', {'name': 'Fictional Edited Client', 'phone': '9123456780'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{cid}').json()['party']['name'] == 'Fictional Edited Client'
    assert project_row(admin, pid)['client'] == 'Fictional Edited Client'
    nothing = write(admin, 'post', f'/api/books/parties/{cid}/edit', {'name': 'Fictional Edited Client'})
    assert nothing.status_code == 422
    supplier = write(admin, 'post', f'/api/books/parties/{vid}/edit', {'bank_ifsc': 'HDFC0001234'})
    assert supplier.status_code == 200, supplier.text
    ok(admin, supplier.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{vid}').json()['party']['bank_ifsc'] == 'HDFC0001234'


# H2 ----------------------------------------------------------------------------------------------------------
def test_portal_sign_ins_belong_to_the_projects_client(admin):
    from studioos.client_portal_models import ClientContact

    entity, pid, _ = _setup_with_chart(admin)
    early = write(admin, 'post', f'/api/portal/{pid}/contacts', {'name': 'Fictional Early Person', 'phone': '9000000001', 'email': ''})
    assert early.status_code == 200, early.text
    cid, _ = books_client(admin, 'Fictional Portal Client')
    _invoice(admin, entity, cid, pid, 'ONE-PORTAL-1', invoice_days_ago=0, due_in=30)
    late = write(admin, 'post', f'/api/portal/{pid}/contacts', {'name': 'Fictional Later Person', 'phone': '9000000002', 'email': ''})
    assert late.status_code == 200, late.text
    with SessionLocal() as db:
        links = dict(db.execute(select(ClientContact.name, ClientContact.party_id).where(ClientContact.project_id == pid)).all())
    assert links == {'Fictional Early Person': cid, 'Fictional Later Person': cid}
