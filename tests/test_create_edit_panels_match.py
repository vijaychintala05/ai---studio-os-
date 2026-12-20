"""Edit panels show every field their create panel asks for, filled with what was saved (owner, Dec 2026).

"When I create a vendor and saved it after when I click on edit details all info like creation Pannel is not coming"
and "Same though out the app creation and editing are not matching". Suppliers, clients and projects now draw their
create and edit panels from one definition; tasks already did. Fictional data only."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.db import Party, Project, SessionLocal
from tests.conftest import write

from tests.format_js import FIELDS_JS, FORMAT_JS, ROLES_JSON

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')

STUBS = FORMAT_JS + FIELDS_JS + r"""
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const inr = n => 'Rs ' + n;
const formRequestKey = () => 'fictional-request-key';
const defaultTermsDays = () => 30;
const tdsSectionOptions = (selected) => '<option value="">None</option>' + ['194C', '194J'].map(c =>
  `<option value="${c}"${c === selected ? ' selected' : ''}>${c}</option>`).join('');
const state = {user: {role: 'admin'}, projects: [], roles: """ + ROLES_JSON + r"""};
const ppFormState = {options: null, draft: null, previewOpen: false};
"""


def _block(file, start, end='\n}\n'):
    source = (STATIC / file).read_text(encoding='utf-8')
    at = source.index(start)
    return source[at:source.index(end, at) + len(end)]


def _fn(file, name):
    return _block(file, f'function {name}(')


def _node(script):
    run = subprocess.run(['node', '-'], input=STUBS + script, text=True, capture_output=True)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def _names(html):
    return sorted(set(re.findall(r'\sname="([a-z_]+)"', html)))




def _party_script():
    return (_block('books.js', 'const PARTY_GST_TREATMENTS', '\n};\n') + _fn('books.js', 'partyFields') + _fn('books.js', 'partyControlHtml')
            + _fn('books.js', 'partyFieldsHtml') + _fn('books.js', 'bkVendorFormHtml') + _fn('books.js', 'bkPartyEditForm')
            + _fn('sense_ux.js', 'senseClientFormHtml'))


SUPPLIER = {'id': 7, 'kind': 'vendor', 'name': 'Fictional Asahad Interiors', 'phone': '9876543210',
            'email': 'asahad@example.test', 'gst_treatment': 'registered_regular', 'gstin': '29ABCDE1234F1Z5',
            'pan': 'ABCDE1234F', 'state_code': '29', 'trade': 'False ceiling', 'payment_terms_days': 15,
            'default_tds_section': '194C', 'billing_address': 'Fictional Street, Bengaluru',
            'bank_ifsc': 'HDFC0001234', 'bank_masked_number': 'XXXX4321'}
CLIENT = {'id': 8, 'kind': 'client', 'name': 'Fictional Client Rao', 'phone': '9123456780', 'email': 'rao@example.test',
          'gst_treatment': 'consumer', 'gstin': '', 'pan': '', 'state_code': '36', 'payment_terms_days': 7,
          'billing_address': 'Fictional Lane, Hyderabad', 'trade': None, 'default_tds_section': None,
          'bank_ifsc': None, 'bank_masked_number': None}


@needs_node
def test_supplier_and_client_edit_panels_have_every_create_field_filled_with_the_saved_values():
    out = _node(_party_script() + f"""
process.stdout.write(JSON.stringify({{
  newSupplier: bkVendorFormHtml(), editSupplier: bkPartyEditForm({json.dumps(SUPPLIER)}),
  newClient: senseClientFormHtml(), editClient: bkPartyEditForm({json.dumps(CLIENT)}),
}}));""")
    assert _names(out['newSupplier']) == _names(out['editSupplier'])
    assert _names(out['newClient']) == _names(out['editClient'])
    assert {'trade', 'default_tds_section', 'bank_ifsc', 'bank_masked_number'} <= set(_names(out['editSupplier']))
    assert 'trade' in _names(out['editClient'])                                 # a client has a trade too (contact walkthrough)
    assert not {'default_tds_section', 'bank_ifsc', 'bank_masked_number', 'bank_account_name'} & set(_names(out['editClient']))
    edit = out['editSupplier']
    for key in ('name', 'phone', 'email', 'gstin', 'pan', 'state_code', 'trade', 'billing_address', 'bank_ifsc',
                'bank_masked_number'):
        assert f'name="{key}" class="form-input"' in edit and f'value="{SUPPLIER[key]}"' in edit, key
    assert 'value="15"' in edit
    assert '<option value="registered_regular" selected>' in edit and '<option value="194C" selected>' in edit
    assert '<option value="consumer" selected>' in out['editClient']           # a saved choice is never lost
    assert 'value="30"' in out['newSupplier'] and 'value="30"' in out['newClient']   # default terms on new ones


@needs_node
def test_a_saved_supplier_value_the_lists_do_not_offer_still_shows():
    odd = {**SUPPLIER, 'gst_treatment': 'consumer', 'default_tds_section': '194Q'}
    out = _node(_party_script() + f"process.stdout.write(JSON.stringify(bkPartyEditForm({json.dumps(odd)})));")
    assert '<option value="consumer" selected>' in out and '<option value="194Q" selected>' in out


def test_the_supplier_create_and_edit_screens_send_the_same_fields():
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    sense = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    assert "...partyFormValues(vForm, 'vendor')" in books and "partyFormValues(form, p.kind" in books
    assert "...partyFormValues(cForm, 'client')" in sense


def test_a_supplier_trade_change_from_edit_details_is_saved_on_approval(admin):
    from tests.test_m2_bill_form import _setup_company_and_vendor
    _entity, vendor_id, *_ = _setup_company_and_vendor(admin)
    r = write(admin, 'post', f'/api/books/parties/{vendor_id}/edit', {'trade': 'False ceiling', 'phone': '9876543210',
                                                                       'request_key': 'fictional-party-edit-01'})
    assert r.status_code == 200, r.text
    approve = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert approve.status_code == 200, approve.text
    party = admin.get(f'/api/books/parties/{vendor_id}').json()['party']
    assert party['trade'] == 'False ceiling' and party['phone'] == '9876543210'


# ---- Projects: the New project panel, filled, is the Edit panel ----------------------------------------------------

PROJECT = {'id': 4, 'name': 'Fictional Lake House', 'stage': 'Execution', 'location': 'Fictional Road, Guntur',
           'project_code': 'PRJ-2026-004', 'cost_centre': 'CC-PRJ-2026-004', 'project_type': 'Interior',
           'service_type': 'Turnkey', 'manager': 'Fictional Manager', 'start_date': '2026-11-01',
           'end_date': '2027-03-31', 'description': 'Fictional brief', 'client_id': 3, 'client_name': 'Fictional Client Rao',
           'company_id': 2, 'contract_status': 'estimated', 'contract_value_paise': 250000000,
           'approved_budget_paise': 180000000, 'budget_status': 'approved'}
OPTIONS = {'companies': [{'id': 2, 'name': 'Fictional Studio'}], 'clients': [{'id': 3, 'name': 'Fictional Client Rao'}],
           'managers': [], 'stages': ['Enquiry', 'Execution'], 'next_project_code': 'PRJ-2026-005'}


def _project_script():
    return ''.join(_fn('projectpanel.js', n) for n in (
        'ppResetProjectDraft', 'ppBudgetTyped', 'ppExtraFields', 'ppExtraFieldsHtml', 'ppCustomValues',
        'ppCheckRequiredExtras', 'ppRupees', 'ppOptions', 'ppSelectedPlan', 'ppPlanPreview', 'ppPlanPicker', 'ppRenderProjectPanel', 'ppRupeesToPaise', 'ppBuildProjectUpdate'))


@needs_node
def test_edit_project_shows_every_new_project_field_filled_in():
    # The owner has switched off "budget must come from an approved invoice", so both panels let a budget be typed.
    options = {**OPTIONS, 'controls': {'budget_from_invoice_only': False}}
    out = _node(_project_script() + f"""
ppFormState.options = {json.dumps(options)};
ppResetProjectDraft({{}});
ppFormState.draft.contract_status = 'estimated';                   // shows the contract value box on a new project
const create = ppRenderProjectPanel();
ppResetProjectDraft({{prefill: {json.dumps(PROJECT)}, editId: 4}});
const edit = ppRenderProjectPanel();
const unchanged = ppBuildProjectUpdate();
Object.assign(ppFormState.draft, {{stage: 'Enquiry', manager: 'Fictional Lead', contract_value: '26,00,000', budget: ''}});
const changed = ppBuildProjectUpdate();
process.stdout.write(JSON.stringify({{create, edit, unchanged, changed}}));""")
    fields = lambda html: set(re.findall(r'data-pp-f="([a-z_]+)"', html))
    assert fields(out['create']) <= fields(out['edit']), fields(out['create']) - fields(out['edit'])
    assert fields(out['edit']) - fields(out['create']) == {'budget'}       # the approved budget, as the old editor had
    edit = out['edit']
    for value in ('Fictional Lake House', 'Fictional Road, Guntur', 'Fictional Manager', '2026-11-01', '2027-03-31',
                  'PRJ-2026-004', 'CC-PRJ-2026-004', '2500000', '1800000'):
        assert f'value="{value}"' in edit, value
    assert 'Fictional brief</textarea>' in edit
    for picked in ('<option value="Execution" selected>', '<option value="Interior" selected>',
                   '<option value="Turnkey" selected>', '<option value="3" selected>', '<option value="2" selected>'):
        assert picked in edit, picked
    assert '+ New client' not in edit and 'readonly' in edit                 # a project ID stays as made
    assert out['unchanged'] == {'id': 4}                                     # nothing changed: nothing to approve
    assert out['changed'] == {'id': 4, 'stage': 'Enquiry', 'manager': 'Fictional Lead',
                              'contract_value_paise': 260000000, 'amount_paise': None}


def test_the_project_page_opens_the_same_panel_to_edit():
    page = (STATIC / 'projectpage.js').read_text(encoding='utf-8')
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    assert "openProjectPanel({edit: state.pp.data.project})" in page
    assert "kind:'update_project',data" in app and 'ppBuildProjectUpdate()' in app


def test_every_field_the_edit_project_panel_sends_is_saved_on_approval(admin):
    from tests.test_m2_bill_form import _setup_company_and_vendor
    _entity, _vendor, _a1, _a2, project_id = _setup_company_and_vendor(admin)
    data = {'id': project_id, 'stage': 'Execution', 'project_type': 'Interior', 'service_type': 'Turnkey',
            'location': 'Fictional Road, Guntur', 'description': 'Fictional brief', 'manager': 'Fictional Manager',
            'start_date': '2026-11-01', 'end_date': '2027-03-31', 'cost_centre': 'CC-FICTIONAL-1',
            'contract_status': 'estimated', 'contract_value_paise': 250_000_000}
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'data': data,
                                                         'evidence': 'Project details edited in the Edit project panel'})
    assert r.status_code == 200, r.text
    approve = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert approve.status_code == 200, approve.text
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        for key, value in data.items():
            assert getattr(project, key) == value, key


# ---- Tasks: one panel already -------------------------------------------------------------------------------------

def test_tasks_edit_in_the_same_panel_they_are_created_in():
    panel = (STATIC / 'taskpanel.js').read_text(encoding='utf-8')
    assert "tpResetDraft({prefill: opts.editTask" in panel and "openTaskPanel({editTask:" in panel


@needs_node
def test_edit_project_keeps_the_owners_invoice_only_budget_rule():
    """With the owner's default control on, Edit shows the budget as set from an invoice, like New, and never sends one."""
    out = _node(_project_script() + f"""
ppFormState.options = {json.dumps({**OPTIONS, 'controls': {'budget_from_invoice_only': True}})};
ppResetProjectDraft({{prefill: {json.dumps(PROJECT)}, editId: 4}});
const edit = ppRenderProjectPanel();
ppFormState.draft.budget = '1';
const changed = ppBuildProjectUpdate();
process.stdout.write(JSON.stringify({{edit, changed}}));""")
    assert 'data-pp-f="budget"' not in out['edit']
    assert 'data-pp-derive-budget="4"' in out['edit'] and 'Rs 18000' in out['edit']
    assert out['changed'] == {'id': 4}
