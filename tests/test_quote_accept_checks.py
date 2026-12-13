"""Accepting a quote: only the newest version, and never dated before the quote. Fictional data only."""
from pathlib import Path

from studioos.db import Party, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor


def _approve(admin, response):
    assert response.status_code == 200, response.text
    return write(admin, 'post', f'/api/tickets/{response.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})


def _two_versions(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        client = Party(kind='client', name='Fictional Accept Client', phone='9876500011')
        db.add(client)
        db.commit()
        client_id = client.id
    base = {'entity_id': entity_id, 'client_id': client_id, 'project_id': proj_id,
            'quote_number': 'FICT-QT-ACC', 'quote_date': '2026-11-10', 'valid_until': '2026-12-10',
            'lines': [{'description': 'Fictional design fee', 'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': 0}]}
    assert _approve(admin, write(admin, 'post', '/api/sales/quotes', base)).status_code == 200
    v1 = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'][0]['id']
    return entity_id, base, v1


def test_older_version_cannot_be_accepted(admin):
    entity_id, base, v1 = _two_versions(admin)
    # A draft to accept version 1 is made while it is still the newest...
    early = write(admin, 'post', f'/api/sales/quotes/{v1}/accept', {'accepted_date': '2026-11-12'})
    assert early.status_code == 200, early.text
    # ...then the quote is revised before that draft is approved.
    assert _approve(admin, write(admin, 'post', '/api/sales/quotes', {**base, 'note': 'Revised'})).status_code == 200
    late = write(admin, 'post', f'/api/tickets/{early.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert late.status_code == 422 and 'newer version (version 2)' in late.text
    refused = write(admin, 'post', f'/api/sales/quotes/{v1}/accept', {'accepted_date': '2026-11-12'})
    assert refused.status_code == 422 and 'Accept that version instead' in refused.text

    quotes = {q['version']: q for q in admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes']}
    assert not quotes[1]['accepted'] and not quotes[2]['accepted']
    # The newest version can still be accepted.
    assert _approve(admin, write(admin, 'post', f'/api/sales/quotes/{quotes[2]["id"]}/accept', {'accepted_date': '2026-11-12'})).status_code == 200


def test_acceptance_cannot_be_dated_before_the_quote(admin):
    _, _, v1 = _two_versions(admin)
    early = write(admin, 'post', f'/api/sales/quotes/{v1}/accept', {'accepted_date': '2026-11-09'})
    assert early.status_code == 422 and 'earlier than the quote date (2026-11-10)' in early.text
    assert _approve(admin, write(admin, 'post', f'/api/sales/quotes/{v1}/accept', {'accepted_date': '2026-11-10'})).status_code == 200


def test_accept_form_date_starts_at_the_quote_date():
    js = Path('studioos/static/sales.js').read_text()
    # Round 11: the date also stops at today, since an acceptance cannot be recorded ahead of time.
    assert ("salesInput('date', 'Accepted on', today, 'date', ` required min=\"${esc(quote.quote_date || '')}\" "
            "max=\"${esc(today || '')}\"`)") in js
