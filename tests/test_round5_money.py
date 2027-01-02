"""Problems 341 to 348 on forms: scope prices, stock to site, held-back money, typed amounts, TDS, bank lines and discounts.
Fictional data only."""
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from studioos.db import GLAccount, SessionLocal

from .conftest import write
from .gk_harness import needs_node, run
from .test_m2_bill_form import _setup_company_and_vendor
from .test_quote_invoiced_once import _accepted_quote
from .test_retention import _post
from .test_stock_orders import STOCK, held, order, receive, stock        # noqa: F401 (order is a fixture)
from .test_v098_universal_accounting import propose, save

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _bank(entity):
    with SessionLocal() as db:
        return db.query(GLAccount.id).filter_by(entity_id=entity, kind='bank').first()[0]


def test_an_issue_that_names_no_item_comes_off_the_only_item_in_stock(admin, order):
    save(admin, receive(admin, order, 'ply', 20, 180_000, 'DN-1'))
    save(admin, propose(admin, 'finance_material_issue', {'po_id': order['po'], 'quantity': 13, 'issue_reference': 'IS-1', 'idempotency_key': 'k-IS-1'}))
    assert held(admin, order)['ply'] == (20, 7, 7 * 180_000)
    hand = admin.get(f"{STOCK}/{order['ent']}").json()['in_hand']
    assert [(i['item'], i['quantity'], i['value_paise']) for i in hand] == [('Fictional ply', 7, 7 * 180_000)]
    issue = stock(admin, order['po'])['issues'][0]['id']
    undo = admin.get(f"/api/tickets/{propose(admin, 'finance_reverse_bill', {'issue_id': issue, 'reason': 'Fictional wrong slip'})['ticket_id']}").json()
    assert {f['label']: f['value'] for f in undo['items'][0]['facts']}['Material'] == 'Fictional ply'
    write(admin, 'post', f"/api/tickets/{undo['id']}/withdraw")
    # goods that come later do not change what that issue took
    save(admin, receive(admin, order, 'hinges', 50, 9_000, 'DN-2'))
    assert held(admin, order) == {'ply': (20, 7, 7 * 180_000), 'hinges': (50, 50, 450_000)}
    assert all(i['po_line_id'] for i in stock(admin, order['po'])['items'])


def test_bills_due_leaves_held_back_money_out_of_what_to_pay(admin):
    entity, vid, exp, _, project = _setup_company_and_vendor(admin)
    day = date.today().isoformat()
    _post(admin, '/api/books/bills', {'entity_id': entity, 'supplier_id': vid, 'invoice_number': 'FICT-HELD', 'bill_date': day, 'due_date': day,
                                      'payment_terms_days': 0, 'amount_paise': 30000, 'retention_paise': 4000, 'retention_due_date': '2099-06-30',
                                      'lines': [{'account_id': exp, 'project_id': project, 'description': 'Fictional carpenter', 'amount_paise': 30000}]})
    due = admin.get('/api/books/bills-due').json()
    row = next(r for group in ('overdue', 'due_this_week', 'due_later') for r in due[group])
    assert (row['owed_paise'], row['held_paise'], row['held_until'], row['pay_now_paise']) == (30000, 4000, '2099-06-30', 26000)
    one = admin.get(f"/api/books/bills/{row['bill_id']}/payment-history").json()
    assert (one['due_now_paise'], one['held_paise'], one['held_until']) == (26000, 4000, '2099-06-30')
    _post(admin, '/api/books/pay-selected', {'entity_id': entity, 'paid_through_id': _bank(entity), 'payment_date': day, 'payment_reference': 'FICT-PAY',
                                            'items': [{'kind': 'direct_bill', 'bill_id': row['bill_id'], 'amount_paise': 26000}]})
    later = admin.get('/api/books/bills-due').json()
    assert later['overdue'] == [] and later['due_this_week'] == []
    assert (later['due_later'][0]['due_date'], later['due_later'][0]['pay_now_paise']) == ('2099-06-30', 0)


def test_invoice_payment_form_finds_the_tds_account_itself(admin):
    entity, invoice = _accepted_quote(admin)
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': entity, 'standard': 'india_interiors'}))
    _post(admin, '/api/sales/invoices', invoice('FICT-TDS-1'))
    inv = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]
    _post(admin, '/api/sales/receipts', {'invoice_id': inv['id'], 'deposit_account_id': _bank(entity), 'amount_paise': inv['owed_paise'] - 500,
                                        'tds_paise': 500, 'receipt_date': inv['invoice_date'], 'reference': 'FICT-TDS'})
    assert admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['owed_paise'] == 0


def test_percent_words_keep_whole_tens():
    from studioos.approval_facts import percent
    assert [percent(n) for n in (1000, 2000, 10000, 250, 125, 500, 0)] == ['10%', '20%', '100%', '2.5%', '1.25%', '5%', '0%']


def test_an_imported_line_with_an_unquoted_comma_is_refused_not_misread():
    from studioos.expense_tools import parse_csv
    assert parse_csv('date,amount,note\n2027-01-02,"1,250",Tea')[0]['amount_paise'] == 1_250_00
    with pytest.raises(ValueError, match='inside quotes'):
        parse_csv('date,amount,note\n2027-01-02,1,250,Tea and water')


@pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')
def test_several_expenses_read_amounts_with_commas():
    source = (STATIC / 'books_more.js').read_text(encoding='utf-8')
    code = ''.join(re.search(rf'^function {name}\(.*?^}}', source, re.S | re.M)[0] + '\n' for name in ('bmExpenseLine', 'bmPaise'))
    lines = ['2027-01-02, 1,250, Tea and water', '2027-01-02,1,25,000.50,Ply, two kinds', '2027-01-02, 500, 250 ml paint', '2027-01-02, ₹90', '2027-01-02, tea', '02/01/2027, 90, tea']
    code += re.search(r'^function typedDayIso\(.*?^}', (STATIC / 'format.js').read_text(encoding='utf-8'), re.S | re.M)[0] + '\n'
    out = subprocess.run(['node', '-e', code + f'console.log(JSON.stringify({json.dumps(lines)}.map(bmExpenseLine)))'], capture_output=True, text=True, check=True)
    assert [x and (x['amount_paise'], x['note']) for x in json.loads(out.stdout)] == [
        (1_250_00, 'Tea and water'), (1_25_000_50, 'Ply, two kinds'), (500_00, '250 ml paint'), (90_00, ''), None, (90_00, 'tea')]


def test_two_bills_paid_together_match_one_bank_line(admin):
    from studioos.bank_feed import together_matches
    entity, vid, exp, _, project = _setup_company_and_vendor(admin)
    day = date.today().isoformat()
    for number, paise in (('FICT-T1', 30000), ('FICT-T2', 12345)):
        _post(admin, '/api/books/bills', {'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'bill_date': day, 'due_date': day,
                                          'payment_terms_days': 0, 'amount_paise': paise,
                                          'lines': [{'account_id': exp, 'project_id': project, 'description': 'Fictional work', 'amount_paise': paise}]})
    due = admin.get('/api/books/bills-due').json()
    rows = [r for group in ('overdue', 'due_this_week', 'due_later') for r in due[group]]
    _post(admin, '/api/books/pay-selected', {'entity_id': entity, 'paid_through_id': _bank(entity), 'payment_date': day, 'payment_reference': 'FICT-BOTH',
                                            'items': [{'kind': 'direct_bill', 'bill_id': r['bill_id'], 'amount_paise': r['owed_paise']} for r in rows]})
    from studioos.db import ApprovalTicket, Document, FinanceBankStatementLine, RegisteredBank
    with SessionLocal() as db:
        bank = db.query(RegisteredBank.id).filter_by(entity_id=entity).first()[0]
        proof = Document(name='fictional-statement.csv', relative_path='fictional-statement.csv')
        db.add(proof)
        db.flush()
        db.add(FinanceBankStatementLine(bank_id=bank, signed_amount_paise=-42345, booking_date=day, statement_reference='FICT-UTR',
                                        evidence_document_id=proof.id, evidence_sha256='0' * 64, ticket_id=db.query(ApprovalTicket.id).first()[0]))
        db.commit()
    feed = admin.get(f'/api/books/bank-feed/{bank}').json()
    line = feed['uncategorised'][0]
    assert line['match_suggestions'] == [] and len(line['together']) == 1
    found = line['together'][0]
    assert found['why'] == 'request' and len(found['journal_ids']) == 2
    _post(admin, '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': [{'statement_line_id': line['id'], 'journal_ids': found['journal_ids']}]})
    assert admin.get(f'/api/books/bank-feed/{bank}').json()['uncategorised'] == []
    # money the other way, or a sum that is not exact, is never offered
    entry = {'posted_date': day, 'memo': '', 'details': '', 'ticket_id': 1}
    both = [{**entry, 'journal_id': 1, 'signed_amount_paise': -100}, {**entry, 'journal_id': 2, 'signed_amount_paise': -200}]
    assert together_matches(300, date.today(), both, {}) == [] and together_matches(-301, date.today(), both, {}) == []


def test_a_new_scope_price_changes_the_contract_by_the_difference(admin):
    from studioos.db import Project, Task
    from studioos.project_delivery import scope_added
    from .test_v098_universal_accounting import project
    pid = project(admin)
    with SessionLocal() as db:
        db.get(Project, pid).contract_value_paise = 10_00_000_00
        task = Task(title='Fictional loft', project_id=pid, task_type='scope_change', status='todo')
        db.add(task)
        db.commit()
        tid = task.id

    def price(delta, revision):
        with SessionLocal() as db:
            base = db.get(Project, pid).contract_value_paise
        r = write(admin, 'post', '/api/work/propose', {'kind': 'work_variation', 'data': {'project_id': pid, 'task_id': tid, 'revision': revision,
                                                                                       'delta_paise': delta, 'cost_paise': 0, 'base_paise': base}})
        assert r.status_code == 200, r.text
        facts = {f['label']: f['value'] for f in admin.get(f'/api/tickets/{r.json()["ticket_id"]}').json()['items'][0]['facts']}
        assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': []}).status_code == 200
        return base, facts

    def into_contract(value, version):
        r = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'data': {'id': pid, 'contract_value_paise': value},
                                                          'evidence': f'Scope change #{tid} price {version}: Fictional loft'})
        assert r.status_code == 200, r.text
        assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': []}).status_code == 200

    base, facts = price(10_000_00, 0)
    assert facts['Contract value with this price'] == '₹10,00,000 → ₹10,10,000'
    into_contract(base + 10_000_00, 1)
    with SessionLocal() as db:
        assert scope_added(db, pid) == {tid: 10_000_00}
    _, facts = price(12_000_00, 1)
    assert facts['Contract value with this price'] == '₹10,10,000 → ₹10,12,000' and facts['Already in the contract for this change'] == '₹10,000'
    money = admin.get(f'/api/projects/{pid}/page').json()['data']['money']
    assert money['scope_added'] == {str(tid): 10_000_00}


@needs_node
def test_a_contract_value_that_was_added_twice_can_be_put_right():
    """Before 0.40.0 the second price of a change was added whole. The card then said Added, and nothing offered the right figure."""
    run(['project_delivery.js'], '''
      globalThis.ppRs = n => 'Rs ' + n / 100;
      deliveryForm = acceptancePanel = () => '';
      deliveryWriteAllowed = () => true;
      const card = (contract, added) => deliveryVariation({project: {contract_value_paise: contract}, data: {tasks: {released: {}}, money: {
        variations: [{task_id: 7, version: 2, delta_paise: 1200000, cost_paise: 0}, {task_id: 7, version: 1, delta_paise: 1000000, cost_paise: 0}],
        scope_in_contract: {'7:1': 'added', '7:2': 'added'}, scope_added: {7: added}}}}, {id: 7});
      const twice = card(102200000, 2200000);
      assert.match(twice, /Check the contract value/);
      assert.match(twice, /added Rs 22000 .* its price is Rs 12000/);
      assert.match(twice, /from Rs 1022000 to <strong>Rs 1012000</);
      assert.match(twice, /data-scope-contract="7">Update the contract value/);
      const right = card(101200000, 1200000);
      assert.match(right, /Added to the contract value/);
      assert.doesNotMatch(right, /data-scope-contract/);
    ''')
