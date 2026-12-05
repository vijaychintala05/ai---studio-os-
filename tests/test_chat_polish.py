"""Section I: the approver's name on a saved card, real waiting steps and today's list on the opening screen. Fictional data."""
from .conftest import write
from .test_v0914_chart_of_accounts import approve, chat


def test_saved_card_names_who_approved(admin):
    reply = chat(admin, 'Create a project called Fictional Lake House')
    assert approve(admin, reply).status_code == 200
    history = admin.get(f"/api/chat/history/{reply['session_id']}").json()
    card = history.get('preview') or history.get('card') or history.get('draft')
    assert card, sorted(history)
    assert card['saved_by']


def test_the_stream_reports_the_steps_that_really_happen(admin):
    r = write(admin, 'post', '/api/chat/stream', {'message': 'Create a project called Fictional Lake House'})
    assert r.status_code == 200, r.text
    assert r.text.index('Reading your message') < r.text.index('Preparing the draft') < r.text.index('event: result')
