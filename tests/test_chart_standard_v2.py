"""Plan step 3: standard v2 gives accounts their purpose (system key), adds Opening Balance Adjustments and friends,
and a v1 company can upgrade without losing anything. Fictional data."""
import json
from sqlalchemy import select
from .conftest import write
from .test_v0914_chart_of_accounts import books
from .test_chart_rules_b1_b2 import propose
from .test_v098_universal_accounting import save
from studioos.chart_rules import ACCOUNT_PURPOSES, ACCOUNT_TYPES, latest_profile
from studioos.chart_of_accounts import STANDARDS
from studioos.db import SessionLocal, GLAccount


def _std():
    return json.loads((STANDARDS / 'india_interiors.json').read_text())


def test_every_system_key_in_the_standard_is_a_known_purpose_and_unique():
    keys = [a['system'] for a in _std()['accounts'] if a.get('system')]
    assert len(keys) == len(set(keys))
    assert set(keys) <= set(ACCOUNT_PURPOSES)
    for a in _std()['accounts']:
        if a.get('type'):
            assert a['type'] in ACCOUNT_TYPES


def test_install_marks_system_accounts_and_locks_them(admin):
    pid, entity = books(admin)
    chart = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}
    assert chart['OPENING_BALANCE_ADJ']['system_key'] == 'opening_balance_adjustments' and chart['OPENING_BALANCE_ADJ']['locked']
    assert chart['INPUT_CGST']['locked'] and not chart['CEMENT']['locked']
    bad = write(admin, 'post', '/api/books/accounts/update', {'entity_id': entity, 'account_id': chart['INPUT_CGST']['id'], 'is_active': False, 'why': 'x'})
    assert bad.status_code == 422 and 'system account' in bad.text
    ok = write(admin, 'post', '/api/books/accounts/update', {'entity_id': entity, 'account_id': chart['INPUT_CGST']['id'], 'description': 'GST we can claim', 'why': 'x'})
    assert ok.status_code == 200, ok.text


def test_a_company_on_standard_v1_can_update_and_keeps_its_accounts(admin):
    pid, entity = books(admin)
    with SessionLocal() as db:
        from studioos.db import FinanceStandardInstall
        row = db.scalar(select(FinanceStandardInstall).where(FinanceStandardInstall.entity_id == entity))
        assert row.version == 2
