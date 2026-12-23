"""Typed payment totals follow the approved supplier, even after contact rename."""
from sqlalchemy import select

from studioos.db import FinanceTextEntry, GLPostingRecipe, Party, SessionLocal
from .conftest import approved_form, write
from .test_v0914_chart_of_accounts import CEMENT, approve, books, chat, lines_of
from .test_v098_universal_accounting import propose, save

OLD = 'Fictional Redwood Suppliers'
NEW = 'Fictional Redwood Materials'


def test_approved_typed_payment_follows_supplier_id_not_reused_name(admin):
    _, _ = books(admin)
    assert approve(admin, chat(admin, CEMENT.replace('Sri Ram Traders', OLD))).is_success
    assert approve(admin, chat(admin, f'Paid 24,780 to {OLD} by bank transfer today for Fictional Project A')).is_success
    with SessionLocal() as db:
        supplier = db.scalar(select(Party).where(Party.name == OLD))
        sid = supplier.id
        payment = db.scalar(select(FinanceTextEntry).join(GLPostingRecipe, GLPostingRecipe.id == FinanceTextEntry.recipe_id).where(
            GLPostingRecipe.key == 'vendor_payment'))
        assert (payment.party_id, payment.total_paise) == (sid, 2478000)
        assert ('ICICI Current - Fictional', 'credit', 2478000) in lines_of(payment.journal_id)
        eid = payment.id
    q = lambda name: chat(admin, f'How much did we pay {name}?')['reply']
    assert q(OLD).startswith(f'₹24,780 paid to {OLD}')
    change = write(admin, 'post', f'/api/books/parties/{sid}/edit', {'name': NEW})
    assert change.is_success, change.text
    assert q(OLD).startswith(f'₹24,780 paid to {OLD}')
    save(admin, change.json())
    assert q(NEW).startswith(f'₹24,780 paid to {NEW}')
    assert chat(admin, f'How much did we pay {NEW} for Fictional Project A today?')['reply'].startswith(f'₹24,780 paid to {NEW}')
    assert chat(admin, f'How much did we pay {NEW} yesterday?')['reply'].startswith(f'No saved payment to {NEW}')
    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Garden B'}).is_success
    assert chat(admin, f'How much did we pay {NEW} for Fictional Garden B today?')['reply'].startswith(f'No saved payment to {NEW}')
    other = write(admin, 'post', '/api/books/vendors', {'name': OLD, 'gst_treatment': 'unregistered'})
    assert other.is_success, other.text
    new_id = save(admin, other.json())['id']
    assert new_id != sid
    assert q(OLD).startswith(f'No saved payment to {OLD}')
    assert q(NEW).startswith(f'₹24,780 paid to {NEW}')
    reversal = propose(admin, 'finance_reverse_text_entry', {'entry_id': eid, 'reason': 'Fictional incorrect payment'})
    assert q(NEW).startswith(f'₹24,780 paid to {NEW}')
    save(admin, reversal)
    assert q(NEW).startswith(f'No saved payment to {NEW}')


def test_legacy_payment_needs_an_unambiguous_approved_link():
    from studioos.cost_question import _typed_payment_owner

    assert _typed_payment_owner(7, set()) == 7
    assert _typed_payment_owner(7, {8}) == 7
    assert _typed_payment_owner(None, {7}) == 7
    assert _typed_payment_owner(None, {7, 8}) is None
    assert _typed_payment_owner(None, set()) is None


def test_unresolved_historical_link_is_reported_not_guessed(admin, monkeypatch):
    from studioos import cost_question

    books(admin)
    assert approve(admin, chat(admin, CEMENT.replace('Sri Ram Traders', OLD))).is_success
    assert approve(admin, chat(admin, f'Paid 24,780 to {OLD} by bank transfer')).is_success
    # Simulate the resolver finding no confirmed identity for a historical payment,
    # without rewriting an approved record or its immutable ledger lines.
    monkeypatch.setattr(cost_question, '_typed_payment_owner', lambda party, links: None)
    reply = chat(admin, f'How much did we pay {OLD}?')['reply']
    assert reply.startswith(f'No confirmed payment to {OLD}')
    assert 'no confirmed supplier link' in reply and '₹24,780' not in reply
