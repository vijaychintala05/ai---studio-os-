"""Pilot checklist fixes (v0.32.0):
1. Task evidence drawings live in STUDIOOS_FILES_DIR as content-addressed SHA-256 files so safekeeping backs up and restores them.
2. Owner/approver Request changes returns the task in one step (matching Approve review).
3. Cancelling an unsent site report asks before discarding the draft.
Fictional data only.
"""
import base64
import hashlib
import pathlib

from studioos import safekeeping
from .conftest import approved_form, write
from .test_audit_f6_review_decision import _in_review_task
from .test_v0100_one_graph import client_for

PNG_BYTES = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)


def test_task_evidence_stored_in_files_dir_and_restored_by_safekeeping(admin, tmp_path, monkeypatch):
    files_dir = tmp_path / 'files'
    backup_dir = tmp_path / 'backup'
    restored_dir = tmp_path / 'restored_files'
    files_dir.mkdir()

    monkeypatch.delenv('STUDIOOS_UPLOAD_DIR', raising=False)
    monkeypatch.setenv('STUDIOOS_FILES_DIR', str(files_dir))

    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Pilot Restore'}).json()['id']
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional elevation drawing',
    }).json()['id']

    up = write(admin, 'post', f'/api/tasks/{task}/evidence-upload', {
        'filename': 'fictional_elevation_r0.png',
        'base64': base64.b64encode(PNG_BYTES).decode('ascii'),
    })
    assert up.status_code == 200, up.text
    payload = up.json()
    expected_sha = hashlib.sha256(PNG_BYTES).hexdigest()
    assert payload['stored_name'] == expected_sha
    assert (files_dir / 'task_evidence' / str(task) / expected_sha).is_file()

    # Safekeeping backup & restore must include and verify the task drawing.
    mirrored = safekeeping.mirror_files(files_dir, backup_dir)
    assert mirrored['problems'] == []
    assert mirrored['copied'] >= 1

    restored = safekeeping.restore_files(backup_dir, restored_dir, full_root=True)
    assert restored['ok'] is True
    assert restored['restored'] >= 1

    # Switch STUDIOOS_FILES_DIR to the restored folder and confirm the drawing still opens.
    monkeypatch.setenv('STUDIOOS_FILES_DIR', str(restored_dir))
    dl = admin.get(payload['url'])
    assert dl.status_code == 200, dl.text
    assert dl.headers.get('content-type', '').startswith('image/png')
    assert dl.content == PNG_BYTES


def test_owner_request_changes_returns_task_in_one_step(admin):
    task = _in_review_task(admin)
    resp = write(admin, 'post', f'/api/tasks/{task}/review-decision', {
        'decision': 'request_changes',
        'note': 'Widen fictional stair landing by 150mm',
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()['applied'] is True

    detail = admin.get(f'/api/tasks/{task}').json()
    assert detail['status'] == 'in_progress'
    assert detail['review_stage'] == 'changes_requested'
    assert any('Widen fictional stair landing' in (h.get('note') or '') for h in detail['review_history'])


def test_architect_request_changes_still_waits_for_approver(admin):
    task = _in_review_task(admin)
    with client_for('fictional.f6d.architect') as architect:
        resp = write(architect, 'post', f'/api/tasks/{task}/review-decision', {
            'decision': 'request_changes',
            'note': 'Fictional peer comment',
        })
        assert resp.status_code == 200, resp.text
        assert resp.json()['applied'] is False
        assert architect.get(f'/api/tasks/{task}').json()['status'] == 'in_review'


def test_site_report_cancel_warns_before_discarding_draft():
    js = pathlib.Path('studioos/static/app.js').read_text(encoding='utf-8')
    assert "Discard this unsent site report draft?" in js
    assert "askConfirm(" in js
