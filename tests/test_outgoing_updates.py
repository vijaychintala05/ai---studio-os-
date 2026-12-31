"""Outgoing updates: off by default, and carry no field values."""
import json

from studioos import outgoing_updates as ou


class _Db:
    def __init__(self):
        self.info = {}


def test_off_unless_an_https_address_is_set(monkeypatch):
    for value in ('', 'http://example.test/hook'):
        monkeypatch.setenv('STUDIOOS_UPDATES_URL', value)
        db = _Db()
        ou.note(db, 'record_created', 'work_issue', 7)
        assert db.info == {}


def test_the_message_is_signed_and_holds_no_field_values(monkeypatch):
    monkeypatch.setenv('STUDIOOS_UPDATES_URL', 'https://example.test/hook')
    monkeypatch.setenv('STUDIOOS_UPDATES_SECRET', 'fictional-test-secret')
    db = _Db()
    ou.note(db, 'record_updated', 'work_issue', 7)
    message = db.info['_outgoing_updates'][0]
    assert sorted(message) == ['at', 'event', 'record_id', 'type']
    request = ou.request_for(message)
    assert json.loads(request.data) == message and request.get_header('X-studioos-signature').startswith('sha256=')
