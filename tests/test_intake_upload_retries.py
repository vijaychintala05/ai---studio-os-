"""Concurrent retries of one ordinary upload intent converge on one Inbox item."""
import base64
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from .conftest import write
from .test_intake_document_files import PNG
from .test_v0100_one_graph import add_user, client_for
from studioos import intake_wiring


def test_overlapping_uploads_share_one_committed_item(admin, monkeypatch, tmp_path):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'intake'))
    add_user(admin, 'fictional.site', 'site_engineer')
    first, second = client_for('fictional.site'), client_for('fictional.site')
    payload = {'filename': 'test-photo.png', 'base64': base64.b64encode(PNG).decode(),
               'request_id': 'form-' + 'a' * 32}
    gate = Barrier(2)
    receive = intake_wiring.receive_file

    def simultaneous(*args, **kwargs):
        gate.wait(timeout=10)
        return receive(*args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(intake_wiring, 'receive_file', simultaneous)
        futures = [pool.submit(write, client, 'post', '/api/intake/upload', payload) for client in (first, second)]
        results = [f.result(timeout=25) for f in futures]
    assert all(r.is_success for r in results), [r.text for r in results]
    ids = {r.json()['id'] for r in results}
    assert len(ids) == 1
    assert {r['id'] for r in first.get('/api/intake/items').json()['items']} == ids
    assert write(first, 'post', '/api/intake/upload', dict(payload, filename='another-photo.png')).status_code == 422
    assert write(first, 'post', '/api/intake/upload', dict(payload, request_id='form-' + 'b' * 32)).is_success
    assert len(first.get('/api/intake/items').json()['items']) == 2
