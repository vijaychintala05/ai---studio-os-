"""Tests for progressive project creation, no-budget expense reminders, invoice-derived budgets, and invoice-only payments."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import GLAccount, ProjectBudgetRevision, SessionLocal
from .books_fixtures import draft_project_expense
from .conftest import write
from .test_m3_invoices import _setup_sales_accounts
from .test_v098_universal_accounting import finance_setup, save


def _approve(admin, ticket_id: int):
    r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text
    return r.json()


def test_progressive_project_creation_no_budget_reminder_and_invoice_derived_budget(admin):
    entity_id = finance_setup(admin)
    sa = _setup_sales_accounts(entity_id)

    # 1. Create a project with ONLY its name + optional client (no budget, no dates, no manager).
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Sharma Residence', 'client_id': sa['client_id']})
    assert pr.status_code == 200, pr.text
    _approve(admin, pr.json()['ticket_id'])

    proj = next(p for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Sharma Residence')
    assert proj['stage'] == 'Enquiry'
    assert proj['budget_undecided'] is True
    assert proj['approved_budget_paise'] is None
    assert proj['project_code'].startswith('PRJ-')
    assert proj['cost_centre'].startswith('CC-PRJ-')

    # Project workspace shows Pending project setup items.
    page = admin.get(f'/api/projects/{proj["id"]}/page').json()
    pending_keys = {item['key'] for item in page['project']['pending_setup']}
    assert {'manager', 'service_type', 'contract', 'budget', 'end_date'} <= pending_keys

    # 2. Log an expense (₹42,500) before any budget is set -> succeeds AND returns no-budget reminder!
    exp = draft_project_expense(admin, proj['id'], 4250000, note='Fictional site measurement expense')
    assert exp.status_code == 200, exp.text
    exp_body = exp.json()
    assert 'budget_reminder' in exp_body
    assert 'no approved budget' in exp_body['budget_reminder'].lower()
    # Ticket item also carries the advisory flag.
    ticket = admin.get(f'/api/tickets/{exp_body["ticket_id"]}').json()
    assert any('no approved budget' in f.lower() for f in ticket['items'][0]['flags'])
    save(admin, exp_body)

    # Budget register does NOT falsely flag an undecided-budget project as Over budget!
    b0 = next(b for b in admin.get('/api/budgets').json() if b['id'] == proj['id'])
    assert b0['budget_undecided'] is True
    assert b0['over_budget'] is False
    assert b0['remaining_paise'] is None
    assert b0['known_costs_paise'] == 4250000

    # 3. Create and approve a Client Sales Invoice (₹10,00,000 pre-tax) for this project.
    inv_res = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id,
        'client_id': sa['client_id'],
        'project_id': proj['id'],
        'invoice_number': 'INV-FICT-001',
        'invoice_date': '2026-12-02',
        'due_date': '2026-12-17',
        'place_of_supply': 'Karnataka (29)',
        'supply_type': 'intra',
        'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'],
        'rounding_account_id': sa['rnd_id'],
        'lines': [{
            'income_account_id': sa['rev_id'],
            'description': 'Design and turnkey phase 1',
            'sac_hsn': '998391',
            'quantity': 1,
            'rate_paise': 100000000,   # ₹10,00,000
            'tax_rate_bps': 1800,
        }],
    })
    assert inv_res.status_code == 200, inv_res.text
    _approve(admin, inv_res.json()['ticket_id'])

    # Verify eligible invoice appears in budget-options.
    bopts = admin.get(f'/api/projects/{proj["id"]}/budget-options').json()
    assert len(bopts['eligible_invoices']) == 1
    invoice_id = bopts['eligible_invoices'][0]['id']

    # 4. Derive the project budget from the approved invoice with 20% target margin -> ₹8,00,000.
    der = write(admin, 'post', f'/api/projects/{proj["id"]}/budget-from-invoice', {
        'invoice_id': invoice_id,
        'basis': 'after_target_margin',
        'margin_bps': 2000,
        'reason': 'Initial execution budget from INV-FICT-001',
    })
    assert der.status_code == 200, der.text
    _approve(admin, der.json()['ticket_id'])

    # Previously incurred ₹42,500 is automatically included in budget utilisation!
    b1 = next(b for b in admin.get('/api/budgets').json() if b['id'] == proj['id'])
    assert b1['budget_undecided'] is False
    assert b1['approved_budget_paise'] == 80000000
    assert b1['known_costs_paise'] == 4250000
    assert b1['remaining_paise'] == 75750000
    assert b1['over_budget'] is False
    assert b1['utilisation_pct'] == 5.3

    # Append-only revision record exists.
    with SessionLocal() as db:
        revs = db.scalars(select(ProjectBudgetRevision).where(ProjectBudgetRevision.project_id == proj['id'])).all()
        assert len(revs) == 1
        assert revs[0].source_invoice_id == invoice_id
        assert revs[0].previous_budget_paise is None
        assert revs[0].new_budget_paise == 80000000


def test_project_controls_and_invoice_only_payments(admin):
    entity_id = finance_setup(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_acc = db.scalar(select(GLAccount).where(
            GLAccount.entity_id == entity_id, GLAccount.kind == 'asset', GLAccount.posting_allowed.is_(True),
        ))
        bank_account_id = bank_acc.id
        adv_liab = GLAccount(entity_id=entity_id, code='2200', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(adv_liab)
        db.commit()
        adv_liab_id = adv_liab.id

    # Owner enables strict invoice-only payments via Settings approval ticket.
    ctl = write(admin, 'post', '/api/projects/controls', {
        'payments_require_invoice': True,
        'default_margin_bps': 2500,
    })
    assert ctl.status_code == 200, ctl.text
    _approve(admin, ctl.json()['ticket_id'])

    got = admin.get('/api/projects/controls').json()['controls']
    assert got['payments_require_invoice'] is True
    assert got['default_margin_bps'] == 2500

    # Unlinked client advance without an invoice is refused!
    adv = write(admin, 'post', '/api/sales/advances', {
        'entity_id': entity_id,
        'client_id': sa['client_id'],
        'deposit_account_id': bank_account_id,
        'advance_account_id': adv_liab_id,
        'amount_paise': 5000000,
        'receipt_date': '2026-12-02',
        'payment_mode': 'bank_transfer',
        'reference': 'ADV-FICT-001',
    })
    assert adv.status_code in (400, 422), adv.text
    assert 'invoice' in adv.text.lower()
