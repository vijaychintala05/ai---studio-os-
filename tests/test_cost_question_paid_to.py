"""Supplier payment questions include paid typed expenses, not drafts or reversals."""
from datetime import timedelta

from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import FinanceTextEntry, Party, SessionLocal
from .conftest import approved_form, write
from .test_chat_everyday_money import spend
from .test_chat_quick_form import save
from .test_v0914_chart_of_accounts import CEMENT, approve, books, chat, lines_of
from .test_v098_universal_accounting import propose, save as universal_save

SUPPLIER = 'ABC Fictional Suppliers'


def typed_draft(admin, project, amount, thing, day, supplier=SUPPLIER):
    reply = chat(admin, f'spent {amount} cash on {thing} on {day} for {project}')
    item = next(i for i in reply['preview']['items'] if i['item_type'] == 'finance_text_entry')
    r = write(admin, 'patch', f'/api/tickets/items/{item["id"]}', {
        'after': {**item['after'], 'slots': {**item['after']['slots'], 'from_party': supplier}}, 'note': ''})
    assert r.status_code == 200, r.text
    return reply


def test_supplier_paid_question_counts_typed_expenses_on_the_correct_day_and_project(admin):
    pid, _ = books(admin)
    today = local_today()
    old = (today - timedelta(days=1)).isoformat()
    spend(admin, pid, 'Fictional timber', 120000, day=today.isoformat())
    q = f'How much did we pay {SUPPLIER}?'
    assert chat(admin, q)['reply'].startswith(f'₹1,200 paid to {SUPPLIER}')
    pending = typed_draft(admin, 'Fictional Project A', 5000, 'cement', today.isoformat())
    assert chat(admin, q)['reply'].startswith(f'₹1,200 paid to {SUPPLIER}')
    save(admin, pending)
    with SessionLocal() as db:
        entry = db.scalars(select(FinanceTextEntry)).one()
        supplier = db.scalar(select(Party).where(Party.name == SUPPLIER))
        assert entry.party_id == supplier.id and ('Cash in Hand', 'credit', 500000) in lines_of(entry.journal_id)
        eid = entry.id
    assert chat(admin, q)['reply'].startswith(f'₹6,200 paid to {SUPPLIER}')
    other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Garden B'})
    assert other.is_success
    save(admin, typed_draft(admin, 'Fictional Garden B', 3500, 'sand', old))
    assert chat(admin, q)['reply'].startswith(f'₹9,700 paid to {SUPPLIER}')
    assert chat(admin, f'How much did we pay {SUPPLIER} for Fictional Project A today?')['reply'].startswith(f'₹6,200 paid to {SUPPLIER}')
    assert chat(admin, f'How much did we pay {SUPPLIER} for Fictional Garden B yesterday?')['reply'].startswith(f'₹3,500 paid to {SUPPLIER}')
    assert chat(admin, f'How much did we pay {SUPPLIER} yesterday?')['reply'].startswith(f'₹3,500 paid to {SUPPLIER}')
    reverse = propose(admin, 'finance_reverse_text_entry', {'entry_id': eid, 'reason': 'Fictional expense entered in error'})
    assert chat(admin, q)['reply'].startswith(f'₹9,700 paid to {SUPPLIER}')
    universal_save(admin, reverse)
    assert chat(admin, q)['reply'].startswith(f'₹4,700 paid to {SUPPLIER}')
    assert chat(admin, f'How much did we pay {SUPPLIER} for Fictional Project A today?')['reply'].startswith(f'₹1,200 paid to {SUPPLIER}')

def test_typed_vendor_payment_is_not_counted_a_second_time_as_expense(admin):
    books(admin)
    assert approve(admin, chat(admin, CEMENT)).is_success
    pay = chat(admin, 'Paid 24,780 to Sri Ram Traders by bank transfer')
    assert approve(admin, pay).is_success
    q = 'How much did we pay Sri Ram Traders?'
    assert chat(admin, q)['reply'].startswith('₹24,780 paid to Sri Ram Traders')
    save(admin, typed_draft(admin, 'Fictional Project A', 5000, 'sand', local_today().isoformat(), 'Sri Ram Traders'))
    answer = chat(admin, q)['reply']
    assert answer.startswith('₹29,780 paid to Sri Ram Traders')
    assert '₹5,000 in typed expenses (1)' in answer and '₹24,780 in typed payments (1)' in answer
