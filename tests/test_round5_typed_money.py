"""Problems 337 to 340, 345 and 349: money typed as a sentence must show right everywhere the forms' money shows."""
from .conftest import write
from studioos.db import Party, SessionLocal
from .test_v0914_chart_of_accounts import approve, books, chat


def vendor(admin, name):
    with SessionLocal() as db:
        db.add(Party(kind='vendor', name=name))
        db.commit()


def say(admin, sentence):
    saved = approve(admin, chat(admin, sentence), confirmed=('amount',))
    assert saved.status_code == 200, saved.text


def _sale(admin, entity):
    say(admin, 'Invoiced Mr Mehta ₹1,00,000 plus 18% GST for design consultation')
    return entity


def test_gstr1_counts_a_typed_sale_like_gstr3b(admin):
    entity = _sale(admin, books(admin)[1])
    one = admin.get(f'/api/books/reports/gstr1?entity_id={entity}').json()
    three = admin.get(f'/api/books/reports/gstr3b?entity_id={entity}').json()
    assert three['outward_tax']['total_paise'] == 18_000_00
    assert one['totals']['total_tax_paise'] == 18_000_00 and one['totals']['taxable_paise'] == 1_00_000_00
    row = (one['b2c'] + one['b2b'])[0]
    assert row['client_name'] == 'Mr Mehta' and row['total_paise'] == 1_18_000_00 and row['typed'] is True
    assert one['typed_sales'] == 1 and one['hsn_summary'][0]['tax_rate_bps'] == 1800
    # dates still apply
    assert admin.get(f'/api/books/reports/gstr1?entity_id={entity}&date_from=2000-01-01&date_to=2000-01-31').json()['totals']['taxable_paise'] == 0


def test_who_owes_reports_count_typed_bills_sales_and_payments(admin):
    entity = _sale(admin, books(admin)[1])
    say(admin, 'Bought 50 bags of cement from Sri Ram Traders for ₹20,000 on credit')
    owe = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()
    assert owe['total_payable_paise'] == 20_000_00
    assert owe['by_supplier'][0]['supplier_name'] == 'Sri Ram Traders' and owe['ageing']['not_due'] == 20_000_00
    owed = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity}').json()
    assert owed['total_receivable_paise'] == 1_18_000_00 and owed['by_client'][0]['client_name'] == 'Mr Mehta'
    say(admin, 'Paid ₹8,000 to Sri Ram Traders by cash')
    assert admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()['total_payable_paise'] == 12_000_00
    say(admin, 'Received ₹1,18,000 from Mr Mehta by cash')
    after = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity}').json()
    assert after['total_receivable_paise'] == 0 and after['by_client'] == [] and after['paid_ahead_paise'] == 0
    say(admin, 'Paid ₹15,000 to Sri Ram Traders by cash')                       # ₹3,000 more than is owed
    ahead = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()
    assert ahead['total_payable_paise'] == 0 and ahead['paid_ahead_paise'] == 3_000_00


def _edit(admin, ticket, item, after):
    return write(admin, 'patch', f'/api/tickets/items/{item["id"]}', {'after': after, 'note': ''})


def test_inbox_shows_a_typed_expense_in_rupees_and_edits_it_in_rupees(admin):
    _, entity = books(admin)
    reply = chat(admin, 'paid 600 for parking by cash')
    ticket = admin.get(f'/api/tickets/{reply["ticket_id"]}').json()
    item = next(i for i in ticket['items'] if i['item_type'] == 'finance_text_entry')
    said = {f['label']: f['value'] for f in item['facts']}
    assert said['Amount'] == '₹600' and said['Paid by'] == 'Cash' and said['For'] == 'parking'
    assert not {'Slots', 'Recipe', 'Accounts', 'Idempotency key'} & set(said) and '60000' not in str(item['facts'])
    boxes = {f['key']: f for f in item['entry_fields']}
    assert boxes['slots.amount']['type'] == 'money' and boxes['slots.amount']['raw'] == 600_00   # the screen shows and reads rupees
    after = {**item['after'], 'slots': {**item['after']['slots'], 'amount': 650_00}}
    assert _edit(admin, ticket, item, after).status_code == 200
    saved = admin.get(f'/api/tickets/{ticket["id"]}').json()
    assert next(f['value'] for i in saved['items'] for f in i['facts'] if f['label'] == 'Amount') == '₹650'


def test_credit_purchase_from_a_saved_supplier_can_be_approved(admin):
    _, entity = books(admin)
    vendor(admin, 'Mahesh Glass')
    reply = chat(admin, 'Bought glass for 5000 from Mahesh Glass on credit')
    saved = approve(admin, reply, confirmed=('amount', 'duplicate'))
    assert saved.status_code == 200, saved.text
    owe = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()
    assert [(r['supplier_name'], r['total_paise']) for r in owe['by_supplier']] == [('Mahesh Glass', 5_000_00)]


def test_a_draft_stuck_without_an_account_gets_a_box_to_choose_it(admin):
    """Requests made before this fix have no account for the supplier and no suggestion; the edit form now offers one."""
    from studioos.db import ApprovalTicketItem
    _, entity = books(admin)
    say(admin, 'Bought 50 bags of cement from Sri Ram Traders for ₹20,000 on credit')
    vendor(admin, 'Mahesh Glass')
    reply = chat(admin, 'Bought glass for 5000 from Mahesh Glass on credit')
    with SessionLocal() as db:
        for row in db.query(ApprovalTicketItem).filter_by(ticket_id=reply['ticket_id']):
            if row.item_type == 'finance_open_account':
                row.status = 'rejected'
            else:
                row.after_data = {**row.after_data, 'accounts': {k: v for k, v in row.after_data['accounts'].items() if k != 'party'}}
        db.commit()
    ticket = admin.get(f'/api/tickets/{reply["ticket_id"]}').json()
    item = next(i for i in ticket['items'] if i['item_type'] == 'finance_text_entry')
    assert any(f['key'] == 'accounts.party' and f['choices'] for f in item['entry_fields'])
    # saving works out the supplier's account again, even with nothing else changed
    assert _edit(admin, ticket, item, item['after']).status_code == 200
    again = admin.get(f'/api/tickets/{reply["ticket_id"]}').json()
    saved = approve(admin, {'ticket_id': reply['ticket_id'], 'preview': again}, confirmed=('amount', 'duplicate'))
    assert saved.status_code == 200, saved.text


def test_typed_expenses_show_on_the_expenses_page_and_can_be_undone(admin):
    _, entity = books(admin)
    say(admin, 'paid 1200 for courier by cash')
    say(admin, 'Bought 50 bags of cement from Sri Ram Traders for ₹20,000 on credit')      # a bill, not an expense
    listed = admin.get(f'/api/books/expenses?entity_id={entity}').json()['expenses']
    assert [(x['amount_paise'], x['paid_through'], x['typed']) for x in listed] == [(1_200_00, 'Cash in Hand', True)]
    one = listed[0]
    opened = admin.get(f'/api/books/expenses/{one["id"]}/details')
    assert opened.status_code == 200, opened.text
    assert sum(j['amount_paise'] for j in opened.json()['journal'] if j['side'] == 'debit') == 1_200_00
    asked = write(admin, 'post', '/api/finance-ledger/proposals', {'kind': 'finance_reverse_text_entry', 'evidence': 'Fictional undo',
                                                            'data': {'entry_id': one['text_entry_id'], 'reason': 'Entered twice'}})
    assert asked.status_code == 200, asked.text
    ticket = admin.get(f'/api/tickets/{asked.json()["ticket_id"]}').json()
    assert approve(admin, {'ticket_id': ticket['id'], 'preview': ticket}).status_code == 200
    assert admin.get(f'/api/books/expenses?entity_id={entity}').json()['expenses'] == []
    gone = admin.get(f'/api/books/expenses?entity_id={entity}&include_reversed=true').json()['expenses']
    assert gone[0]['reversed'] is True
