"""One trade list for the whole firm: projects, snags and site reports pick from it. Fictional data."""
import pytest
from sqlalchemy import select

from studioos.db import SessionLocal
from studioos.sitework_models import SiteSnag
from studioos.work_models import ProjectArea
from tests.conftest import write
from tests.test_settings_panel import remove
from tests.test_sitework import save as site_save, site  # noqa: F401  (fixture)
from tests.test_v098_universal_accounting import save

URL = '/api/settings/all/trade_list'


@pytest.fixture
def firm_list(admin):
    r = write(admin, 'put', URL, {'value': 'Tiling\n  Electrical \n\ntiling\n'})
    assert r.status_code == 200, r.text
    assert r.json()['value'] == 'Tiling\nElectrical'
    yield
    assert remove(admin, URL).status_code == 200


def _add_trade(site, name):  # noqa: F811
    return write(site['admin'], 'post', '/api/work/propose', {'kind': 'work_area', 'data': {
        'project_id': site['pid'], 'kind': 'trade', 'name': name, 'zone': '', 'archived': False}})


def test_a_project_picks_its_trades_from_the_firm_list(site, firm_list):  # noqa: F811
    refused = _add_trade(site, 'Glazing')
    assert refused.status_code >= 400 and 'trade list' in refused.text
    proposed = _add_trade(site, 'tiling')
    assert proposed.status_code == 200, proposed.text
    save(site['admin'], proposed.json())
    with SessionLocal() as db:
        assert db.scalar(select(ProjectArea.name).where(ProjectArea.project_id == site['pid'], ProjectArea.kind == 'trade')) == 'Tiling'


def test_a_snag_can_name_a_listed_trade_the_project_has_not_added(site, firm_list):  # noqa: F811
    data = {'project_id': site['pid'], 'title': 'Socket not working', 'severity': 'Medium', 'place': 'Hall', 'trade': 'electrical'}
    r = site_save(site['admin'], 'snag', data)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.get(SiteSnag, r.json()['id']).trade == 'Electrical'
    refused = site_save(site['admin'], 'snag', data | {'trade': 'Glazing'})
    assert refused.status_code >= 400


def test_every_screen_is_told_the_firm_list(admin, firm_list):
    assert admin.get('/api/studio-facts').json()['firm_trades'] == ['Tiling', 'Electrical']


def test_a_new_or_changed_trade_must_be_on_the_list_and_old_ones_stay(admin, firm_list):
    from studioos.trade_list import check
    with SessionLocal() as db:
        assert check(db, 'electrical') == 'Electrical'
        assert check(db, 'Glazing', before='Glazing') == 'Glazing'
        assert check(db, '') == ''
        with pytest.raises(ValueError, match='trade list'):
            check(db, 'Glazing', before='Tiling')


def test_a_new_supplier_picks_a_listed_trade(admin, firm_list):
    refused = write(admin, 'post', '/api/books/vendors', {'name': 'Fictional Glass House', 'trade': 'Glazing'})
    assert refused.status_code == 422 and 'trade list' in refused.text
    accepted = write(admin, 'post', '/api/books/vendors', {'name': 'Fictional Wire Works', 'trade': 'electrical'})
    assert accepted.status_code == 200, accepted.text


def test_a_snag_puts_its_listed_trade_on_the_project(site, firm_list):  # noqa: F811
    data = {'project_id': site['pid'], 'title': 'Loose tile', 'severity': 'Low', 'place': 'Hall', 'trade': 'tiling'}
    r = site_save(site['admin'], 'snag', data)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.scalar(select(ProjectArea.name).where(ProjectArea.project_id == site['pid'], ProjectArea.kind == 'trade')) == 'Tiling'
