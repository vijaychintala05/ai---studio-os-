"""Round 15: money and data checks in Books. Fictional data only."""
from datetime import timedelta

from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import GLAccount, Party, SessionLocal
from tests.conftest import write
from tests.test_books_five_features import _approve, _invoice, _loose_credit_note, _propose
from tests.test_undo_client_retainer import retainer  # noqa: F401  (pytest fixture)


# Invoice PDFs ---------------------------------------------------------------------------------------------------------

def _history(*rows):
    return {'rows': [{'counts': True, 'reversed': False, **r} for r in rows], 'reversed_count': 0}


def test_invoice_pdf_totals_count_applied_credit_notes_and_write_offs():
    """A ₹1,000 invoice settled by a ₹500 payment, a ₹300 credit note applied later and a ₹200 write-off printed only
    the payment under the total, so the rows read ₹500 against a balance due of nothing."""
    from studioos.pdf_designs import _settled
    hist = _history({'kind': 'payment', 'id': 1, 'date': '2026-11-20', 'amount_paise': 50_000},
                    {'kind': 'credit_applied', 'id': 2, 'date': '2026-11-21', 'amount_paise': 30_000},
                    {'kind': 'write_off', 'id': 3, 'date': '2026-11-22', 'amount_paise': 20_000})
    rows = dict(_settled(hist, 100_000, 0))
    assert rows == {'Payments recorded': '-500.00', 'Credit notes applied': '-300.00', 'Written off': '-200.00'}


def test_invoice_pdf_keeps_the_write_off_reason_and_account_off_the_clients_copy():
    """The client's copy listed the studio's own reason for the write-off and the bad-debt account by name."""
    from studioos.pdf_designs import _paid_rows
    hist = _history({'kind': 'write_off', 'id': 3, 'date': '2026-11-22', 'amount_paise': 20_000,
                     'reference': 'Fictional client stopped answering', 'account': 'Bad Debts',
                     'method': 'Bad debt written off'})
    (where, amount, reversed_), = _paid_rows(hist)
    assert 'Written off' in where and amount == '200.00' and not reversed_
    assert 'stopped answering' not in where and 'Bad Debts' not in where and 'Bad debt' not in where


# Applying a credit note to an invoice ---------------------------------------------------------------------------------

def test_a_credit_note_cannot_be_applied_on_a_future_date(admin, retainer):
    """Every other date in Books stops at today; applying a credit note took any date, so an invoice read paid early."""
    b = retainer
    inv = _invoice(admin, b)
    cn = _loose_credit_note(admin, b)
    tomorrow = (local_today() + timedelta(days=1)).isoformat()
    r = _propose(admin, 'sales_apply_credit_note', {'credit_note_id': cn, 'invoice_id': inv, 'amount_paise': 10_000,
                                                    'allocation_date': tomorrow, 'idempotency_key': 'fict-cn-future'})
    assert r.status_code == 422 and 'future' in r.text, r.text


def test_a_credit_note_in_another_receivable_account_cannot_be_applied(admin, retainer):
    """Applying posts no ledger entry, so a note in another receivable account left that account ₹100 in credit and
    the invoice's account ₹100 owed, while the invoice read paid."""
    b = retainer
    with SessionLocal() as db:
        other = GLAccount(entity_id=b['entity_id'], code='1150', name='Fictional Other Debtors', kind='asset',
                          active=True, posting_allowed=True)
        db.add(other)
        db.commit()
        other_id = other.id
    inv = _invoice(admin, b)
    cn = _loose_credit_note(admin, {**b, 'ar_id': other_id}, number='FICT-CN-OTHER')
    r = _propose(admin, 'sales_apply_credit_note', {'credit_note_id': cn, 'invoice_id': inv, 'amount_paise': 10_000,
                                                    'allocation_date': '2026-11-17', 'idempotency_key': 'fict-cn-other'})
    assert r.status_code == 422 and 'Fictional Other Debtors' in r.text, r.text
    # A note in the invoice's own account still applies.
    same = _loose_credit_note(admin, b, number='FICT-CN-SAME')
    _approve(admin, _propose(admin, 'sales_apply_credit_note', {
        'credit_note_id': same, 'invoice_id': inv, 'amount_paise': 10_000, 'allocation_date': '2026-11-17',
        'idempotency_key': 'fict-cn-same'}))


# Contacts: GSTIN, state code and PAN -----------------------------------------------------------------------------------

GSTIN = '29ABCDE1234F1Z5'


def _vendor(admin, **data):
    return write(admin, 'post', '/api/tickets/proposals', {
        'kind': 'create_vendor', 'data': {'name': 'Fictional Stone Works', 'gst_treatment': 'registered_regular',
                                          'gstin': GSTIN, **data},
        'evidence': 'Fictional supplier'})


def test_a_contacts_gstin_must_agree_with_its_state_code_and_pan(admin):
    """A Karnataka GSTIN could be saved with Maharashtra's state code, or with someone else's PAN, so GST and TDS
    worked from the wrong state or PAN."""
    wrong_state = _vendor(admin, state_code='27')
    assert wrong_state.status_code == 422 and 'state code must be 29' in wrong_state.text, wrong_state.text
    wrong_pan = _vendor(admin, pan='ZZZZZ9999Z')
    assert wrong_pan.status_code == 422 and 'ABCDE1234F' in wrong_pan.text, wrong_pan.text


def test_a_contacts_pan_is_read_from_its_gstin(admin):
    """Only the GSTIN was entered, so the TDS register said the supplier had no PAN though the GSTIN holds it."""
    from studioos.tax_engine import _party_pan
    r = _vendor(admin)
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert ok.status_code == 200, ok.text
    with SessionLocal() as db:
        party = db.scalar(select(Party).where(Party.name == 'Fictional Stone Works'))
        assert party.pan == 'ABCDE1234F' and party.state_code == '29'
        party_id = party.id
    # Older contacts with only a GSTIN show their PAN in the TDS register too.
    assert _party_pan(Party(kind='vendor', name='Fictional Old Supplier', gstin=GSTIN, pan='')) == 'ABCDE1234F'
    # Editing just the state code to another state is refused.
    edit = write(admin, 'post', f'/api/books/parties/{party_id}/edit',
                 {'state_code': '27', 'request_key': 'fict-edit-state-1234'})
    assert edit.status_code in (400, 422) and 'state code must be 29' in edit.text, edit.text
