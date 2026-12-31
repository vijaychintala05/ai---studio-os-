"""Sensy reads a stored photo only when the Admin allows it, and only one the person may open. Fictional data."""
from __future__ import annotations

import base64

from sqlalchemy import select

from studioos import agent_file_photos as photos, agent_files, bill_photo
from studioos.db import SessionLocal, User
from tests.test_agent_telugu_files import _add_file
from tests.test_data_workspace import world  # noqa: F401  (a fixture)


def test_a_photo_is_read_only_when_allowed(admin, world, monkeypatch, tmp_path):  # noqa: F811
    open_id, hidden_id = world
    picture = tmp_path / 'fictional.jpg'
    picture.write_bytes(b'fictional picture')
    calls = []
    monkeypatch.setattr('studioos.intake_documents.approved_source', lambda db, d: (picture, None, None))
    monkeypatch.setattr('studioos.providers.chosen_provider', lambda db=None: 'claude')
    monkeypatch.setattr('studioos.providers.resolve_credentials', lambda p, db=None: ('fictional-key', 'fictional-model', 'env'))
    monkeypatch.setattr(bill_photo, 'ask_model', lambda *a: calls.append(a) or 'Fictional teak railing')
    with SessionLocal() as db:
        mine = _add_file(db, 'fictional-site.jpg', open_id)
        theirs = _add_file(db, 'fictional-other.jpg', hidden_id)
        site = db.scalar(select(User).where(User.username == 'site.dw'))
        monkeypatch.setattr(photos, 'enabled', lambda db: False)
        assert 'cannot be read' in agent_files.read_files(db, site, {'document_id': mine}, {})['error']
        monkeypatch.setattr(photos, 'enabled', lambda db: True)
        assert 'cannot open' in agent_files.read_files(db, site, {'document_id': theirs}, {})['error'] and not calls
        sink: dict = {}
        assert agent_files.read_files(db, site, {'document_id': mine}, sink)['text'] == 'Fictional teak railing'
        assert ('project', open_id, '') in sink['sources']
        sent = calls[0][3]['messages'][0]['content'][0]['source']
        assert base64.b64decode(sent['data']) == b'fictional picture' and calls[0][4] == 1
        agent_files.read_files(db, site, {'document_id': mine}, sink)
        assert 'Enough pictures' in agent_files.read_files(db, site, {'document_id': mine}, sink)['error']


def test_a_pdf_page_becomes_a_picture(tmp_path):
    from reportlab.pdfgen import canvas
    path = tmp_path / 'fictional.pdf'
    page = canvas.Canvas(str(path))
    page.drawString(72, 720, 'Fictional')
    page.save()
    media, data = photos.pictures(path, 'fictional.pdf')[0]
    assert media == 'image/jpeg' and base64.b64decode(data).startswith(b'\xff\xd8')
