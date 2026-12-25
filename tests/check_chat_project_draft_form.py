"""Ask Studio project draft company edits never create a second request."""
from pathlib import Path

import pytest
from playwright.sync_api import expect
from .check_screens_smoke import browser  # noqa: F401

HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><main id=cx><div id=cards></div></main><pre id=result>WAIT</pre>
<script>
const $=id=>document.getElementById(id), esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;');
function render(){}function refresh(){}function notify(){}function friendlyValue(){return null}function dayText(x){return x}function isAdmin(){return true}
const state={view:'assistant',session:'fictional',sessionId:'thread',messages:[],thinking:false}, calls=[];
const item={id:23,item_type:'create_project',status:'pending',title:'Create project',revision:{id:'fixture-draft',version:1,status:'open'},
 after:{name:'Fictional project',location:'South'},
 fields:[{key:'name',label:'Project name',type:'text',display:'Fictional project',raw:'Fictional project'},
 {key:'location',label:'Location',type:'text',display:'South',raw:'South'},
 {key:'company_id',label:'Company',choices:[{value:1,label:'North Studio'},{value:2,label:'South Studio'}],display:'Not set',raw:null,marker:'missing'}]};
const card={id:57,status:'pending',can_approve:true,items:[item]};
state.messages=[{role:'assistant',card}]; let stale=true, history=null;
async function api(url,opt){
 calls.push({url,method:opt?.method,body:opt?.body?JSON.parse(opt.body):null});
 if(url.endsWith('/fixture-draft'))return {can_edit:true,kind:'create_project',ticket_id:57,ticket_item_id:23,version:1};
 if(url.endsWith('/fixture-draft/edit')){
  if(stale){stale=false;throw Error('This draft is now version 2. Review the latest draft.')}
  history=structuredClone(card);const row=history.items[0];row.revision.version=2;row.after.company_id=2;
  Object.assign(row.fields[2],{display:'South Studio',raw:2,marker:'edited'});return {version:2};
 }
 if(url.endsWith('/history/thread'))return {card:history,messages:[]};
 throw Error('Unexpected endpoint '+url);
}
</script><script src=chat.js></script><script>
const p=$('result'), wait=()=>new Promise(r=>setTimeout(r,70)),ck=(v,m)=>{if(!v)throw Error(m)};
render=()=>$('cards').innerHTML=cxCard(state.messages[0].card,[]);
(async()=>{
render();
$('cards').querySelector('[data-action="cx-open-form"]').click();await wait();
const form=document.querySelector('dialog form'),s=form.elements.company_id;
ck(s.value===''&&s.options[2].text==='South Studio','company default or label wrong');
s.value='2';form.requestSubmit();await wait();
ck(form.isConnected&&s.value==='2'&&form.querySelector('[role=alert]').textContent.includes('version 2'),'stale edit discarded input or left no feedback');
form.closest('dialog').close(); await wait();
$('cards').querySelector('[data-action="cx-open-form"]').click(); await wait();
const nextForm=document.querySelector('dialog form');
nextForm.elements.company_id.value='2';nextForm.requestSubmit();await wait();
const edits=calls.filter(c=>c.method==='POST');
ck(edits.length===2&&edits.every(c=>c.url==='/api/ai/drafts/fixture-draft/edit'),'a new project or wrong draft was submitted');
ck(edits.every(c=>c.body.expected_version===1&&JSON.stringify(c.body.changes)==='{"company_id":2}'),'wrong field, company ID, or version');
ck(state.messages[0].card.id===57&&state.messages[0].card.items[0].id===23&&$('cards').textContent.includes('South Studio'),'original card not refreshed');
const legacy=structuredClone(card);delete legacy.items[0].revision;legacy.items[0].fields[2].raw=2;
const div=document.createElement('div');div.innerHTML=cxCard(legacy,[]);
ck(!div.querySelector('[data-action="cx-open-project-panel"]')&&div.querySelector('[data-action="cx-open-form"]').dataset.item==='23','legacy still starts a new request');
p.textContent='PASS '+screen.width;
})().catch(e=>p.textContent='FAIL '+e.message);
</script>"""


@pytest.mark.parametrize('width', [360, 390])
def test_project_chat_draft_edits_original_card(browser, width):
    static = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
    parts = [(static / name).read_text() for name in ('format.js', 'fields.js', 'compactform.js')]   # what the pop-up form is built from
    for name, helper in (('forms.js', 'function checkEntryForm('), ('taskpanel.js', 'function tpPriorityToneClass('),
                         ('taskpanel.js', 'function tpDueInfo(')):
        text = (static / name).read_text()
        start = text.index(helper)
        parts.append(text[start:text.index('\n}\n', start) + 3])
    parts.append("function localTodayIso(){return '2026-11-10'}")
    parts.append((static / 'chat.js').read_text())
    source = HTML.replace('<script src=chat.js></script>', ''.join(f'<script>{part}</script>' for part in parts))
    with browser.new_context(viewport={'width': width, 'height': 820}, has_touch=True, is_mobile=True) as ctx:
        page = ctx.new_page()
        page.set_content(source)
        expect(page.locator('#result')).to_have_text(f'PASS {width}')


from sqlalchemy import select
from studioos.db import ApprovalTicketItem, Project, SessionLocal
from studioos.ai_turn_models import AiDraft
from tests.conftest import write
from tests.test_ai_drafts_store import register, v2

def test_change_company_on_same_project_draft(v2, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_APPROVE', 'true')
    name='Fictional Draft Villa'
    for label in ('Fictional North Studio','Fictional South Studio'):
        setup=write(v2,'post','/api/universal/proposals',{'kind':'finance_setup','evidence':'Fictional setup',
              'data':{'state_code':'29','entity_name':label,'expense_code':'5000','ap_code':'2000','bank_code':'1000','bank_name':'Fictional Bank','bank_masked':'XXXX1234'}})
        assert setup.status_code==200,setup.text
        resp=write(v2,'post',f"/api/tickets/{setup.json()['ticket_id']}/approve-and-save",{'confirmed':[]})
        assert resp.status_code==200,resp.text
    opts=v2.get('/api/projects/form-options').json()['companies']
    company=next(c for c in opts if c['name']=='Fictional South Studio')
    first_company=next(c for c in opts if c['name']=='Fictional North Studio')
    proposed=write(v2,'post','/api/tickets/proposals',{'kind':'create_project','data':{'name':name,'location':'Original location','company_id':first_company['id']},'evidence':'Fictional project'})
    assert proposed.status_code==200,proposed.text
    ids=proposed.json()
    did=register(ids['item_id'])
    with SessionLocal() as db: sid=db.get(AiDraft,did).session_id
    old=v2.get(f'/api/chat/history/{sid}').json()
    assert old['card']['id']==ids['ticket_id']
    revision=write(v2,'post',f'/api/ai/drafts/{did}/edit',{'expected_version':1,'changes':{'company_id':company['id']}})
    assert revision.status_code==200,revision.text
    assert revision.json()['version']==2
    hist=v2.get(f'/api/chat/history/{sid}').json()
    assert hist['card']['id']==ids['ticket_id']
    item=next(row for row in hist['card']['items'] if row['id']==ids['item_id'])
    assert item['after']['company_id']==company['id'] and item['after']['location']=='Original location'
    field=next(f for f in item['fields'] if f['key']=='company_id')
    assert field['display']==company['name'],field
    stale=write(v2,'post',f'/api/ai/drafts/{did}/edit',{'expected_version':1,'changes':{'description':'Stale'}})
    assert stale.status_code==409,stale.text
    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.name==name)) is None
    approved=write(v2,'post',f'/api/ai/drafts/{did}/approve',{'version':2})
    assert approved.status_code==200,approved.text
    with SessionLocal() as db:
        p=db.scalars(select(Project).where(Project.name==name)).one()
        assert p.company_id==company['id']
        assert len(db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ids['ticket_id'])).all())==1
