"""Owner decision D5 (9 Dec 2026): screens and the AI say "supplier"; the stored value stays "vendor". Fictional data only."""
from pathlib import Path

from studioos.chart_card import UNREGISTERED_PAYEE
from studioos.providers import SYSTEM_PROMPT

ROOT = Path(__file__).parent.parent


def test_the_unregistered_payee_phrase_is_read_in_both_spellings():
    for word in ('vendor', 'supplier', 'Vendor', 'SUPPLIER'):
        m = UNREGISTERED_PAYEE.search(f'Record expense 120 for transport; No {word}: Fictional street taxi')
        assert m and m.group('name').strip() == 'Fictional street taxi'


def test_the_ai_is_told_to_say_supplier_and_the_stored_field_keeps_its_name():
    assert 'call a contact who supplies goods a "supplier"' in SYSTEM_PROMPT and 'keeps the name vendor' in SYSTEM_PROMPT
    assert 'Known clients and suppliers' in SYSTEM_PROMPT


def test_stored_values_and_routes_are_not_renamed():
    models = (ROOT / 'studioos' / 'db.py').read_text()
    assert "role IN ('vendor','consultant','contractor','co-client')" in models      # the stored value is unchanged
    assert '/api/books/vendors' in (ROOT / 'studioos' / 'static' / 'books.js').read_text()

