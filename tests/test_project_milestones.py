"""Milestones typed on the New project form: shown to the approver, and made with the project, after the template's own."""
import pytest

from .conftest import approved_form, write


def _stages(admin, pid):
    return [s['name'] for s in admin.get(f'/api/work/projects/{pid}/structure').json()['stages']]


def test_the_milestones_are_made_in_order_when_the_project_is_approved(admin):
    done = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Orchard House', 'milestones': [' Fictional concept ', 'Fictional handover']})
    assert _stages(admin, done.json()['id']) == ['Fictional concept', 'Fictional handover']


def test_the_approver_reads_the_milestones_as_words(admin):
    sent = write(admin, 'post', '/api/projects', {'name': 'Fictional Orchard House', 'milestones': ['Fictional concept', 'Fictional handover']}).json()
    ticket = admin.get(f"/api/tickets/{sent['ticket_id']}").json()
    assert ticket['items'][0]['display_values']['milestones'] == 'Fictional concept, Fictional handover'


@pytest.mark.parametrize('names', [['x'], ['Fictional concept', 'fictional CONCEPT'], ['F' * 201]])
def test_a_wrong_milestone_never_makes_a_project(admin, names):
    sent = write(admin, 'post', '/api/projects', {'name': 'Fictional Orchard House', 'milestones': names})
    if sent.status_code < 400:
        ident = sent.json()['ticket_id']
        assert write(admin, 'post', f'/api/tickets/{ident}/approve-and-save', {'confirmed': ['duplicate', 'amount'], 'note': 'Fictional check'}).status_code >= 400
    assert 'Fictional Orchard House' not in [p['name'] for p in admin.get('/api/projects').json()]
