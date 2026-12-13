"""Round 11: a Books entry with a wrong-typed value is refused in plain words.

Before, a list where an id belongs, an id far too large, or a dict as a
receipt id crashed the server (500), and text as an id showed Python's own
"invalid literal for int()" message."""
from tests.conftest import write
from tests.test_zoho_bookkeeping import _setup_with_chart


def _post(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals',
                 {'kind': kind, 'data': data, 'evidence': 'Fictional test entry'})


def test_wrong_typed_values_are_refused_in_plain_words(admin):
    entity, _pid, _vid = _setup_with_chart(admin)
    cases = [
        ('sales_invoice', {'entity_id': [entity], 'lines': {'a': 1}}),
        ('finance_reverse_vendor_credit', {'entity_id': entity, 'vendor_credit_id': 1e30, 'reason': 'x'}),
        ('sales_reverse_receipt', {'entity_id': entity, 'receipt_id': {'a': 1}, 'reason': 'x'}),
        ('sales_reverse_receipt', {'entity_id': entity, 'receipt_id': 'abc', 'reason': 'x'}),
    ]
    for kind, data in cases:
        r = _post(admin, kind, data)
        assert r.status_code == 422, (kind, r.status_code, r.text)
        msg = r.json()['detail']
        assert 'invalid literal' not in msg and 'int()' not in msg, msg
        assert 'wrong type' in msg, msg


def test_real_validation_messages_are_kept(admin):
    entity, _pid, _vid = _setup_with_chart(admin)
    r = _post(admin, 'finance_reverse_vendor_credit', {'entity_id': entity, 'vendor_credit_id': 999999, 'reason': 'x'})
    assert r.status_code == 422
    assert r.json()['detail'] == 'Posted supplier credit not found.'


def test_database_range_errors_are_plain_too(admin, monkeypatch):
    """PostgreSQL refuses an id past its integer range with a DataError (SQLite with OverflowError); it is a
    wrong value, not a server fault, and the session is rolled back so the next request still works."""
    from sqlalchemy.exc import DataError
    from studioos import universal_routes

    def boom(*_a, **_k):
        raise DataError('SELECT', {}, Exception('integer out of range'))
    entity, _pid, _vid = _setup_with_chart(admin)
    monkeypatch.setattr(universal_routes.f, 'validate_finance_item', boom)
    r = _post(admin, 'finance_reverse_vendor_credit', {'entity_id': entity, 'vendor_credit_id': 1, 'reason': 'x'})
    assert r.status_code == 422 and r.json()['detail'] == universal_routes.WRONG_TYPE_MESSAGE, r.text
    monkeypatch.undo()
    r = _post(admin, 'finance_reverse_vendor_credit', {'entity_id': entity, 'vendor_credit_id': 999999, 'reason': 'x'})
    assert r.status_code == 422 and r.json()['detail'] == 'Posted supplier credit not found.'
