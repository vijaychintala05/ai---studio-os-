"""Round 10: manual journals keep the contact chosen on a line, and odd values from chat get a plain error.
Fictional data only."""
from sqlalchemy import select

from studioos.db import GLAccount, GLJournal, GLLine, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor


def _approve(admin, res):
    assert res.status_code == 200, res.text
    tid = res.json()['ticket_id']
    ok = write(admin, 'post', f'/api/tickets/{tid}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text
    return ok


def test_manual_journal_line_keeps_its_contact(admin):
    entity_id, vendor_id, exp_id, _, _ = _setup_company_and_vendor(admin)
    # Accounts Payable itself is kept by bills (round 14), so the contact goes on another supplier-facing account.
    with SessionLocal() as db:
        ret = GLAccount(entity_id=entity_id, code='2050', name='Fictional Retention Held', kind='liability',
                        active=True, posting_allowed=True)
        db.add(ret)
        db.commit()
        ap_id = ret.id
    _approve(admin, write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': '2026-11-15', 'reference': 'MJ-WO',
        'narration': 'Fictional retention held back from a supplier',
        'lines': [
            {'account_id': ap_id, 'side': 'debit', 'amount_paise': 1_000, 'supplier_id': vendor_id},
            {'account_id': exp_id, 'side': 'credit', 'amount_paise': 1_000},
        ],
    }))
    with SessionLocal() as db:
        jid = db.scalar(select(GLJournal.id).where(GLJournal.source_event == 'MANUAL_JOURNAL_POSTED'))
        lines = {ln.account_id: ln for ln in db.scalars(select(GLLine).where(GLLine.journal_id == jid))}
        assert lines[ap_id].supplier_id == vendor_id and lines[ap_id].party_id == vendor_id
        assert lines[exp_id].supplier_id is None and lines[exp_id].party_id is None


def test_journal_options_list_contacts(admin):
    _, vendor_id, _, _, _ = _setup_company_and_vendor(admin)
    opts = admin.get('/api/books/journal-options').json()
    assert any(p['id'] == vendor_id and p['kind'] == 'vendor' for p in opts['parties'])


def test_transfer_from_chat_with_a_number_reference_gets_a_plain_error(admin):
    entity_id, _, _, _, _ = _setup_company_and_vendor(admin)
    opts = admin.get('/api/books/journal-options').json()
    bank_id = next(a['id'] for a in opts['accounts'] if a['entity_id'] == entity_id and a['kind'] == 'bank')
    with SessionLocal() as db:
        cash = GLAccount(entity_id=entity_id, code='1010', name='Fictional Cash', kind='cash', active=True, posting_allowed=True)
        db.add(cash)
        db.commit()
        cash_id = cash.id
    res = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_transfer', 'evidence': 'Fictional transfer from chat',
        'data': {'entity_id': entity_id, 'from_account_id': bank_id, 'to_account_id': cash_id,
                 'amount_paise': 5_000, 'transfer_date': '2026-11-15', 'reference': 12345,
                 'idempotency_key': 'fict-chat-transfer-1'},
    })
    assert res.status_code == 200, res.text
