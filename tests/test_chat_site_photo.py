"""A photo with site words drafts a site report, and approval attaches the photo to it (fictional data)."""
from sqlalchemy import select

from studioos import intake_core, intake_wiring
from studioos.db import RecordAttachment, SessionLocal, SiteReport

from .conftest import write
from .test_snag_photos import b64, png
from .test_v0914_chart_of_accounts import approve


def test_site_photo_drafts_a_site_report_and_links_the_photo(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path))
    monkeypatch.setattr(intake_wiring, 'SCANNER', intake_core.FakeScanner())
    made = write(admin, 'post', '/api/chat', {'message': 'Create a project called Fictional Lake House'}).json()
    assert approve(admin, made).status_code == 200
    photo = write(admin, 'post', '/api/expense-images', {'filename': 'slab.png', 'base64': b64(png())}).json()['id']

    reply = write(admin, 'post', '/api/chat', {
        'message': 'Fictional Lake House site photo, slab done', 'attachment_ids': [photo]})
    assert reply.status_code == 200, reply.text
    card = reply.json()['preview']
    assert card, reply.json()
    item = card['items'][0]
    assert item['item_type'] == 'site_update' and admin.get(f"/api/tickets/{reply.json()['ticket_id']}").json()['items'][0]['after']['receipt_ids'] == [photo]
    with SessionLocal() as db:
        assert db.scalar(select(RecordAttachment.id)) is None   # nothing saved before approval

    done = approve(admin, reply.json())
    assert done.status_code == 200, done.text
    with SessionLocal() as db:
        report = db.scalar(select(SiteReport))
        link = db.scalar(select(RecordAttachment))
        assert (link.kind, link.record_id, link.intake_item_id) == ('site_report', report.id, photo)
