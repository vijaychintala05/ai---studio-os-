"""The normal pytest suite runs all recordings with a network stub."""
import pytest

from studioos.db import Base, engine
from tests.chat_eval.replay import MODEL, cases, evaluate, fictional_app


@pytest.fixture(scope='module')
def fictional_chat(tmp_path_factory):
    ledger = tmp_path_factory.mktemp('chat-eval') / 'usage.sqlite3'
    with pytest.MonkeyPatch.context() as env:
        for key, value in {
            'GROQ_API_KEY': 'fictional provider key',
            'GROQ_MODEL': MODEL,
            'STUDIOOS_RATE_MODEL': MODEL,
            'STUDIOOS_INPUT_USD_PER_1M': '0.15',
            'STUDIOOS_OUTPUT_USD_PER_1M': '0.60',
            'STUDIOOS_DAILY_USD_CAP': '5.00',
            'STUDIOOS_ENV': 'test',
            'STUDIOOS_ALLOW_LIVE_AI': 'true',
            'STUDIOOS_CHAT_CONVERSATION': 'true',
            'STUDIOOS_CHAT_TOOLS': 'false',  # The original recordings describe the fallback path.
            'STUDIOOS_AI_USAGE_DB': str(ledger),
        }.items():
            env.setenv(key, value)
        env.delenv('STUDIOOS_LIVE_TEST_ONLY', raising=False)
        Base.metadata.drop_all(engine)
        with fictional_app() as setup:
            yield setup


@pytest.mark.parametrize('case', cases(), ids=lambda case: case['id'])
def test_chat_outcome(case, fictional_chat):
    results = list(evaluate(case, *fictional_chat))
    failures = [
        f'turn {i}: expected {expected}, got {actual}' + (f' ({", ".join(issues)})' if issues else '')
        for i, (expected, actual, issues) in enumerate(results, 1)
        if expected != actual or issues
    ]
    assert not failures, '\n'.join(failures)
