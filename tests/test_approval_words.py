"""What an approval says it is about: names, dates and sums in words, never stored codes. Fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from studioos import approval_facts, bank_feed, budget_tools
from studioos.db import (ApprovalTicketItem, FinanceExpense, GLAccount, SessionLocal, Task, User)
from tests.conftest import approved_form, write
from tests.test_finance_expense import expense_data
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_v098_universal_accounting import finance_setup, propose, save

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
CODES = re.compile(r'\b[a-z]+_[a-z_]+\b|\b\d{4}-\d{2}-\d{2}\b|\bNone\b|\bTrue\b|\bFalse\b')


def said(db, kind, data, **more):
    item = SimpleNamespace(id=0, item_type=kind, after_data=data, before_data=None, status='pending', ticket_id=0, **more)
    lines = approval_facts.facts(db, item)
    for line in lines:
        assert not CODES.search(f'{line["label"]} {line["value"]}'), (kind, line)
    return {line['label']: line['value'] for line in lines}


def test_leave_says_who_how_long_and_who_else_is_away(admin):
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.username == 'admin'))
        words = said(db, 'people_leave_request', {'user_id': owner.id, 'from_date': '2026-12-28', 'to_date': '2026-12-29', 'leave_type': 'Casual', 'reason': 'Family'})
    assert words['Working days'] == '2 days' and words['Also away then'] == 'Nobody'
    assert '28 Dec 2026' in words.values()


def test_opening_balances_name_each_account_and_add_up(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        accounts = db.scalars(select(GLAccount).where(GLAccount.entity_id == entity_id).order_by(GLAccount.id).limit(2)).all()
        rows = [{'account_id': accounts[0].id, 'signed_paise': 500_000}, {'account_id': accounts[1].id, 'signed_paise': -300_000}]
        words = dict(approval_facts._opening(db, None, {'balances': rows}))
        assert words['Total'] == '₹5,000 debit, ₹3,000 credit' and '₹2,000' in words['Difference']
        assert any(v == '₹5,000 debit' for v in words.values())
        rows[1]['signed_paise'] = -500_000
        assert dict(approval_facts._opening(db, None, {'balances': rows}))['Total'] == '₹5,000 on each side'


def test_a_bill_with_tds_says_what_was_billed_and_what_is_paid(admin):
    item = SimpleNamespace(item_type='finance_direct_bill', after_data={'lines': [{'amount_paise': 1_000_000, 'tax_rate_bps': 1800}], 'tds_paise': 10_000, 'amount_paise': 1_170_000})
    words = dict(approval_facts._bill_sums(None, item, item.after_data))
    assert (words['Bill total'], words['TDS you hold back'], words['To pay the supplier']) == ('₹11,800', '₹100', '₹11,700')


def test_a_yearly_budget_reads_as_one_request():
    def month(ym):
        return SimpleNamespace(item_type='finance_account_budget', after_data={'account_id': 5, 'year_month': ym, 'fiscal_year': '2026-27', 'budget_paise': 100_000})
    items = [month(ym) for ym in budget_tools.fy_months(2026)]
    line = approval_facts.year_budget(None, items, [{'label': 'Account', 'value': 'Office rent'}])
    assert line == 'Yearly budget · Office rent · 2026-27 · ₹12,000 for 12 months'
    assert approval_facts.year_budget(None, items[:1], []) is None


def test_saved_year_budgets_come_back_to_the_form(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        account = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.kind == 'expense'))
    r = write(admin, 'post', '/api/books/account-budgets/year', {'entity_id': entity_id, 'account_id': account, 'start_year': 2026, 'annual_paise': 1_200_000})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    saved = admin.get(f'/api/books/account-budgets/year?entity_id={entity_id}&start_year=2026')
    assert saved.status_code == 200 and '1200000' in saved.text.replace(' ', '')
    with SessionLocal() as db:
        bank = GLAccount(entity_id=entity_id, code='FBANK', name='Fictional Bank', kind='bank', active=True, posting_allowed=True)
        db.add(bank); db.commit()
        body = {'entity_id': entity_id, 'account_id': bank.id, 'start_year': 2026, 'annual_paise': 1_200_000}
    refused = write(admin, 'post', '/api/books/account-budgets/year', body)
    assert refused.status_code == 422 and 'income or spending' in refused.text


def test_two_entries_of_one_kind_can_be_told_apart(admin):
    company = finance_setup(admin)
    for n, note in enumerate(('Fictional tiles', 'Fictional paint')):
        save(admin, propose(admin, 'finance_expense', expense_data(admin, company, note=note, amount_paise=12_300 + n, request_key=f'fictional-expense-{n}-0000')))
    with SessionLocal() as db:
        journals = list(db.scalars(select(FinanceExpense.journal_id).order_by(FinanceExpense.id)))
        words = bank_feed.entry_details(db, journals)
        assert 'Fictional tiles' in words[journals[0]] and 'Fictional paint' in words[journals[1]]
        assert bank_feed.entry_details(db, [None, 999_999]) == {}


def test_an_approval_on_the_review_screen_uses_the_same_words(admin):
    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional House', 'budget': '100000'}).status_code == 200
    with SessionLocal() as db:
        item = db.scalar(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id.desc()))
        headline = approval_facts.headline(db, item, approval_facts.facts(db, item))
        assert 'Fictional House' in headline and not CODES.search(headline)
        assert db.scalar(select(Task.id)) is None


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_a_quote_line_keeps_its_unit_in_words():
    sales = (STATIC / 'sales.js').read_text(encoding='utf-8')

    def part(start, end):
        at = sales.index(start)
        return sales[at:sales.index(end, at) + len(end)]
    script = part('function salesUnitOf(', '\n}\n') + part('const salesWithUnit', '\n') + """
const said = salesWithUnit('Fictional wardrobe', 'sq ft');
console.log(JSON.stringify([said, salesUnitOf(said), salesUnitOf('Fictional wardrobe'), salesUnitOf(said + ' (30% stage)')]));
"""
    got = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert got.returncode == 0, got.stderr
    line, unit, none, stage = json.loads(got.stdout)
    assert line == 'Fictional wardrobe, per sq ft' and unit == ['Fictional wardrobe', 'sq ft'] and none == ['Fictional wardrobe', '']
    assert stage == ['Fictional wardrobe (30% stage)', 'sq ft']
