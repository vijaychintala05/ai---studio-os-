"""Gap audit stores only fixed codes; all examples are fictional."""
from types import SimpleNamespace

from sqlalchemy import select

from studioos.db import Audit, SessionLocal
from tests.conftest import write


def test_gap_codes_never_store_user_text(admin):
    from studioos.chat_gaps import record_gap
    with SessionLocal() as db:
        record_gap(db, {'reason': 'unknown_report', 'action': 'books_ledger_query',
                        'report': 'Fictional Person owes 987654'})
        db.commit()
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None
        assert 'Fictional' not in row.description and '987654' not in row.description
        assert 'unknown_report' in row.description
        assert row.entity_id == 0 and row.actor == 'system'


def test_admin_can_ask_for_gap_counts(admin):
    from studioos.chat_gaps import record_gap
    with SessionLocal() as db:
        record_gap(db, {'reason': 'unsupported', 'action': 'ledger_reports', 'report': 'general_ledger'})
        db.commit()
    response = write(admin, 'post', '/api/chat', {'message': 'what could the chat not answer this week'})
    assert response.status_code == 200
    assert 'not supported yet' in response.json()['reply'].lower()
    assert 'ledger_reports' not in response.json()['reply']
    assert 'general_ledger' not in response.json()['reply']


def test_gap_summary_is_admin_only_and_routes_to_chat(admin):
    from studioos.chat_actions import is_action_message
    from studioos.chat_gaps import weekly_summary
    assert is_action_message('what could the chat not answer this week')
    with SessionLocal() as db:
        result = weekly_summary(db, SimpleNamespace(role='site_engineer'))
    assert 'only the admin' in result.lower()


def test_unsupported_action_creates_gap_when_reply_is_saved(admin):
    from studioos.chat_actions import run_ai_action
    from studioos.db import ChatSession
    from studioos.main import _action_reply
    first = write(admin, 'post', '/api/chat', {'message': 'hello'})
    with SessionLocal() as db:
        session = db.get(ChatSession, first.json()['session_id'])
        action = run_ai_action(db, SimpleNamespace(role='admin'), 'ledger_reports',
                               {'report': 'Fictional Person owes 987654'}, 1)
        _action_reply(db, session, action)
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row.description == 'unknown_report|ledger_reports|unknown'
        assert row.chain_hash


def test_page_only_action_has_safe_gap_code():
    from studioos.chat_actions import run_ai_action
    from studioos.chat_actions import SCREENS
    screen = next(row for row in SCREENS if 'admin' in row[3])
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'go_to_screen', {'screen': screen[0]}, 1)
    assert reply['links']
    assert reply['gap'] == {'reason': 'page_only', 'action': 'go_to_screen'}


def test_page_only_report_is_audited_with_its_fixed_report_code(admin, monkeypatch):
    from studioos import universal_routes
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    response = write(admin, 'post', '/api/chat', {'message': 'show balance sheet'})
    assert response.status_code == 200
    assert response.json()['links'][0]['view'] == 'reports'
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None and row.description == 'page_only|books_reports|balance_sheet'
        assert row.chain_hash


def test_page_only_sales_draft_is_recorded_without_customer_details(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    monkeypatch.setattr('studioos.main.extract', lambda *args, **kwargs: {
        'intent': 'chat_action', 'action': 'draft_sales_invoice',
        'fields': {'client_name': 'Fictional Secret', 'amount_paise': 12345}})
    response = write(admin, 'post', '/api/chat', {'message': 'Please prepare the invoice'})
    assert response.status_code == 200
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None and row.description == 'page_only|draft_sales_invoice|unknown'
        assert 'Fictional' not in row.description and '12345' not in row.description


def test_gateway_refusal_has_a_safe_gap_code(admin, monkeypatch):
    from studioos.ai_gateway import GatewayRefused
    def refuse(*args, **kwargs):
        raise GatewayRefused('blocked_cap', 'Fictional private detail')
    monkeypatch.setattr('studioos.main.extract', refuse)
    response = write(admin, 'post', '/api/chat', {'message': 'Could you explain this situation?'})
    assert response.status_code == 200
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None and row.description == 'model_refused|unknown|unknown'
        assert row.chain_hash and 'Fictional' not in row.description


def test_portal_page_only_action_records_gap(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    monkeypatch.setattr('studioos.main.extract', lambda *args, **kwargs: {
        'intent': 'chat_action', 'action': 'portal_staff_actions', 'fields': {}})
    response = write(admin, 'post', '/api/chat', {'message': 'Review client portal status'})
    assert response.status_code == 200
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None and row.description == 'page_only|portal_staff_actions|unknown'


def test_denied_supplier_lookup_records_only_fixed_codes(admin):
    from tests.test_v0100_one_graph import add_user, client_for
    add_user(admin, 'fictional.gap.reader', 'site_engineer')
    with client_for('fictional.gap.reader') as reader:
        response = write(reader, 'post', '/api/chat', {'message': 'which supplier do we owe most'})
        assert response.status_code == 200
        assert 'role' in response.json()['reply'].lower()
    with SessionLocal() as db:
        row = db.scalars(select(Audit).where(Audit.action == 'chat_gap').order_by(Audit.id.desc())).first()
        assert row is not None and row.description == 'access_denied|books_ledger_query|parties'
