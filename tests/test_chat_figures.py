"""Money answers are quotes of permission-checked, exact backend figures."""
import json

from sqlalchemy import create_engine, inspect, select, text

from studioos import chat_figures
from studioos.db import ChatFigureSnapshot, SessionLocal, User
from studioos.migrations import LATEST_VERSION, apply_migrations
from tests.conftest import approved_form, write
from tests.test_chat_conversation_mode import ai, ask, make_records, tickets  # noqa: F401 (fixture)
from tests.test_chat_lookups import model_rounds, tool  # noqa: F401 (fixture)
from tests.test_chat_stream import ProviderBody, groq_delta, use_provider
from tests.test_finance_expense import expense_data
from tests.test_v098_universal_accounting import finance_setup, propose, save


def test_chat_overwrites_a_model_total_with_verified_figures_and_restores_the_card(admin, model_rounds):
    make_records(admin)

    def choose(number, payload):
        if number == 1:
            return tool('calculate_financial_figures', {'kind': 'budget', 'project': 'Fictional Lake House'})
        out = json.loads(payload['messages'][-1]['content'])['untrusted_records']
        assert out['verified_sentence'].startswith('Fictional Lake House:')
        assert '[AMOUNT_' in out['verified_sentence'] and '7,50,000' not in out['verified_sentence']
        assert '%' not in out['verified_sentence']
        return {'content': '{"intent":"answer","reply":"You spent ₹999.99 and used 88%."}'}

    model_rounds(choose)
    before = tickets()
    result = ask(admin, 'Could you tell me how much of the Lake House budget we have used?')
    assert tickets() == before
    assert '₹7,50,000' in result['reply'] and '999.99' not in result['reply'] and '88%' not in result['reply']
    card, = result['figures']
    assert card['source']['view'] == 'projects'
    assert {row['label']: row['value'] for row in card['rows']}['budget used'] == '0.00%'
    history = admin.get('/api/chat/history/' + result['session_id']).json()
    assert history['messages'][-1]['figures'] == result['figures']


def test_unverified_amounts_never_appear_in_the_stream_or_saved_reply(admin, ai, monkeypatch):
    make_records(admin)
    body = ProviderBody(
        groq_delta('{"intent":"answer","reply":"The total is ₹987654 according to our records."}'),
        {'usage': {'prompt_tokens': 900, 'completion_tokens': 52}}, '[DONE]',
    )
    use_provider(monkeypatch, body)
    response = write(admin, 'post', '/api/chat/stream', {'message': 'Could you tell me the current budget?'})
    assert '987654' not in response.text and 'event: answer' not in response.text
    assert chat_figures.NO_FIGURES in response.text
    with SessionLocal() as db:
        assert db.scalar(select(ChatFigureSnapshot.message_id)) is None


def test_budget_and_month_calculations_use_posted_paise_and_dates(admin):
    entity = finance_setup(admin)
    first = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Courtyard', 'budget': '19.99', 'company_id': entity,
    }).json()
    second = approved_form(admin, 'post', '/api/projects', {
        'name': 'Imaginary Gallery', 'budget': '0.10', 'company_id': entity,
    }).json()
    fixtures = [(first, '2026-08-31', 57), (second, '2026-08-01', 23), (second, '2026-09-01', 100)]
    for index, (project, day, amount) in enumerate(fixtures):
        data = expense_data(admin, entity, date=day, project_id=project['id'], amount_paise=amount,
                            request_key=f'fictional-figure-expense-{index}')
        save(admin, propose(admin, 'finance_expense', data))
    propose(admin, 'finance_expense', expense_data(admin, entity, date='2026-08-31', project_id=first['id'],
                                                 amount_paise=8_000, request_key='fictional-pending-expense'))
    user_id = admin.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        user = db.get(User, user_id)
        month = chat_figures.calculate(db, user, {'kind': 'monthly_expenses', 'month': '2026-08'})
        comparison = chat_figures.calculate(db, user, {
            'kind': 'compare', 'project': first['name'], 'compare_with': second['name'],
        })
    assert month.values == (chat_figures.Value('Net posted expenses', '₹0.80'),)
    values = {item.label: item.display for item in comparison.values}
    assert values['Fictional Courtyard · budget used'] == '2.85%'
    assert values['Fictional Courtyard · remaining after orders'] == '₹19.42'
    assert values['Imaginary Gallery · over budget after orders'] == '₹1.13'
    assert values['Difference in posted expenses'] == '₹0.66'


def test_figures_table_upgrade_matches_fresh_schema(tmp_path):
    old = create_engine(f'sqlite:///{tmp_path / "before_figures.db"}')
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    try:
        apply_migrations(old)
        with old.begin() as conn:
            ChatFigureSnapshot.__table__.drop(conn)
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 75'))
        apply_migrations(old)
        apply_migrations(fresh)
        before, after = inspect(old), inspect(fresh)
        table = ChatFigureSnapshot.__tablename__
        for name in ('get_pk_constraint', 'get_foreign_keys'):
            assert getattr(before, name)(table) == getattr(after, name)(table)
        assert [(row['name'], str(row['type']), row['nullable']) for row in before.get_columns(table)] == [
            (row['name'], str(row['type']), row['nullable']) for row in after.get_columns(table)]
        with old.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
    finally:
        old.dispose()
        fresh.dispose()
