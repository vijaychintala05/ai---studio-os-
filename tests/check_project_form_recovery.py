"""Project proposal retries and team lookup recovery, using fictional records."""
from pathlib import Path

import pytest
from playwright.sync_api import expect
from sqlalchemy import func, select

from studioos.db import GLJournal, SessionLocal
from .check_screens_smoke import browser  # noqa: F401
from .conftest import approved_form, write
from .test_v017_work_rules_app import project_with_tasks

HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><main id="screen"></main><pre id="result">WAIT</pre><script>
const state={opsMode:'projects',session:'demo',projects:[{id:55,name:'Fictional Walnut'},{id:56,name:'Fictional Lake'}],opsTemplates:{session:'demo',rows:[{name:'Site start',version:3,key:'site_start',definition:{tasks:[{key:'survey',title:'Survey',stage:'site'}],stages:[{key:'site',name:'Site'}]}}]},
pp:{data:{project:{id:55,contract_value_paise:730000},data:{money:{variations:[]},tasks:{released:{}}}}}};
const esc=String, wait=ms=>new Promise(r=>setTimeout(r,ms)), roleIn=()=>true, ppRs=x=>x/100, dayText=x=>x;
const addDaysIso=(s,n)=>{const d=new Date(s+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)};
let key=0;const formRequestKey=()=> 'key-'+(++key);const lookups=[],posts=[];
function api(path,opts){return new Promise((resolve,reject)=>{
 if(path.includes('form-options?'))lookups.push({path,resolve,reject});
 else if(path==='/api/work/propose')posts.push({body:JSON.parse(opts.body),resolve,reject});
 else reject(Error('Unexpected API '+path));
});}
</script><script src="project_delivery.js"></script><script src="project_ops.js"></script><script>
const p=document.querySelector('#result'),ck=(v,m)=>{if(!v)throw Error(m)};
const member=id=>({project_context:{members:[{id,username:'ravi',display_name:'Fictional Ravi'}]}});
(async()=>{
document.querySelector('#screen').innerHTML=operationsHub()+deliveryVariation(state.pp.data,{id:17});
const t=document.querySelector('[data-ops-propose="work_apply_template"]'), v=document.querySelector('[data-delivery="work_variation"]');
t.closest('details').open=v.closest('details').open=true;
const pick=t.elements.project_id, date=t.elements.start_date, owners=t.querySelector('[data-owners]'), btn=t.querySelector('[data-template-submit]');
const change=x=>x.dispatchEvent(new Event('change',{bubbles:true}));const choose=x=>{pick.value=x;change(pick)};
const vb=v.querySelector('button');v.elements.delta.value='-125.37';v.elements.cost.value='22.54';
vb.click();vb.click();ck(posts.length===1&&vb.disabled,'double estimate submit');posts[0].reject(Error('lost response'));await wait(25);
ck(!vb.disabled&&v.elements.cost.value==='22.54','estimate lost fields');vb.click();ck(posts.length===2&&posts[0].body.request_key===posts[1].body.request_key,'estimate retry used new key');posts[1].reject(Error('lost response'));await wait(25);
v.elements.cost.value='22.55';vb.click();ck(posts[2].body.request_key!==posts[1].body.request_key&&posts[2].body.data.cost_paise===2255,'changed estimate reused key');
posts[2].resolve({ticket_id:73});await wait(25);ck(v.textContent.includes('Ticket #73')&&vb.disabled,'missing estimate acknowledgement');
date.value='2026-12-23';choose('55');choose('56');choose('55');lookups[2].reject(Error('Could not load team'));await wait(25);
const retry=t.querySelector('[data-template-team-retry]');
ck(retry&&btn.disabled&&date.value==='2026-12-23','team retry absent or date lost');
lookups[0].resolve(member(70));lookups[1].resolve(member(71));await wait(25);
ck(retry.isConnected&&!owners.querySelector('select'),'stale team overwrote failed current one');
retry.click();ck(lookups[3].path.endsWith('project_id=55'),'retry wrong project');lookups[3].resolve(member(41));await wait(25);
const owner=owners.querySelector('[data-owner=survey]');
ck(owner&&owner.options[1].value==='41'&&!btn.disabled&&date.value==='2026-12-23','retry did not restore right team/submit');
owner.value='41';change(owner);btn.click();btn.click();ck(posts.length===4&&posts[3].body.data.owners.survey===41,'template double click or lost owner');
posts[3].reject(Error('lost response'));await wait(25);btn.click();ck(posts.length===5&&posts[3].body.request_key===posts[4].body.request_key,'template retry used new key');
posts[4].resolve({ticket_id:74});await wait(25);ck(t.textContent.includes('Ticket #74'),'missing template acknowledgement');
p.textContent='PASS '+screen.width;
})().catch(e=>p.textContent='FAIL '+e.message);
</script>"""


@pytest.mark.parametrize('width', [360, 390])
def test_project_forms_recover_on_phone(browser, width):
    static = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
    source = HTML
    for name in ('project_delivery.js', 'project_ops.js'):
        code = (static / name).read_text()
        source = source.replace(f'<script src="{name}"></script>', f'<script>{code}</script>')
    with browser.new_context(viewport={'width': width, 'height': 820}, has_touch=True, is_mobile=True) as ctx:
        page = ctx.new_page()
        page.set_content(source)
        expect(page.locator('#result')).to_have_text(f'PASS {width}')


def test_variation_replay_keeps_one_approval_ticket(admin):
    project, _ = project_with_tasks(admin, 0, 'Fictional Walnut')
    pid = project['id']
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional scope adjustment',
        'task_type': 'scope_change', 'type_fields': {'reason': 'Fictional owner request'},
    }).json()
    data = {'project_id': pid, 'task_id': task['id'], 'revision': 0,
            'delta_paise': -12537, 'cost_paise': 2254, 'base_paise': None}
    payload = {'kind': 'work_variation', 'data': data, 'request_key': 'fict-variation-retry-001'}
    path = f'/api/projects/{pid}/page'

    def journal_count():
        with SessionLocal() as db:
            return db.scalar(select(func.count()).select_from(GLJournal))

    before = journal_count()
    first = write(admin, 'post', '/api/work/propose', payload)
    replay = write(admin, 'post', '/api/work/propose', payload)
    assert first.status_code == replay.status_code == 200, (first.text, replay.text)
    ticket = first.json()['ticket_id']
    assert replay.json()['ticket_id'] == ticket and replay.json()['repeat']
    assert admin.get(path).json()['data']['money']['variations'] == []
    accepted = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {'confirmed': []})
    assert accepted.status_code == 200, accepted.text
    updated = admin.get(path).json()
    assert len(updated['data']['money']['variations']) == 1
    assert updated['project']['contract_value_paise'] is None
    assert journal_count() == before
