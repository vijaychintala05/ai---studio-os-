"""Run fictional chat quality cases using the operator's selected provider."""
from argparse import ArgumentParser
from collections import Counter
from decimal import Decimal, InvalidOperation
import os
from tempfile import TemporaryDirectory


RATES = ('STUDIOOS_INPUT_USD_PER_1M', 'STUDIOOS_OUTPUT_USD_PER_1M', 'STUDIOOS_DAILY_USD_CAP')


def make_parser():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('claude', 'openai'), default='claude',
                        help='Provider to evaluate (default: Claude).')
    parser.add_argument('--lookup-smoke', action='store_true',
                        help='Run the OpenAI lookup smoke check.')
    return parser


def main():
    args = make_parser().parse_args()
    if args.lookup_smoke and args.provider != 'openai':
        print('The lookup smoke check currently requires --provider openai.')
        return 2
    from studioos.providers import PROVIDERS
    provider = PROVIDERS[args.provider]
    key_name, model_name = provider['key_env'], provider['model_env']
    config = {key: os.environ.get(key, '') for key in (
        key_name, model_name, 'STUDIOOS_RATE_MODEL', *RATES,
    )}
    if not config[key_name].strip():
        print(f'Set {key_name} in your shell before running the live evaluation.')
        return 2
    model = config[model_name].strip() or provider['default_model']
    if config['STUDIOOS_RATE_MODEL'].strip() != model:
        print('Set STUDIOOS_RATE_MODEL to the selected model.')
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
    os.environ.update(config, **{model_name: model}, PYTHON_DOTENV_DISABLED='1')
    os.environ.update(
        STUDIOOS_ENV='test', STUDIOOS_ALLOW_LIVE_AI='true', STUDIOOS_CHAT_CONVERSATION='true',
    )
    previous = os.getcwd()
    with TemporaryDirectory(prefix='studioos-chat-eval-') as directory:
        os.chdir(directory)
        try:
            return _score(provider=args.provider, lookup_smoke=args.lookup_smoke)
        finally:
            from studioos.db import engine

            engine.dispose()
            os.chdir(previous)


def _score(*, provider='claude', lookup_smoke=False):
    from tests.chat_eval.replay import cases, evaluate, fictional_app

    passed = Counter()
    total = Counter()
    selected = cases()
    if lookup_smoke:
        selected = [{'id': 'openai-lookup-smoke', 'locale': 'en', 'role': 'admin', 'turns': [{
            'message': 'Look up the projects I can see and tell me which ones have work left.',
            'expected': 'answers', 'recording': None, 'require_lookup': True,
        }]}]
    with fictional_app(provider=provider) as (people, ids):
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
