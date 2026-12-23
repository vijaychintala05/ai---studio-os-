"""The client portal can show a client their own project's invoices and receipts, read-only, only once the Admin turns it on.
Fictional data only."""
from studioos import settings_catalog
from studioos.db import Project, SessionLocal
from tests.conftest import write
from tests.test_client_portal_foundation import portal_env, portal_client, _host, _sign_in, _setup  # noqa: F401
from tests.test_quote_invoiced_once import _accepted_quote, _approve


def _switch(on=True):
    with SessionLocal() as db:
        settings_catalog.save(db, 'portal_invoices', on)
        db.commit()


def _billed(admin):
    """A portal for one project, and one approved invoice on it."""
    from studioos.db import SalesInvoice
    entity_id, invoice = _accepted_quote(admin)
    r = write(admin, 'post', '/api/sales/invoices', invoice('FICT-PORTAL-1'))
    assert _approve(admin, r.json()['ticket_id']).status_code == 200
    with SessionLocal() as db:
        inv = db.query(SalesInvoice).filter_by(invoice_number='FICT-PORTAL-1').one()
        pid, inv_id = inv.project_id, inv.id
        db.get(Project, pid).client_id = inv.client_id
        db.commit()
    assert write(admin, 'put', f'/api/portal/{pid}', {'slug': 'villa-money', 'enabled': True}).status_code == 200
    assert write(admin, 'post', f'/api/portal/{pid}/contacts', {'name': 'Fictional Client', 'phone': '9876543210'}).status_code == 200
    return inv_id


def test_hidden_until_switched_on(admin, portal_client):
    inv_id = _billed(admin)
    _sign_in(portal_client, 'villa-money')
    head = _host('villa-money')
    assert portal_client.get('/portal-api/money', headers=head).json() == {'shown': False}
    assert portal_client.get(f'/portal-api/money/invoices/{inv_id}/pdf', headers=head).status_code == 404
    _switch()
    shown = portal_client.get('/portal-api/money', headers=head).json()
    assert shown['shown'] is True and shown['due_paise'] == 50_000
    assert [(i['number'], i['owed_paise']) for i in shown['invoices']] == [('FICT-PORTAL-1', 50_000)]
    pdf = portal_client.get(f'/portal-api/money/invoices/{inv_id}/pdf', headers=head)
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')


def test_another_projects_invoice_is_not_found_and_sign_in_is_needed(admin, portal_client):
    inv_id = _billed(admin)
    _switch()
    head = _host('villa-money')
    assert portal_client.get('/portal-api/money', headers=head).status_code == 401
    _sign_in(portal_client, 'villa-money')
    with SessionLocal() as db:
        from studioos.db import SalesInvoice
        db.query(Project).filter_by(id=db.get(SalesInvoice, inv_id).project_id).update({'client_id': None})
        db.commit()
    assert portal_client.get('/portal-api/money', headers=head).json()['invoices'] == []     # not this project's client
    assert portal_client.get(f'/portal-api/money/invoices/{inv_id}/pdf', headers=head).status_code == 404
