"""The chat's money reader: amounts in words, cheque numbers and dates in words (fictional names only)."""
import datetime as dt

import pytest

from studioos.finance_text import read_entry

TODAY = dt.date(2026, 12, 23)


def read(text):
    return read_entry(text, ['Fictional Site 01'], TODAY)


@pytest.mark.parametrize('text,rupees', [
    ('Received 1 lakh from Fictional Client 02', 100000),
    ('Received ₹1.5 lakh from Fictional Client 02', 150000),
    ('Received Rs 1.5 lakh from Fictional Client 02', 150000),
    ('Received 50k from Fictional Client 02', 50000),
    ('Received 2 crore from Fictional Client 02', 20000000),
    ('Paid 1 lakh for cement at Fictional Site 01', 100000),
    ('Paid 1.25 lakhs cash to Fictional Supplier 03 for tiles', 125000),
    ('Paid 5 lac advance to Fictional Supplier 02', 500000),
    ('Paid 1 lakh 50 thousand to Fictional Supplier 02', 150000),
    ('Paid fifty thousand to Fictional Supplier 02', 50000),
    ('Paid two lakh to Fictional Supplier 02', 200000),
    ('Bought 2k bricks for 9000 from Fictional Bricks', 9000),
    ('Bought 2 lakh bricks for 9 lakh from Fictional Bricks', 900000),
    ('Received 1 lakh from Fictional Client 02 by cheque 445566', 100000),
    ('Received 5000 from Fictional Client by cheque no 445566', 5000),
    ('Paid by cheque 5000 to Fictional Supplier', 5000),
    ('Paid Rs. 1,200.50 for courier', 1200.5),
    ('Paid 500 for 20 bags cement', 500),
])
def test_amounts_in_words(text, rupees):
    assert read(text)['amount'] == int(rupees * 100)


def test_a_number_that_is_part_of_a_name_is_not_an_amount():
    assert 'amount' not in read('Paid something to Fictional Supplier 02')


def test_the_person_named_with_an_amount_in_words_is_kept():
    slots = read('Received 1 lakh from Fictional Client 02')
    assert slots['from_party'] == 'Fictional Client 02'
    assert slots['evidence']['amount'] == '1 lakh'


def test_a_cheque_number_is_the_reference():
    slots = read('Received 1 lakh from Fictional Client 02 by cheque 445566')
    assert slots['reference'] == '445566'
    assert slots['settlement'] == 'bank'


@pytest.mark.parametrize('text,day', [
    ('Spent 750 on tea on 5 December', '2026-12-05'),
    ('Spent 750 on tea on 5th Dec 2025', '2025-12-05'),
    ('Spent 750 on tea on December 5', '2026-12-05'),
    ('Spent 750 on tea on 05/12/2026', '2026-12-05'),
    ('Spent 750 on tea yesterday', '2026-12-22'),
    ('Spent 750 on tea', '2026-12-23'),
])
def test_dates_in_words(text, day):
    slots = read(text)
    assert slots['date'] == day
    assert slots['item'] == 'tea'
    assert slots['amount'] == 75000


def test_a_past_expense_just_after_new_year_is_last_year():
    assert read_entry('Spent 750 on tea on 28 December', [], dt.date(2027, 1, 2))['date'] == '2026-12-28'
