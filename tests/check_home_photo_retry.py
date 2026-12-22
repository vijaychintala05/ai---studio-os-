"""Retry one site photo without taking it again or duplicating the Inbox item."""
from urllib.parse import urlsplit
import json

import httpx
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import write
from .test_intake_document_files import PNG
from .test_v0100_one_graph import add_user, client_for
from .test_v098_universal_accounting import project


@pytest.mark.parametrize('width', [360, 390])
def test_home_photo_retries_preserve_one_upload_intent(admin, browser, monkeypatch, tmp_path, width):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'intake'))
    uid = add_user(admin, 'fictional.site', 'site_engineer')
    pid = project(admin)
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]}).is_success
    with client_for('fictional.site') as site:
        requests, saved = [], []
        request = site.request

        def relay(method, url, *args, **kwargs):
            if method == 'POST' and urlsplit(str(url)).path == '/api/intake/upload':
                requests.append(json.loads(kwargs['content']))
                if len(requests) == 1:
                    return httpx.Response(503, json={'detail': 'Fictional interruption before save'})
                result = request(method, url, *args, **kwargs)
                assert result.is_success, result.text
                saved.append(result.json()['id'])
                if len(requests) == 2:
                    return httpx.Response(503, json={'detail': 'Fictional reply lost after save'})
                return result
            return request(method, url, *args, **kwargs)

        monkeypatch.setattr(site, 'request', relay)
        with browser.new_context(viewport={'width': width, 'height': 820}, has_touch=True, is_mobile=True,
                                 service_workers='block') as context:
            screen = Screen(context, site, timeout=20000, wait_until='domcontentloaded')
            page = screen.page
            screen.open_view('home')
            file = {'name': 'fictional-site-photo.png', 'mimeType': 'image/png', 'buffer': PNG}
            camera = page.locator('#homeCamera')
            retry = page.get_by_role('button', name='Retry photo', exact=True)
            def upload_response(response):
                return urlsplit(response.url).path == '/api/intake/upload' and response.request.method == 'POST'

            with page.expect_response(upload_response) as first:
                camera.set_input_files(file)
            assert first.value.status == 503
            expect(retry).to_be_visible()
            assert not site.get('/api/intake/items').json()['items']

            with page.expect_response(upload_response) as second:
                retry.click()
            assert second.value.status == 503
            expect(retry).to_be_visible()
            expect(page.get_by_text('The photo may already be in Inbox.', exact=False)).to_be_visible()
            assert len(site.get('/api/intake/items').json()['items']) == 1
            controls = page.get_by_role('region', name='Photo upload')
            assert controls.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
            page.get_by_role('button', name='Check Inbox', exact=True).click()
            expect(page.locator('#breadcrumb')).to_have_text('Files to sort')
            screen.open_view('home')
            expect(retry).to_be_visible()
            assert len(requests) == 2

            with page.expect_response(upload_response) as third:
                retry.click()
            assert third.value.status == 200
            expect(page.get_by_text('Photo added to your inbox.', exact=True)).to_be_visible()
            assert requests[0] == requests[1] == requests[2]
            assert saved[0] == saved[1]
            assert len(site.get('/api/intake/items').json()['items']) == 1

            screen.open_view('home')
            with page.expect_response(upload_response) as deliberate:
                camera.set_input_files(file)
            assert deliberate.value.status == 200
            assert requests[3]['request_id'] != requests[2]['request_id']
            assert saved[2] != saved[1]
            assert len(site.get('/api/intake/items').json()['items']) == 2
