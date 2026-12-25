"""Ask Sensy answers from the studio's records: it looks before it asks, keeps good answers, and remembers the
conversation. Each test reproduces a fault found by using the chat. Scripted model, fictional data only."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from studioos import agent_blocks, agent_chat, agent_loop, agent_pilot, chat_prompt_scope as scope
from studioos.agent_providers import ADAPTERS
from studioos.db import ChatSession, Project, ProjectMember, SessionLocal, Task, User, now
from studioos.views_core import describe, offline_question
from tests.conftest import write
from tests.test_agent_work_notes import _login, _text, drafts, model  # noqa: F401  (fixtures)
from tests.test_data_workspace import world  # noqa: F401
from tests.views_world import catalog


def _call(name, args, ident='c1'):
    return {'content': [{'type': 'tool_use', 'id': ident, 'name': name, 'input': args}]}


def _ask(client, message, session_id=None):
    r = write(client, 'post', '/api/chat', {'message': message, **({'session_id': session_id} if session_id else {})})
    assert r.status_code == 200, r.text
    return r.json()


# ---- a good answer is never thrown away --------------------------------------------------------------------------------

@pytest.mark.parametrize('honest', [
    'The drawing set is ready to review.',
    'I can draft tasks, and you approve them on the card.',
    'The invoice INV-12 is ready for you to approve in Tickets.',
    "Here's a draft message to the client:\n\nDear Asha, the tiles are ready to check.",
    "I've drafted a short letter below.",
    'Once you confirm, I will prepare the expense and it will be ready for you to approve.',
])
def test_an_honest_answer_is_left_exactly_as_it_was(honest):
    assert not agent_chat.claims_a_draft_without_one(honest, {})
    assert agent_chat.without_false_draft(honest, {}) == honest
    assert agent_pilot.without_false_claim(honest, False) == honest


def test_only_the_false_sentence_is_taken_out():
    text = 'Four tasks are overdue at Fictional Lake House. I have drafted the reminder task. Please check the card below.'
    fixed = agent_chat.without_false_draft(text, {})
    assert fixed == f'Four tasks are overdue at Fictional Lake House.\n\n{agent_pilot.NO_DRAFT_NOTE}'
    assert agent_chat.without_false_draft(text, {'proposals': [{}]}) == text
    assert agent_chat.without_false_draft('Drafted. Please check the card below and approve it.', {}) == agent_chat.NO_DRAFT_MADE


# ---- look first, ask later ---------------------------------------------------------------------------------------------

def test_a_question_about_records_is_looked_up_before_anything_is_asked_back(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.extend([_text('Which project would you like to check?'),
                    _call('query', {'sql': 'SELECT title, assignee, due_date FROM tasks'}),
                    _text('Two tasks are overdue.')])
    out = _ask(admin, 'Which tasks are overdue and who has them?')
    assert out['reply'] == 'Two tasks are overdue.'
    assert 'Look it up with your tools first' in json.dumps(bodies[1]['messages'][-1])


def test_it_is_told_only_once_and_may_ask_after_a_lookup(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.extend([_text('Which project?'), _text('Which project do you mean?')])
    assert _ask(admin, 'Which tasks are late?')['reply'] == 'Which project do you mean?'
    replies.extend([_call('query', {'sql': 'SELECT name FROM projects'}), _text('Lake House or Hill Office?')])
    assert _ask(admin, 'How is the project progress going?')['reply'] == 'Lake House or Hill Office?'
    assert not replies


def test_general_questions_and_changes_may_be_answered_with_a_question():
    assert scope.about_records('Which tasks are overdue and who has them?')
    for other in ('Hi, what can you do?', 'How should an architect charge for revisions?', 'Add a task for Ravi',
                  'Write a polite message to the client'):
        assert not (scope.about_records(other) and scope.asks_back('Which project is it for?')) or 'client' in other


@pytest.mark.parametrize('provider', sorted(ADAPTERS))
def test_every_provider_gets_real_alternating_turns(provider):
    body = ADAPTERS[provider].request('m', 'S', ADAPTERS[provider].start(
        'now', [('assistant', 'lost'), ('user', 'one'), ('user', 'two'), ('assistant', 'reply')]), [], 50)
    turns = body.get('contents') or [m for m in body['messages'] if m['role'] != 'system']
    assert [t['role'] for t in turns] == ['user', 'model' if provider == 'gemini' else 'assistant', 'user']
    assert 'one' in json.dumps(turns[0]) and 'two' in json.dumps(turns[0]) and 'lost' not in json.dumps(turns)


# ---- overdue means late and not finished --------------------------------------------------------------------------------

def test_finished_tasks_are_never_listed_as_overdue(admin, world):  # noqa: F811
    from studioos.chart_of_accounts import local_today
    late = (local_today() - timedelta(days=4)).isoformat()
    with SessionLocal() as db:
        project = db.scalar(select(Project.id).where(Project.name == 'Fictional Lake House'))
        db.add_all([Task(project_id=project, title=f'Fictional {status} job', assignee='admin', status=status, due_date=late)
                    for status in ('open', 'in_progress', 'done', 'closed', 'cancelled')])
        db.commit()
    out = write(admin, 'post', '/api/views/ask', {'question': 'Which tasks are overdue?'}).json()
    titles = {row['cells'][0] for row in out['result']['rows']}
    assert {'Fictional open job', 'Fictional in_progress job'} <= titles
    assert not titles & {'Fictional done job', 'Fictional closed job', 'Fictional cancelled job'}
    assert 'the task is not finished' in out['words'] and 'cancelled' not in out['words']


def test_overdue_for_other_records_still_means_the_date_only():
    import datetime as dt
    cat = catalog()
    defn = offline_question('Show overdue milestones', cat, dt.date(2026, 11, 14))
    assert [f['op'] for f in defn['filters']] == ['before_today'] and 'is before today' in describe(defn, cat)


# ---- tables people can read --------------------------------------------------------------------------------------------

def test_a_shown_table_has_plain_headings_dates_rupees_and_labels():
    block = agent_blocks.table(agent_blocks.readable({
        'columns': ['title', 'due_date', 'status', 'assignee', 'total_paise', 'n'],
        'rows': [['Lighting plan', '2026-12-19', 'in_progress', None, 12500000, 3]]}), 'Late work')
    assert block['columns'] == ['Title', 'Due date', 'Status', 'Assignee', 'Total', 'N']
    assert block['rows'] == [['Lighting plan', '19 Dec 2026', 'In progress', '—', '₹1,25,000', 3]]


def test_a_money_chart_keeps_its_numbers_and_shows_rupees():
    block = agent_blocks.bar({'columns': ['status', 'cost_paise'], 'rows': [['in_review', 250000]]}, 'Cost', 'status', 'cost_paise')
    assert block['bars'] == [{'label': 'In review', 'value': 250000, 'text': '₹2,500'}]
    assert agent_blocks.check(block)


# ---- it remembers this conversation -----------------------------------------------------------------------------------

def test_a_long_conversation_can_still_refer_to_its_first_answer(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('The fictional courtyard is 42 square metres.'))
    first = _ask(admin, 'Remind me about the fictional courtyard')
    for n in range(14):
        replies.append(_text(f'Reply {n}.'))
        _ask(admin, f'Fictional remark {n}', first['session_id'])
    replies.append(_text('42 square metres.'))
    _ask(admin, 'What size was it again?', first['session_id'])
    sent = json.dumps(bodies[-1]['messages'])
    assert 'courtyard is 42 square metres' in sent and 'Reply 13.' in sent
    assert [m['role'] for m in bodies[-1]['messages']] == ['user', 'assistant'] * 15 + ['user'] or 'older part' in sent


def test_what_a_table_showed_is_remembered_until_access_is_lost(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    with _login('site.dw') as site:
        replies.extend([_call('query', {'sql': 'SELECT title, due_date FROM tasks'}),
                        _call('show', {'kind': 'table', 'title': 'Your tasks'}, 'c2'), _text('Here they are.')])
        first = _ask(site, 'Show the tasks on my projects')
        assert first['blocks'][0]['rows'][0][0] == 'Fictional paint check'
        replies.append(_text('The paint check.'))
        _ask(site, 'Which of those is first?', first['session_id'])
        assert 'Fictional paint check' in json.dumps(bodies[-1]['messages'])
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == 'site.dw'))
            db.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))
            db.commit()
        replies.append(_text('I cannot see any.'))
        _ask(site, 'And now?', first['session_id'])
        assert 'Fictional paint check' not in json.dumps(bodies[-1])


def test_replies_are_not_reused_after_a_day(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('The fictional gate is blue.'))
    first = _ask(admin, 'Tell me about the gate')
    with SessionLocal() as db:
        db.get(ChatSession, first['session_id']).created_at = now() - timedelta(hours=25)
        db.commit()
    replies.append(_text('I no longer have that.'))
    _ask(admin, 'What colour was it?', first['session_id'])
    assert 'gate is blue' not in json.dumps(bodies[-1])


# ---- a smaller request, so there is room for the conversation ----------------------------------------------------------

def test_a_plain_question_is_not_sent_the_drafting_tools(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.extend([_text('None.'), _text('What is the task?'), _text('None.')])
    _ask(admin, 'Which tasks are open?')
    _ask(admin, 'Add a task for the fictional gate')
    _ask(admin, 'Who owes us money?')
    names = [{t['name'] for t in body['tools']} for body in bodies]
    assert 'query' in names[0] and not {'open_form', 'draft_action', 'books_report', 'client_balance'} & names[0]
    assert {'open_form', 'draft_action', 'books_report'} <= names[1]
    assert {'books_report', 'client_balance'} <= names[2]
    assert len(json.dumps(bodies[0])) < 13_000 and len(json.dumps(bodies[1])) < 21_500


def test_the_columns_of_common_tables_are_given_and_hide_what_the_role_may_not_see(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.extend([_text('None.'), _text('None.')])
    _ask(admin, 'Which tasks are open?')
    with _login('site.dw') as site:
        _ask(site, 'Which tasks are open?')
    owner, engineer = (json.dumps(body['system']) for body in bodies)
    for prompt in (owner, engineer):
        assert 'tasks: id, project_id, title' in prompt and 'A task is finished when its status is one of' in prompt
    assert 'sales_invoices' in owner and 'sales_invoices' not in engineer
    assert 'Fictional Hill Office' not in engineer


def test_a_client_named_only_on_the_project_is_hidden_from_the_ai_and_restored(admin, world, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.name == 'Fictional Lake House')).client = 'Zarina Pretend'
        db.commit()
    replies, bodies = model
    replies.append(_text('Dear [CLIENT_1], the tiles will arrive next week.'))
    out = _ask(admin, 'Write a short message to the client of Fictional Lake House about the tiles')
    assert out['reply'] == 'Dear Zarina Pretend, the tiles will arrive next week.'
    assert 'Zarina' not in json.dumps(bodies[0]) and '[CLIENT_1]' in json.dumps(bodies[0]['system'])


def test_the_loop_still_ends_when_the_model_keeps_asking():
    asked = []

    def post(url, headers, body):
        asked.append(body)
        return _text('Which project?')
    text = agent_loop.run(ADAPTERS['claude'], model='m', system='S', question='q', tools=[], execute=lambda n, a: '{}',
                          post=post, key='k', question_back=lambda text: 'Look first.')
    assert text == 'Which project?' and len(asked) == 2


@pytest.mark.parametrize('said, shown', [
    ('Task added: "Check the balcony" for Fictional House. It is ready for review.',
     'Task drafted: "Check the balcony" for Fictional House. It is ready for review.'),
    ("I've recorded the expense of ₹2,500.", "I've drafted the expense of ₹2,500."),
    ('Done! The task has been created.', 'Done! The task has been drafted.'),
    ('The due date has been updated. Ravi is still the owner.', 'Ravi is still the owner.'),
    ('The draft moves the review to 5 January.', 'The draft moves the review to 5 January.'),
    ('Two tasks were created last week, and this one is new.', 'Two tasks were created last week, and this one is new.'),
])
def test_a_draft_is_never_described_as_saved(said, shown):
    """Seen with a live model: "Task added" beside a draft nobody had approved."""
    assert agent_pilot.as_a_draft(said) == shown


@pytest.mark.parametrize('said, claim', [
    ('Task added: check the balcony.', True), ("I've recorded the expense.", True), ('Done! Expense saved.', True),
    ('The project was created in May.', False), ('The task was added by Ravi.', False), ("I've added up the bills: ₹4,000.", False),
])
def test_saying_it_is_saved_with_no_draft_is_corrected(said, claim):
    assert (agent_pilot.NO_DRAFT_NOTE in agent_pilot.without_false_claim(said, False)) is claim


# ---- true statements about what was looked up (seen with a live model on an empty StudioOS) ------------------------------------

def test_the_model_is_told_its_earlier_replies_come_without_their_lookups(admin, world, model, drafts):  # noqa: F811
    """It said "I never checked your records" about an answer it had looked up, because history holds only the words."""
    replies, bodies = model
    replies.extend([_text('Nothing is due.'), _text('Good morning.')])
    first = _ask(admin, 'Say hello')
    _ask(admin, 'Remind me to call the tile supplier tomorrow', first['session_id'])
    assert 'Never say you did not check' in json.dumps(bodies[-1]['system'])


@pytest.mark.parametrize('role, sees_all', [('admin', True), ('architect', False)])
def test_an_empty_result_is_blamed_on_access_only_when_access_could_be_the_reason(role, sees_all):
    from types import SimpleNamespace
    note = agent_chat.reach_note(SimpleNamespace(role=role))
    assert ('never suggest an access or setup problem' in note) is sees_all


def test_an_empty_register_shows_no_empty_table(admin, world, model, drafts):  # noqa: F811
    from studioos import agent_workflows
    replies, bodies = model
    replies.extend([_call(agent_workflows.REGISTER, {'register': 'milestones'}), _text('No milestones are recorded yet.')])
    reply = _ask(admin, 'Show the milestones in all projects')
    assert 'No milestones' in json.dumps(reply) and not reply.get('blocks')
    assert '0 found' in json.dumps(bodies[-1]['messages'])       # the model is still told that there are none


def test_the_instructions_ask_for_everything_at_once_and_never_send_the_owner_elsewhere():
    """Seen live: several turns to draft one expense, the owner told to ask someone with owner access, and "it's going
    slowly" about a project with no work recorded."""
    from types import SimpleNamespace

    prompt = agent_chat.system_prompt(drafts=True)
    assert 'missing required details together, never optional ones' in prompt and 'one short question at a time' not in prompt
    assert 'Do not judge progress where nothing is recorded' in prompt and 'includes overdue' in prompt
    assert 'owner' in agent_chat.reach_note(SimpleNamespace(role='admin'))
    assert 'owner' not in agent_chat.reach_note(SimpleNamespace(role='architect'))
