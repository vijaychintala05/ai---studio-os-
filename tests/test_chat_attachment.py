"""An attachment makes a review proposal through the existing intake reader."""
import base64
import io

from reportlab.pdfgen import canvas
from sqlalchemy import func, select

from studioos.db import Document, GLJournal, Project, SessionLocal
from tests.conftest import approved_form, write
from tests.test_finance_intake import setup
from tests.test_intake_document_files import PNG
from tests.test_v0100_one_graph import add_user, client_for


def test_photo_drafts_filing_and_keeps_it_out_of_documents_until_approval(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'intake'))
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Workshop'}).json()['id']
    upload = write(admin, 'post', '/api/intake/upload', {
        'filename': 'fictional-sample.png', 'base64': base64.b64encode(PNG).decode(),
    })
    assert upload.status_code == 200, upload.text
    data = {'intake_id': upload.json()['id'], 'project_id': project}
    add_user(admin, 'fictional.architect', 'architect')
    with client_for('fictional.architect') as other:
        assert write(other, 'post', '/api/chat/attachment', data).status_code == 404
    assert write(admin, 'post', '/api/chat/attachment', {**data, 'project_id': None}).status_code == 422
    result = write(admin, 'post', '/api/chat/attachment', data)
    assert result.status_code == 200, result.text
    result = result.json()
    assert not result['changed']
    assert result['preview']['items'][0]['item_type'] == 'intake_file_accept'
    assert write(admin, 'post', '/api/chat/attachment', data).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 0
    saved = write(admin, 'post', f'/api/tickets/{result["ticket_id"]}/approve-and-save', {})
    assert saved.status_code == 200, saved.text
    with SessionLocal() as db:
        assert db.scalar(select(Document.name)) == 'fictional-sample.png'


def test_pdf_bill_uses_the_finance_reader_and_preserves_the_amount_confirmation(admin, tmp_path, monkeypatch):
    setup(admin, tmp_path, monkeypatch)
    with SessionLocal() as db:
        project = db.scalar(select(Project.id).where(Project.name == 'Fictional Project A'))
    extracted = ('Spent Rs 10.01 on transport at Fictional Project A plus 18% GST by bank '
                 'on 2026-01-01, ref FX-CHAT-FILE-01')
    # Exercise the real finance reader with known text across Windows and CI.
    monkeypatch.setattr('studioos.intake_core.pdf_text', lambda _path: extracted)
    pdf = io.BytesIO()
    document = canvas.Canvas(pdf)
    document.drawString(20, 760, extracted)
    document.save()
    upload = write(admin, 'post', '/api/intake/upload', {
        'filename': 'fictional-bill.pdf', 'base64': base64.b64encode(pdf.getvalue()).decode(),
    })
    assert upload.status_code == 200, upload.text
    response = write(admin, 'post', '/api/chat/attachment', {'intake_id': upload.json()['id'], 'project_id': project})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload['preview']['items'][0]['item_type'] == 'finance_text_entry'
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GLJournal)) == 0
    approval = f'/api/tickets/{payload["ticket_id"]}/approve-and-save'
    assert write(admin, 'post', approval).status_code == 409
    saved = write(admin, 'post', approval, {'confirmed': ['amount']})
    assert saved.status_code == 200, saved.text
