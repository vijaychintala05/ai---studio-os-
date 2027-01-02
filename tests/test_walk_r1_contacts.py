"""Walk round 1: a client's or supplier's details read and save the same way when they are made and when they are
edited (fictional data only).

The owner found that the edit panel lacked fields the New supplier form had (Trade / category), typed the TDS section
as free text, listed GST treatments by their raw keys, let a phone run to 20 characters, and quietly sent a GST
treatment nobody chose. Clearing Payment terms was ignored. The draft editor in the Inbox showed raw key names."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.books_details import DEFAULT_PAYMENT_TERMS_DAYS
from studioos.db import Party, SessionLocal

from .conftest import write

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
BOOKS = (STATIC / 'books.js').read_text(encoding='utf-8')
SENSE = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
QUICK = (STATIC / 'quickadd.js').read_text(encoding='utf-8')
APP = (STATIC / 'app.js').read_text(encoding='utf-8')


def _ok(admin, ticket_id):
    r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    assert r.status_code == 200, r.text


def _party(admin, url, name, **extra):
    r = write(admin, 'post', url, {'name': name, 'gst_treatment': 'unregistered', **extra})
    assert r.status_code == 200, r.text
    _ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        return db.scalar(select(Party.id).where(Party.name == name))


def _function(source, name):
    start = source.index(f'function {name}(')
    end = source.index('\n}\n', start)
    return source[start:end + 3]


# Backend ---------------------------------------------------------------------------------------------------------------
def test_a_suppliers_trade_can_be_changed_after_it_is_made(admin):
    vid = _party(admin, '/api/books/vendors', 'Fictional Tile House', trade='Tiles')
    r = write(admin, 'post', f'/api/books/parties/{vid}/edit', {'trade': 'Tiles and stone'})
    assert r.status_code == 200, r.text
    _ok(admin, r.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{vid}').json()['party']['trade'] == 'Tiles and stone'


def test_clearing_payment_terms_puts_back_the_usual_terms(admin):
    cid = _party(admin, '/api/books/clients', 'Fictional Lake View Client', payment_terms_days=45)
    r = write(admin, 'post', f'/api/books/parties/{cid}/edit', {'payment_terms_days': None})
    assert r.status_code == 200, r.text
    _ok(admin, r.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{cid}').json()['party']['payment_terms_days'] == DEFAULT_PAYMENT_TERMS_DAYS


def test_a_cleared_text_field_is_saved_empty_and_a_name_cannot_be_cleared(admin):
    vid = _party(admin, '/api/books/vendors', 'Fictional Paint Depot', email='accounts@paint.example')
    r = write(admin, 'post', f'/api/books/parties/{vid}/edit', {'email': None})
    assert r.status_code == 200, r.text
    _ok(admin, r.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{vid}').json()['party']['email'] == ''
    nameless = write(admin, 'post', f'/api/books/parties/{vid}/edit', {'name': None})
    assert nameless.status_code == 422
    assert 'name' in nameless.json()['detail'].lower()


def test_an_edit_that_only_sends_unchanged_values_changes_nothing(admin):
    vid = _party(admin, '/api/books/vendors', 'Fictional Glass Works')
    r = write(admin, 'post', f'/api/books/parties/{vid}/edit', {'gst_treatment': 'unregistered', 'name': 'Fictional Glass Works'})
    assert r.status_code == 422 and 'Nothing has changed' in r.text


# One field list for making and editing a contact ----------------------------------------------------------------------
def test_create_forms_edit_form_and_draft_editor_use_the_one_contact_field_list():
    assert BOOKS.count('function partyFields(') == 1
    assert "partyFieldsHtml('vendor'" in _function(BOOKS, 'bkVendorFormHtml')
    assert "partyFieldsHtml('client'" in _function(SENSE, 'senseClientFormHtml')
    assert 'partyFieldsHtml(' in _function(BOOKS, 'bkPartyEditForm')
    # Quick add reuses the two create forms, so it gets the same fields too.
    assert 'qaExtractInnerFields(senseClientFormHtml())' in QUICK and 'qaExtractInnerFields(bkVendorFormHtml())' in QUICK
    # The Inbox draft editor labels and builds client and supplier fields from the same list.
    assert 'withContactFields' in APP and 'contactControlHtml(' in APP
    # No form keeps its own copy of the GST treatment choices: they are written once, in PARTY_GST_TREATMENTS.
    choices = BOOKS[BOOKS.index('const PARTY_GST_TREATMENTS'):BOOKS.index('function partyFields(')]
    for label in ('Unregistered Business', 'Unregistered / Individual', 'Registered — Regular'):
        assert BOOKS.count(label) == choices.count(label) > 0, label
        assert label not in SENSE and label not in QUICK and label not in APP


from tests.format_js import FIELDS_JS, FORMAT_JS, ROLES_JSON

HARNESS = FORMAT_JS + FIELDS_JS + """
const document = {addEventListener() {}};
const state = {roles: """ + ROLES_JSON + """, user: {role: 'admin'}, bk: {}, facts: {default_payment_terms_days: 30,
  tds_sections: [{code: '194C', label: 'Contractors', rate: '1% / 2%'}, {code: '194J_TECH', label: 'Technical services', rate: '2%'}]}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
const formRequestKey = () => 'fictional-key';
const head = () => '';
const empty = () => '';
const pill = text => text;
const inr = value => `Rs ${value}`;
const api = async () => ({});
const notify = () => {};
""" + '\n'.join(line for line in APP.splitlines()
                if line.startswith(('function tdsSections(', 'function tdsSectionOptions(', 'function defaultTermsDays('))) + """
""" + BOOKS + "\n" + _function(SENSE, 'senseClientFormHtml') + """
const fields = html => Array.from(html.matchAll(/<label class="g-field"><span>([^<]*)<\\/span><(input|select)([^>]*)>/g))
  .map(m => ({label: m[1], tag: m[2], name: (/name="([^"]+)"/.exec(m[3]) || [])[1],
              maxlength: (/maxlength="([^"]+)"/.exec(m[3]) || [])[1] || null, type: (/type="([^"]+)"/.exec(m[3]) || [])[1] || null}));
const selectOf = (html, name) => (new RegExp(`<select name="${name}"[^>]*>(.*?)<\\/select>`).exec(html) || [])[1] || '';
const savedVendor = {id: 7, kind: 'vendor', name: 'Fictional Timber', phone: '9876543210', email: 'a@timber.example', gst_treatment: null,
  gstin: '', pan: 'ABCDE1234F', state_code: '29', billing_address: 'Fictional Street', payment_terms_days: 45,
  default_tds_section: '194C', bank_ifsc: 'HDFC0001234', bank_masked_number: 'XXXX1234', trade: 'Carpentry'};
const savedClient = {id: 8, kind: 'client', name: 'Fictional Lake View', phone: '', email: '', gst_treatment: 'consumer',
  gstin: '', pan: '', state_code: '', billing_address: '', payment_terms_days: 30, default_tds_section: '', bank_ifsc: '', bank_masked_number: '', trade: ''};
const vendorEdit = bkPartyEditForm(savedVendor);
const clientEdit = bkPartyEditForm(savedClient);
const sameVendor = {};
for (const f of fields(vendorEdit)) sameVendor[f.name] = (/value="([^"]*)"/.exec((new RegExp(`name="${f.name}"[^>]*>`)).exec(vendorEdit)[0]) || [])[1];
console.log(JSON.stringify({
  vendorCreate: fields(bkVendorFormHtml()), vendorEdit: fields(vendorEdit),
  clientCreate: fields(senseClientFormHtml()), clientEdit: fields(clientEdit),
  vendorEditHtml: vendorEdit, vendorGst: selectOf(vendorEdit, 'gst_treatment'), vendorTds: selectOf(vendorEdit, 'default_tds_section'),
  clientGst: selectOf(clientEdit, 'gst_treatment'), createGst: selectOf(bkVendorFormHtml(), 'gst_treatment'),
  // What partyFormValues reads from the form: payment terms as a number, or null when the box is emptied.
  untouched: bkPartyEditChanges({...sameVendor, gst_treatment: '', default_tds_section: '194C', payment_terms_days: 45}, savedVendor),
  cleared: bkPartyEditChanges({...sameVendor, gst_treatment: '', default_tds_section: '194C', payment_terms_days: null}, savedVendor),
  view: bkPartyDetails(savedVendor),
}));
"""


@pytest.fixture(scope='module')
def rendered():
    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    result = subprocess.run(['node', '-'], input=HARNESS, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _shape(rows):
    # A GST treatment that was never set is not required in the edit form (it shows "Not set"), so the star is left out.
    return [(r['name'], r['label'].removesuffix(' *'), r['tag'], r['maxlength'], r['type']) for r in rows]


def test_the_edit_form_has_the_same_fields_labels_and_limits_as_the_create_form(rendered):
    assert _shape(rendered['vendorEdit']) == _shape(rendered['vendorCreate'])
    assert _shape(rendered['clientEdit']) == _shape(rendered['clientCreate'])
    vendor = {r['name']: r for r in rendered['vendorEdit']}
    assert vendor['name']['label'] == 'Supplier name *' and rendered['clientEdit'][0]['label'] == 'Client name *'
    assert rendered['clientEdit'][1]['label'] == 'GST treatment *'   # a saved treatment stays required
    assert vendor['trade']['label'] == 'Trade / category'
    assert vendor['default_tds_section']['tag'] == 'select'
    assert vendor['phone']['maxlength'] == '30'      # a pasted +91 98480 33001 is read, never cut
    client = {r['name'] for r in rendered['clientEdit']}
    assert not client & {'default_tds_section', 'bank_ifsc', 'bank_masked_number'}


def test_the_edit_form_shows_every_saved_value(rendered):
    html = rendered['vendorEditHtml']
    for value in ('Fictional Timber', '9876543210', 'a@timber.example', 'ABCDE1234F', 'Fictional Street', 'HDFC0001234', 'XXXX1234', 'Carpentry'):
        assert f'value="{value}"' in html, value
    assert 'value="45"' in html
    assert '<option value="194C" selected>' in rendered['vendorTds']


def test_a_gst_treatment_that_was_never_set_is_not_changed_on_save(rendered):
    assert '<option value="" selected>Not set</option>' in rendered['vendorGst']
    assert rendered['vendorGst'].count(' selected') == 1
    assert 'registered regular' not in rendered['vendorGst'] and 'Registered — Regular' in rendered['vendorGst']
    assert rendered['untouched'] == {}
    # A saved treatment the forms no longer offer stays chosen as it is, so nothing changes by itself.
    assert re.search(r'<option value="consumer" selected>', rendered['clientGst'])
    # The create form offers the same named choices, with no "Not set".
    assert 'Not set' not in rendered['createGst'] and 'Registered — Regular' in rendered['createGst']


def test_clearing_payment_terms_in_the_form_is_sent(rendered):
    assert rendered['cleared'] == {'payment_terms_days': None}


def test_the_contact_page_shows_what_the_create_form_collects(rendered):
    view = dict((k, v) for k, v in rendered['view'])
    assert view['Trade / category'] == 'Carpentry'
    assert view['State'] == '29'      # the state's name comes from sales.js, which this small harness does not load
    assert '`${SALES_STATES[raw]} (${raw})`' in (STATIC / 'books.js').read_text(encoding='utf-8')
    assert view['Default TDS section'].startswith('194C')
    assert view['Bank IFSC'] == 'HDFC0001234'
    assert view['GST treatment'] == 'Not set'


DRAFT_EDITOR = HARNESS.split('const fields = html =>')[0] + APP[APP.index('const IMMUTABLE_ITEM_KEYS'):APP.index('function openItemEditor(')] + """
const after = {id: 9, name: 'Fictional Timber', gst_treatment: 'registered_regular', gstin: '29ABCDE1234F1ZW', phone: '9876543210',
  default_tds_section: '194C', payment_terms_days: 45, shipping_address: ''};
const plan = withContactFields({item_type: 'update_vendor'}, itemFieldPlan(after));
const html = itemEditorMarkup(plan);
const edited = collectItemEdit(plan, {name: 'Fictional Timber', gst_treatment: 'registered_regular', gstin: '29ABCDE1234F1ZW',
  phone: '9876543210', default_tds_section: '194C', payment_terms_days: '', shipping_address: ''});
const other = itemEditorMarkup(withContactFields({item_type: 'create_task'}, itemFieldPlan({title: 'Fictional task'})));
console.log(JSON.stringify({html, edited, other}));
"""


def test_the_inbox_draft_editor_uses_the_contact_labels_choices_and_limits():
    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    result = subprocess.run(['node', '-'], input=DRAFT_EDITOR, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    html = out['html']
    assert 'Gst treatment' not in html and 'Default tds section' not in html
    assert '>GST treatment *</label><select name="gst_treatment" class="form-input" id="ie-gst_treatment" required>' in html
    assert '<option value="registered_regular" selected>Registered — Regular</option>' in html
    assert '>Default TDS section</label><select name="default_tds_section"' in html and '<option value="194C" selected>' in html
    assert 'name="phone" class="form-input" id="ie-phone" maxlength="30" inputmode="tel"' in html
    assert '>Supplier name *</label>' in html and '>GSTIN (mandatory if registered)</label>' in html
    assert '(cannot be changed here)' in html                                    # the id stays fixed
    assert out['edited']['payment_terms_days'] == 30 and out['edited']['id'] == 9  # empty terms mean the usual terms
    assert 'Fictional task' in out['other'] and 'contact' not in out['other']   # other drafts are unchanged


@pytest.mark.parametrize('kind,key,initial,changed', [
    ('clients', 'shipping_address', 'Fictional Street', 'Sample Road'),
    ('vendors', 'shipping_address', 'Sample Lane', 'Fictional Avenue'),
    ('vendors', 'bank_account_name', 'Fictional Timber', 'Sample Timber'),
    ('clients', 'trade', 'Hotels', 'Offices'),
])
def test_contact_detail_round_trip(admin, kind, key, initial, changed):
    pid = _party(admin, '/api/books/' + kind, 'Fictional Contact', **{key: initial})
    url = f'/api/books/parties/{pid}'
    assert admin.get(url).json()['party'].get(key) == initial
    response = write(admin, 'post', url + '/edit', {key: changed})
    assert response.status_code == 200, response.text
    assert admin.get(url).json()['party'][key] == initial
    _ok(admin, response.json()['ticket_id'])
    assert admin.get(url).json()['party'][key] == changed


@pytest.mark.parametrize('kind,key,limit', [
    ('client', 'shipping_address', 300), ('client', 'trade', 120),
    ('vendor', 'shipping_address', 300), ('vendor', 'bank_account_name', 120),
])
@pytest.mark.parametrize('screen', ['Create', 'Edit'])
def test_contact_extra_controls(rendered, kind, key, limit, screen):
    fields = {row['name']: row for row in rendered[kind + screen]}
    assert key in fields and fields[key]['maxlength'] == str(limit)
    if kind == 'client':
        assert 'bank_account_name' not in fields


@pytest.mark.parametrize('kind,key', [
    ('vendor', 'bank_account_name'), ('vendor', 'shipping_address'),
    ('client', 'trade'), ('client', 'shipping_address'),
])
def test_quick_contact_payload_keeps_details(kind, key):
    script = HARNESS.split('const fields = html =>')[0] + _function(QUICK, 'qaCollectPayload') + """
const form = {elements: {namedItem(k){return this[k]},name:{value:'Sample'}, [process.argv[3]]:{value:'Fictional'}}};
console.log(JSON.stringify(qaCollectPayload(process.argv[2], form, null, 'demo').body));
"""
    result = subprocess.run(['node', '-', kind, key], input=script, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout).get(key) == 'Fictional'
