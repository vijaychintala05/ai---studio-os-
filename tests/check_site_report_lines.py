"""Phone audit F22: each site report field shows on its own line in the timeline.

Fictional site engineer and project only. Runs the real app in-process through the Screen harness at 360 px and 390 px.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_site_report_fields_are_on_separate_lines(admin, browser, width):  # noqa: F811
    engineer_id = add_user(admin, 'fictional.f22.engineer', 'site_engineer')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F22 Site'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [engineer_id]}).is_success
    with client_for('fictional.f22.engineer') as engineer, browser.new_context(**_phone(width)) as context:
        saved = write(engineer, 'post', '/api/site-reports', {
            'project_id': project, 'direct_save': True, 'request_key': f'fictional-f22-{width}',
            'note': 'Work done today: Fictional slab check\nPeople on site: 6\nMaterials received: Fictional cement',
        })
        assert saved.status_code == 200, saved.text
        screen = Screen(context, engineer)
        screen.open_view('site')
        lines = screen.page.locator('.site-note-line')
        expect(lines).to_have_count(3)
        boxes = [lines.nth(i).bounding_box() for i in range(3)]
        assert boxes[0]['y'] < boxes[1]['y'] < boxes[2]['y']
        assert boxes[1]['y'] >= boxes[0]['y'] + boxes[0]['height'] - 1   # no two fields on one line
        expect(lines.nth(1)).to_have_text('People on site: 6')
        assert not screen.errors
