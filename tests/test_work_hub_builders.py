"""Tests for the Work Hub redesign: Visual Workflow Builder, Custom Views & Dashboards drawers,
Business Packs previews & custom record types (metadata_type), post-approval live cache refresh,
strict CSP, and AI chat structured drafts for workflows, views, and dashboards. Fictional data only.
"""
import re
from pathlib import Path

import pytest

from studioos import chat_structured_drafts as csd

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_work_hub_scripts_loaded_and_strict_csp():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert '/static/workflow_builder.js' in html
    assert '/static/custom_views_dashboards.js' in html
    assert html.index('/static/graph.js') < html.index('/static/workflow_builder.js')
    assert html.index('/static/graph.js') < html.index('/static/custom_views_dashboards.js')

    for filename in ('workflow_builder.js', 'custom_views_dashboards.js', 'graph.js', 'sense_ux.js'):
        text = (STATIC / filename).read_text(encoding='utf-8')
        assert not re.search(r'\sstyle\s*=', text), f'Inline style= found in {filename}'
        assert not re.search(r'\son[a-z]+\s*=\s*["\']', text), f'Inline event handler found in {filename}'
        assert 'eval(' not in text, f'eval() found in {filename}'


def test_work_hub_ui_wiring_and_post_approval_cache_invalidation():
    wf_js = (STATIC / 'workflow_builder.js').read_text(encoding='utf-8')
    cvd_js = (STATIC / 'custom_views_dashboards.js').read_text(encoding='utf-8')
    graph_js = (STATIC / 'graph.js').read_text(encoding='utf-8')
    sense_js = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    nw_js = (STATIC / 'newwork.js').read_text(encoding='utf-8')
    views_js = (STATIC / 'views.js').read_text(encoding='utf-8')

    # Workflow builder starter templates, dry-run, version-edit guard, and propose
    for marker in ('site_issue', 'drawing_signoff', 'simple_three_step', '/api/work/workflows/dry-run',
                   'work_workflow_publish', 'work_workflow_retire', 'wfRemovedLiveStatuses', 'senseOfferImmediateReview'):
        assert marker in wf_js

    # Custom views & dashboards builders + role boundaries
    for marker in ('CVD_VIEW_PROPOSERS', '/api/viewspecs/preview', '/api/viewspecs/propose',
                   'metadata_dashboard', 'cvdOpenViewBuilder', 'cvdOpenDashboardBuilder', 'senseOfferImmediateReview'):
        assert marker in cvd_js

    # Unified Work Hub tabs + custom record type (metadata_type) + slide-over form drawer
    for marker in ("['workflows', 'Workflows']", "['viewsdash', 'Views & Dashboards']",
                   'gOpenFormDrawer', 'gOpenCustomTypeDrawer', 'metadata_type', 'Pending approval (#'):
        assert marker in graph_js

    # Post-approval live cache invalidation (zero manual refresh)
    for marker in ('state.g.catalog = null', 'state.g.list = null', 'state.wf.list = null',
                   'state.cvd.loaded = false', 'state.nw.recycle = null', 'state.v.home = null'):
        assert marker in sense_js

    # Shortcuts wired in Templates & Recycle bin, Saved views, and Dashboards
    assert 'data-wf="new"' in nw_js
    assert 'data-cvd="new-view"' in nw_js
    assert 'data-cvd="new-dash"' in views_js


def test_chat_structured_drafts_publish_and_retire_workflow():
    valid_def = {
        'statuses': [
            {'key': 'open', 'label': 'Open', 'class': 'open', 'start': True},
            {'key': 'in_review', 'label': 'In review', 'class': 'open'},
            {'key': 'closed', 'label': 'Closed', 'class': 'closed'},
        ],
        'transitions': [
            {'name': 'send_review', 'from': 'open', 'to': 'in_review', 'roles': ['admin', 'manager', 'architect']},
            {'name': 'close_item', 'from': 'in_review', 'to': 'closed', 'roles': ['admin', 'manager'], 'requires': ['signoff']},
        ],
    }
    kind, payload, _, _ = csd.prepare('project_and_work_manage', {
        'operation': 'publish_workflow',
        'key': 'fictional_site_flow',
        'name': 'Fictional Site Flow',
        'applies_to': {'target': 'task'},
        'definition': valid_def,
    }, 'msg-101')
    assert kind == 'work_workflow_publish'
    assert payload['key'] == 'fictional_site_flow'

    # Invalid workflow (no closed status) must be rejected immediately
    bad_def = {
        'statuses': [
            {'key': 'open', 'label': 'Open', 'class': 'open', 'start': True},
            {'key': 'doing', 'label': 'Doing', 'class': 'open'},
        ],
        'transitions': [
            {'name': 'start', 'from': 'open', 'to': 'doing', 'roles': ['admin']},
        ],
    }
    with pytest.raises(ValueError, match='closed'):
        csd.prepare('project_and_work_manage', {
            'operation': 'publish_workflow',
            'key': 'bad_flow',
            'name': 'Bad Flow',
            'applies_to': {'target': 'task'},
            'definition': bad_def,
        }, 'msg-102')

    kind_ret, payload_ret, _, _ = csd.prepare('project_and_work_manage', {
        'operation': 'retire_workflow',
        'key': 'fictional_site_flow',
    }, 'msg-103')
    assert kind_ret == 'work_workflow_retire'
    assert payload_ret == {'key': 'fictional_site_flow'}


def test_chat_structured_drafts_create_view_and_dashboard():
    # Friendly structured ViewCreateChatIn compiles into a valid spec_version: 1 spec
    kind, payload, _, _ = csd.prepare('viewspecs_and_dashboards', {
        'operation': 'create_view',
        'name': 'Fictional Open Issues Board',
        'record_type': 'work_issue',
        'fields': ['title', 'status', 'owner'],
        'look': 'board',
        'filters': [{'field': 'status', 'op': 'neq', 'value': 'Closed'}],
        'scope': 'user',
    }, 'msg-201')
    assert kind == 'view_create'
    assert payload['scope'] == 'user'
    assert payload['spec']['spec_version'] == 1
    assert payload['spec']['primitive'] == 'board'
    assert payload['spec']['group'] == {'columns': {'field': 'status'}}

    # Backward compatibility: raw spec still works
    raw_spec = {'spec_version': 1, 'id': 'raw.test', 'name': 'Raw', 'primitive': 'table', 'source': {'items': []}}
    kind2, payload2, _, _ = csd.prepare('viewspecs_and_dashboards', {
        'operation': 'create_view',
        'spec': raw_spec,
        'scope': 'system',
    }, 'msg-202')
    assert kind2 == 'view_create'
    assert payload2 == {'spec': raw_spec, 'scope': 'system'}

    # Dashboard creation via admin_ops_and_schema
    kind_d, payload_d, _, _ = csd.prepare('admin_ops_and_schema', {
        'operation': 'create_dashboard',
        'key': 'fictional_manager_board',
        'title': 'Fictional Manager Dashboard',
        'roles': ['admin', 'manager'],
        'tiles': [{'report': 'open_issues'}],
    }, 'msg-203')
    assert kind_d == 'metadata_dashboard'
    assert payload_d['roles'] == ['admin', 'manager']
    assert payload_d['tiles'] == [{'report': 'open_issues'}]


def test_workflow_publish_dryrun_and_role_permissions_api(admin):
    from fastapi.testclient import TestClient
    from studioos.main import app
    from tests.conftest import write

    # Create a fictional architect to verify role boundary
    cr = write(admin, 'post', '/api/users', {
        'username': 'fictional_arch',
        'display_name': 'Fictional Architect',
        'role': 'architect',
        'password': 'fictional-arch-password-1234',
    })
    assert cr.status_code == 200, cr.text

    defn = {
        'statuses': [
            {'key': 'open', 'label': 'Open', 'class': 'open', 'start': True},
            {'key': 'in_review', 'label': 'In review', 'class': 'open'},
            {'key': 'closed', 'label': 'Closed', 'class': 'closed'},
        ],
        'transitions': [
            {'name': 'send_review', 'from': 'open', 'to': 'in_review', 'roles': ['admin', 'manager', 'architect']},
            {'name': 'close_item', 'from': 'in_review', 'to': 'closed', 'roles': ['admin', 'manager']},
        ],
    }
    # Dry-run succeeds for admin
    dry = write(admin, 'post', '/api/work/workflows/dry-run', {'definition': defn, 'path': []})
    assert dry.status_code == 200, dry.text

    # Architect cannot publish a workflow
    with TestClient(app) as arch:
        lr = arch.post('/api/auth/login', json={'username': 'fictional_arch', 'password': 'fictional-arch-password-1234'})
        assert lr.status_code == 200, lr.text
        denied = write(arch, 'post', '/api/work/propose', {
            'kind': 'work_workflow_publish',
            'data': {'key': 'fictional_denied_wf', 'name': 'Denied', 'applies_to': {'target': 'task'}, 'definition': defn},
        })
        assert denied.status_code == 403

    # Admin proposes and approves workflow
    prop = write(admin, 'post', '/api/work/propose', {
        'kind': 'work_workflow_publish',
        'data': {'key': 'fictional_ui_wf', 'name': 'Fictional UI Workflow', 'applies_to': {'target': 'task'}, 'definition': defn},
    })
    assert prop.status_code == 200, prop.text
    tid = prop.json()['ticket_id']
    ap = write(admin, 'post', f'/api/tickets/{tid}/approve-and-save', {})
    assert ap.status_code == 200, ap.text

    wfs = admin.get('/api/work/workflows').json()
    assert any(w['key'] == 'fictional_ui_wf' and w['version'] == 1 for w in wfs)

    # Admin creates a custom record type via metadata_type (zero DB migrations)
    ct = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'metadata_type',
        'data': {
            'key': 'fictional_sample_board',
            'title': 'Fictional Sample Board',
            'description': 'Fictional finish sample tracker',
            'fields': [
                {'name': 'sample_name', 'type': 'text', 'required': True, 'meaning': 'Sample name'},
                {'name': 'stage', 'type': 'enum', 'required': True, 'meaning': 'Stage', 'options': ['Pending', 'Approved']},
            ],
            'approver_roles': ['manager'],
            'label_field': 'sample_name',
        },
        'evidence': 'Create custom record type: Fictional Sample Board',
    })
    assert ct.status_code == 200, ct.text
    ct_tid = ct.json()['ticket_id']
    ap2 = write(admin, 'post', f'/api/tickets/{ct_tid}/approve-and-save', {})
    assert ap2.status_code == 200, ap2.text
    cat = admin.get('/api/graph/catalog').json()
    assert any(t['key'] == 'fictional_sample_board' for t in cat['types'])
