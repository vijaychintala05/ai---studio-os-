"""PR C recovery drill in real Chromium at phone width: repeated Send taps and a page refresh during an answer.
A request must never be lost silently and must never make two drafts. Fictional data, scripted model."""
from playwright.sync_api import expect
from sqlalchemy import func, select

from studioos.ai_turn_models import AiDraft
from studioos.db import FinanceExpense, SessionLocal
from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.check_task_assignee_enter import _phone
from tests.test_agent_work_notes import _lake_house, _login, _text, drafts, model  # noqa: F401
from tests.test_chat_v2_pilot_flows import _call, _expense_args, one_company, world  # noqa: F401


def _counts():
    with SessionLocal() as db:
        return (db.scalar(select(func.count()).select_from(AiDraft)),
                db.scalar(select(func.count()).select_from(FinanceExpense)))


def test_double_tap_and_refresh_make_one_draft_and_no_expense(admin, one_company, model, drafts, browser, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    project_id, _ = _lake_house()
    replies, _ = model
    # Enough scripted replies for one turn; a second turn would run out and fail loudly.
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    site = _login('site.dw')
    with browser.new_context(**_phone(360)) as context:
        screen = Screen(context, site)
        page = screen.page
        screen.open_view('assistant')
        page.locator('#chatInput').fill('add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
        send = page.locator('#chatSend')
        send.click()
        send.click(force=True, no_wait_after=True)           # a second tap while the first is running
        expect(page.get_by_text('Draft ready for your approval', exact=False).last).to_be_visible()
        assert _counts() == (1, 0)
        page.reload()                                         # refresh after the answer
        screen.open_view('assistant')
        page.wait_for_timeout(800)
        assert _counts() == (1, 0)
        assert not screen.errors, screen.errors
