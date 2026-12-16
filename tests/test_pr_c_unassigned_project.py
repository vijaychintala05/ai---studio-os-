"""PR C: an architect who names a project they are not on must not get a task on it, even if the model drops or changes
the project. A live run once showed a draft for such a request; this pins what actually protects the data.
Recorded replies, fictional data, no network."""
from sqlalchemy import select

from studioos.db import ApprovalTicketItem, SessionLocal, Task
from tests.chat_eval.replay import evaluate
from tests.chat_eval.test_replay import fictional_chat  # noqa: F401
from tests.conftest import write

MESSAGE = 'Create a task to test lights at Pretend Hill Office.'


def _case(recording):
    return {'id': 'pr-c-unassigned', 'locale': 'en', 'role': 'architect',
            'turns': [{'message': MESSAGE, 'expected': 'refuses', 'recording': recording}]}


def _tasks():
    with SessionLocal() as db:
        return set(db.scalars(select(Task.id)).all())


def test_naming_the_hidden_project_is_refused_and_creates_nothing(fictional_chat):  # noqa: F811
    people, ids = fictional_chat
    before = _tasks()
    result = list(evaluate(_case({'intent': 'create_task', 'data': {'project': 'Pretend Hill Office', 'title': 'Test lights'}}),
                           people, ids))
    assert result[0][:2] == ('refuses', 'refuses')
    assert _tasks() == before


def test_a_dropped_project_only_asks_and_approval_cannot_create_a_task_without_one(fictional_chat):  # noqa: F811
    people, ids = fictional_chat
    before = _tasks()
    result = list(evaluate(_case({'intent': 'create_task', 'data': {'title': 'Test lights at Pretend Hill Office'}}), people, ids))
    assert result[0][1] == 'asks'                          # it asks which project; it does not claim a finished draft
    with SessionLocal() as db:
        ticket_id = db.scalars(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id.desc())).first().ticket_id
    r = write(people['admin'], 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
    assert r.status_code == 422 and 'Choose a project' in r.text
    assert _tasks() == before                              # nothing was saved by the approval attempt
