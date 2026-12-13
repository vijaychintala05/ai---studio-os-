"""Plan step 12: chat reads for the account page and the watchlist. Fictional data."""
from sqlalchemy import select
from .conftest import write
from .test_v0914_chart_of_accounts import books, chat, approve, CEMENT
from studioos.chat_actions import run_ai_action
from studioos.db import SessionLocal, User


def _run(fields):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == 'admin'))
        return run_ai_action(db, user, 'books_ledger_query', fields, 1)


def test_account_page_read_in_chat(admin):
    pid, entity = books(admin)
    assert approve(admin, chat(admin, CEMENT)).status_code == 200
    asked = _run({'report': 'account_page'})
    assert 'which account' in asked['text'].lower()
    out = _run({'report': 'account_page', 'account': 'CEMENT'})
    assert 'Cement' in out['text'] or 'CEMENT' in out['text']
    assert 'Where it is used' in out['text'] and 'balance' in out['text'].lower()


def test_watchlist_read_in_chat(admin):
    pid, entity = books(admin)
    assert 'not watching' in _run({'report': 'watchlist'})['text']
    chart = admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']
    acc = next(a for a in chart if a['code'] == 'CASH')
    r = write(admin, 'put', f'/api/finance-ledger/account/{entity}/{acc["id"]}/watch?on=true')
    assert r.status_code == 200, r.text
    assert 'CASH' in _run({'report': 'watchlist'})['text']
