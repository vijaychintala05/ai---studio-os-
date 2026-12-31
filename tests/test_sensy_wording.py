"""Ordinary wordings Sensy used to miss, dates it can use, and answers that were cut short. Fictional data only."""
from __future__ import annotations

from datetime import date

import pytest

from studioos import agent_chat, agent_loop, chat_prompt_scope as scope
from studioos.agent_providers import ADAPTERS


@pytest.mark.parametrize('message', ['How much is outstanding from Mehta?', 'Who has not settled their dues?',
                                     'Show collections this month'])
def test_money_wordings_are_recognised(message):
    assert scope.about_money(message)


@pytest.mark.parametrize('message', ['Any overdue tasks?', 'How is the Lake House project going?', 'Lake House ka kaam kitna hua',
                                     'प्रोजेक्ट का काम कितना हुआ', 'ఈ ప్రాజెక్ట్ పని ఎంత అయింది'])
def test_questions_about_records_in_other_wordings_are_looked_up_first(message):
    assert scope.about_records(message)


@pytest.mark.parametrize('message', ['How should an architect charge for a project?', 'Add a task for Ravi?', 'Hi'])
def test_advice_and_changes_are_not_forced_to_look_first(message):
    assert not scope.about_records(message)


def test_the_day_note_gives_past_dates():
    note = agent_chat._day_note(date(2026, 1, 5))
    for part in ('Yesterday 2026-01-04', 'Last week 2025-12-29 to 2026-01-04', 'Last month 2025-12-01 to 2025-12-31',
                 'financial year 2025-04-01 to 2026-03-31'):
        assert part in note
    assert 'Last week' in agent_chat._day_note(date(2026, 1, 5), 'What did we finish last week?')
    plain = agent_chat._day_note(date(2026, 1, 5), 'Which tasks are open?')
    assert 'Last week' not in plain and 'The coming days' in plain


@pytest.mark.parametrize('provider,reply', [
    ('claude', {'stop_reason': 'max_tokens', 'content': [{'type': 'text', 'text': 'Half an ans'}]}),
    ('openai', {'choices': [{'finish_reason': 'length', 'message': {'content': 'Half an ans'}}]}),
    ('gemini', {'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': 'Half an ans'}]}}]}),
])
def test_a_cut_off_answer_says_so(provider, reply):
    text = agent_loop.run(ADAPTERS[provider], model='m', system='S', question='q', tools=[], execute=lambda *_: '',
                          post=lambda *_: reply, key='k')
    assert text == 'Half an ans' + agent_loop.CUT_NOTE


def test_the_person_is_told_what_could_not_be_checked():
    assert 'procedures' in agent_chat.left_out_note({'find_sop', 'show'}, 'Which SOP covers handover?')
    assert agent_chat.left_out_note({'show', 'sample'}, 'Which SOP covers handover?') == ''
    assert agent_chat.left_out_note({'find_sop'}, 'Create a project for Fictional Asha') == ''
