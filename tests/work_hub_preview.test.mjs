import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../studioos/static/work_mgmt.js', import.meta.url), 'utf8');
function render(api) {
  const context = {api, state:{session:1,user:{username:'fictional'}}, document:{addEventListener(){}},
    esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;'), dayText:v=>v};
  runInNewContext(source.slice(source.indexOf('const WM_WORDS'),source.indexOf('function wmStatusSelect')) +
    source.slice(source.indexOf('const WM_EDIT'),source.indexOf('function wmEditValue')) +
    source.slice(source.indexOf('function wmPreviewControl')),context);
  return context;
}
const proof = {project:'Fictional', register:'milestones', record_id:1, item_id:7, fingerprint:'abc',
  saved:{title:'Bench', start_date:'2027-02-01',target_date:'2027-02-06',progress_pct:10},
  proposed:{title:'Bench', start_date:'2027-02-01',target_date:'2027-02-08',progress_pct:30},
  dependencies:[{id:3,title:'<script>',target_date:'2027-02-14',relation:'successor'}]};

test('schedule compares two ranges and escapes dependency labels without suggesting rescheduling',()=>{
  const html=render().wmPreviewGraphic(proof);
  assert.equal(html.match(/class="wm-range"/g).length,3);
  assert.match(html,/Linked #3/);
  assert.match(html,/Linked milestones · unchanged/);
  assert.match(html,/2027-02-06.*2027-02-08/s);
  assert.match(html,/&lt;script>/);
  assert.doesNotMatch(html,/<script>|style=|<button/);
});
test('drawing uses only positive document IDs, not external URLs; RFI and BOQ use the saved units',()=>{
  const {wmPreviewGraphic:view}=render();
  const drawing={drawing_no:'D2',revision:'R1',status:'draft',title:'Fictional',document_id:8};
  const html=view({...proof,register:'drawings',saved:drawing,proposed:{...drawing,revision:'R2',document_id:'javascript:bad'}});
  assert.match(html,/href="\/api\/documents\/8\/file"/);
  assert.doesNotMatch(html,/href="javascript/);
  assert.match(html,/R1.*R2/s);
  const boq=view({...proof,register:'boq',saved:null,proposed:{description:'Panel',planned_qty:8,completed_qty:9,unit:'sqm'}});
  assert.match(boq,/9 \/ 8 sqm/);
  assert.match(boq,/max="8" value="8"/);
  assert.match(view({...proof,register:'rfis',saved:null,proposed:{rfi_no:'F-1',title:'Fictional',due_date:'2027-01-01'}}),/F-1/);
});
test('reopening a preview ignores old responses, changed fingerprints and account switches',async()=>{
  const requests=[];
  const ctx=render((path,opts)=>new Promise(resolve=>requests.push({path,opts,resolve})));
  const body={innerHTML:''}, panel={open:true,isConnected:true,querySelector:()=>body,
    dataset:{ticket:'2',wmPreview:'7',fingerprint:'abc'}};
  const first=ctx.wmLoadPreview(panel), second=ctx.wmLoadPreview(panel);
  assert.equal(requests[0].path,'/api/tickets/2?preview_item=7');
  assert.equal(requests[0].opts.cache,'no-store');
  requests[1].resolve({...proof,fingerprint:'edited'}); await second;
  requests[0].resolve(proof); await first;
  assert.equal(body.innerHTML,'');
  assert.match(body.textContent,/draft changed/);
  const third=ctx.wmLoadPreview(panel);
  ctx.state.session=99;
  requests[2].resolve(proof); await third;
  assert.equal(body.innerHTML,'');
});
test('closed proposals have no preview action',()=>{
  const item={item_type:'work_hub_change',status:'pending',review_fingerprint:'abc',after:{register:'boq'}};
  const {wmPreviewControl:control}=render();
  assert.match(control(item,1),/Preview BOQ/);
  assert.equal(control({...item,status:'rejected'},1),'');
  assert.equal(control({...item,revision:{status:'expired'}},1),'');
});
