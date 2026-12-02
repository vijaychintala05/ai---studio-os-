"""Run the fictional chat quality cases against Groq with the operator's own configuration."""
from argparse import ArgumentParser
from collections import Counter
from decimal import Decimal, InvalidOperation
import os
from tempfile import TemporaryDirectory


RATES = ('STUDIOOS_INPUT_USD_PER_1M', 'STUDIOOS_OUTPUT_USD_PER_1M', 'STUDIOOS_DAILY_USD_CAP')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--lookup-smoke', action='store_true',
                        help='Run one fictional records question and require a provider lookup.')
    args = parser.parse_args()
    config = {key: os.environ.get(key, '') for key in (
        'GROQ_API_KEY', 'GROQ_MODEL', 'STUDIOOS_RATE_MODEL', *RATES,
    )}
    if not config['GROQ_API_KEY'].strip():
        print('Set GROQ_API_KEY in your shell before running the live evaluation.')
        return 2
    model = config['GROQ_MODEL'].strip() or 'openai/gpt-oss-120b'
    if config['STUDIOOS_RATE_MODEL'].strip() != model:
        print('Set STUDIOOS_RATE_MODEL to the selected Groq model.')
        return 2
    for key in RATES:
        try:
            value = Decimal(config[key])
        except InvalidOperation:
            value = Decimal(0)
        if not value.is_finite() or value <= 0:
            print(f'Set {key} to a positive value before running the live evaluation.')
            return 2

    # Set isolation before importing StudioOS or the test setup. The provider sees
    # only these fictional fixtures, and the app and cap ledger stay in the temp folder.
    for key in tuple(os.environ):
        if key.startswith('STUDIOOS_') or key == 'DATABASE_URL':
            del os.environ[key]
    os.environ.update(config, GROQ_MODEL=model, PYTHON_DOTENV_DISABLED='1')
    os.environ.update(
        STUDIOOS_ENV='test', STUDIOOS_ALLOW_LIVE_AI='true', STUDIOOS_CHAT_CONVERSATION='true',
    )
    previous = os.getcwd()
    with TemporaryDirectory(prefix='studioos-chat-eval-') as directory:
        os.chdir(directory)
        try:
            return _score(lookup_smoke=args.lookup_smoke)
        finally:
            from studioos.db import engine

            engine.dispose()
            os.chdir(previous)


def _score(*, lookup_smoke=False):
    from tests.chat_eval.replay import cases, evaluate, fictional_app

    passed = Counter()
    total = Counter()
    selected = cases()
    if lookup_smoke:
        selected = [{'id': 'groq-lookup-smoke', 'locale': 'en', 'role': 'admin', 'turns': [{
            'message': 'Look up the projects I can see and tell me which ones have work left.',
            'expected': 'answers', 'recording': None, 'require_lookup': True,
        }]}]
    with fictional_app() as (people, ids):
        for case in selected:
            locale = case['locale']
            for number, (expected, actual, issues) in enumerate(evaluate(case, people, ids, live=True), 1):
                total[locale] += 1
                if expected == actual and not issues:
                    passed[locale] += 1
                else:
                    suffix = f' ({", ".join(issues)})' if issues else ''
                    print(f'{case["id"]}, turn {number}: expected {expected}, got {actual}{suffix}')
    for locale, count in sorted(total.items()):
        print(f'{locale}: {passed[locale]}/{count} turns matched')
    print(f'Total: {sum(passed.values())}/{sum(total.values())} turns matched')
    return 0 if passed == total else 1


if __name__ == '__main__':
    raise SystemExit(main())
