'use strict';
const state={user:null,approvals:{costs:[],payments:[]},agents:{agents:[],hooks:[],write_events:0,chat_messages:0,context_summaries:0},users:[],view:'overview', tickets:[], ticketDetail:null, newTypes:[], newTypeDetail:null, newTypeDashboard:null, newTypeWorkflowResult:null, projects:[],summary:null,budgets:[],tasks:[],costs:[],activity:[],settings:null,docs:[],site:[],suggestions:[],messages:[],sessionId:sessionStorage.getItem('studioos-chat-id')||''};
const $=id=>document.getElementById(id);
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function accountName(a){return String(a?.name||a?.code||'').trim();}   // an account as people know it: its name, not its code
// With its number in front when the studio gave it one. A name made by the program (CASH, STAFF_OWED_8) is never shown.
function accountLabel(a){const code=String(a?.display_code||a?.code||'').trim();return /^\d[\d./-]*$/.test(code)?`${code} · ${accountName(a)}`:accountName(a);}
function text(s){return esc(s).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');}
function inr(n){const v=Number(n||0),a=Math.abs(v);return (v<0?'-₹':'₹')+a.toLocaleString('en-IN',{minimumFractionDigits:Math.round(a*100)%100?2:0,maximumFractionDigits:2});}
function time(s){if(!s)return '';const raw=String(s).trim();const iso=/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(raw)?raw.replace(' ','T')+'Z':raw;let d=new Date(iso);return Number.isNaN(d.getTime())?s:d.toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short',timeZone:studioZone()}).replace('Sept','Sep');}
function csrf(){return decodeURIComponent(document.cookie.split('; ').find(x=>x.startsWith('studioos_csrf='))?.split('=')[1]||'');}
function hasFinance(){return roleIn('MONEY_READ_ROLES');}
function isApprover(){return roleIn('APPROVER_ROLES');}
function isAdmin(){return state.user?.role==='admin';}
function studioZone(){return (state&&state.facts&&state.facts.time_zone)||'Asia/Kolkata';}   // the Studio time zone setting, served by /api/studio-facts
function studioGreeting(){const h=Number(new Intl.DateTimeFormat('en-GB',{timeZone:studioZone(),hour:'2-digit',hourCycle:'h23'}).format(new Date()));return h<12?'Good morning':h<17?'Good afternoon':'Good evening';}   // the one greeting, by the Studio's clock (the server's My work brief uses the same zone), never the device's
function localTodayIso(){try{return new Intl.DateTimeFormat('en-CA',{timeZone:studioZone(),year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());}catch(e){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}}   // the studio's day, the same day the server's books use, wherever the browser is
function dayText(iso){const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso??'').trim());if(!m)return String(iso??'');return new Date(Date.UTC(+m[1],+m[2]-1,+m[3])).toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).replace('Sept','Sep');}   // 2026-11-10 -> 10 Nov 2026, for reading; forms and files keep the ISO date
function localMonthIso(){return localTodayIso().slice(0,7);}
function gstRatesBps(){return (state.facts&&state.facts.gst_rates_bps)||[0,500,1200,1800,2800];}   // the server's one GST list (tax_engine.GST_RATES_BPS); the fallback is only for the first moment before it loads
function gstRateOptions(selected){const list=gstRatesBps().slice();const cur=Number(selected);if(Number.isInteger(cur)&&!list.includes(cur))list.push(cur);return list.sort((a,b)=>a-b).map(b=>`<option value="${b}"${b===cur?' selected':''}>${b/100}%</option>`).join('');}
function defaultGstRateBps(){const b=Number(state.facts&&state.facts.default_gst_rate_bps);return Number.isInteger(b)?b:1800;}   // the server's DEFAULT_GST_RATE_BPS
function tdsSections(){return (state.facts&&state.facts.tds_sections)||[];}   // the server's one TDS list (tax_engine.TDS_SECTIONS)
function tdsSectionOptions(selected,withRates){return '<option value="">None</option>'+tdsSections().map(s=>`<option value="${esc(s.code)}"${s.code===selected?' selected':''}>${esc(s.label)}${withRates?', '+esc(s.rate):''}, section 393 (earlier ${esc(s.code.replace('_TECH',''))})</option>`).join('');}
function defaultTermsDays(){const d=Number(state.facts&&state.facts.default_payment_terms_days);return Number.isInteger(d)?d:30;}   // the server's DEFAULT_PAYMENT_TERMS_DAYS
function closedTaskStatuses(){return (state.facts&&state.facts.closed_task_statuses)||['done','closed','cancelled'];}   // the server's CLOSED_TASK_STATUSES
// A name a person typed, turned into the short key the server stores. A few random letters keep two of the same name apart.
function plainFieldKey(text){let k=String(text||'').toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'').slice(0,50);if(!/^[a-z]/.test(k)||k.length<2)k='item_'+k;if(/^(system|finance|gl|audit|ticket|approval)(_|$)/.test(k)||['project_id','id','status','created_at','deleted_at','source_ticket_id','record_type','reference','version'].includes(k))k='our_'+k;return k.replace(/_+$/,'');}
function plainKey(text,fallback){return plainFieldKey(String(text||'').trim()||fallback)+'_'+Math.random().toString(36).slice(2,6).padEnd(4,'0');}
function taskPriorities(){return (state.facts&&state.facts.task_priorities)||[];}   // the server's TASK_PRIORITIES, lowest first
function studioProjectTypes(){return (state.facts&&state.facts.project_types)||[];}   // the server's PROJECT_TYPES
function taskIsClosed(t){return t&&(t.is_closed??closedTaskStatuses().includes(String(t.status||'').toLowerCase()));}
function studioFyStart(){const [y,m]=localTodayIso().split('-').map(Number);return m>=4?y:y-1;}   // the financial year (April to March) the studio's today falls in
async function api(path,opts={}){
 const session=state.session;
 const method=(opts.method||'GET').toUpperCase();
 const headers={'Content-Type':'application/json',...(opts.headers||{})};
 if(!['GET','HEAD'].includes(method)){headers['X-CSRF-Token']=csrf();headers['X-StudioOS-Checks']=opts.checked||'ask';}   // this screen can ask "send anyway?" (send_checks.py)
 const timeoutMs=Number(opts.timeoutMs||25000);
 const ctrl=typeof AbortController==='function'&&!opts.signal?new AbortController():null;
 const timer=ctrl?setTimeout(()=>ctrl.abort(),timeoutMs):null;
 let r;
 try{r=await fetch(path,{credentials:'same-origin',...opts,headers,...(ctrl?{signal:ctrl.signal}:{})});}
 catch(error){
  // F18: a lost response does not prove a save failed; a read can simply be retried.
  const readOrAuth=['GET','HEAD'].includes(method)||path.startsWith('/api/auth/');
  if(error?.name==='AbortError'&&ctrl?.signal?.aborted)throw new TypeError(readOrAuth?'The server took too long to respond. Check your connection and try again.':'The connection timed out. The change may already be saved, so refresh before you try again.',{cause:error});
  if(!(error instanceof TypeError))throw error;
  throw new TypeError(readOrAuth?'Check your connection and try again.':'The connection failed. The change may already be saved, so refresh before you try again.',{cause:error});
 }finally{if(timer)clearTimeout(timer);}
 if(r.ok&&!['GET','HEAD'].includes(method))state.savedStamp=r.headers?.get?.('X-StudioOS-Change')||null;   // freshen.js: what this save left as the newest change
 const data=r.ok && opts.responseType==='pdf' ? await r.blob() : await r.json().catch(()=>({}));
 if(session!==state.session)throw new DOMException('', 'AbortError');
 if(r.status===401&&state.user){showLogin('Your session ended. Sign in again.');throw new DOMException('', 'AbortError');}
 if(r.ok && opts.responseType==='pdf' && data.type.split(';')[0]!=='application/pdf')throw new Error('No PDF was returned. Try again.');
 if(r.status===409&&Array.isArray(data.check_first)&&!opts.checked){
  if(await askSendAnyway(data.check_first))return api(path,{...opts,checked:data.check_token});
  throw new DOMException('', 'AbortError');   // the person chose Go back: the form stays as it was
 }
 if(!r.ok){const err=new Error(plainRequestError(r.status,data.detail));err.status=r.status;err.data=data;throw err;}
 return data;
}
const VIEW_DATA={documents:['documents'],agents:['agents']};   // loaded only when that screen is open, so every refresh is lighter
// Approvals asks the server for what is waiting (200 a page), so a request older than the newest 100 of all requests still shows.
const TICKET_PAGE=100,DECISION_PAGE=200;
function ticketPageKey(){if(state.view==='approvals')return `tickets?limit=${DECISION_PAGE}&offset=${state.ticketPageOffset||0}&waiting=true`;const f=state.ticketFilter;const q=f==='pending'?'&waiting=true':(f==='approved'||f==='rejected')?`&status=${encodeURIComponent(f)}`:'';const words=(state.ticketWords||'').trim();return `tickets?limit=${TICKET_PAGE}&offset=${state.ticketPageOffset||0}${q}${words?'&q='+encodeURIComponent(words):''}`;}
function refreshKeys(){if(state.mustSetup2fa)return ['auth/2fa'];return ['auth/2fa','studio-facts','projects',...(roleIn('APPROVER_ROLES')?['projects/form-options']:[]),'summary','tasks','settings','site-reports','work-queue',ticketPageKey(),'new-types/inbox',...(hasFinance()?['budgets','activity']:[]),...(isAdmin()?['users','system/data-safety']:[]),...(VIEW_DATA[state.view]||[]).filter(k=>k!=='agents'||isApprover()),...(state.view==='documents'&&isApprover()?['documents/categories']:[])];}
let _refreshSeq=0;
async function refresh(){
 if(!state.user)return;
 const gen=state.session, seq=++_refreshSeq;
 const keys=refreshKeys();
 if(state.home){state.home.data=null;state.home.failed=false;}
 const results=await Promise.allSettled(keys.map(k=>api('/api/'+k)));
 if(gen!==state.session||seq!==_refreshSeq)return;
 state.refreshFailed=failedKeys(results,keys);
 const aliases={'documents':'docs','projects/form-options':'projectFormOptions','site-reports':'site','schema-suggestions':'suggestions','new-types/inbox':'newTypes','work-queue':'workQueue','auth/2fa':'twoFactor','system/data-safety':'safety','documents/categories':'docCategories','studio-facts':'facts'};
 results.forEach((result,index)=>{
  const key=keys[index], resource=key.split('?')[0];
  if(resource==='tickets'&&key!==ticketPageKey())return;
  if(result.status==='fulfilled'){
   state[aliases[resource]||resource]=result.value;
   if(resource==='tickets')state.loadedTicketPage=key;
  }else console.warn('Load failed',key,result.reason);
 });
 render();
 await restoreTyping();
}
function notify(message,error=false,pendingTicket=null,action=null){if(!message||!state.user)return;const node=document.createElement('div');node.className='toast'+(error?' error':'');node.setAttribute('role',error?'alert':'status');const text=document.createElement('span');text.textContent=plainChangeCopy(message);node.appendChild(text);
 // A message that names a change request ("change request #12 ...") gets a Review button that opens it, for people who can open change requests.
 if(!action&&!error&&!pendingTicket){const named=/(?:change request|ticket)\s*#(\d+)/i.exec(String(message));const working=document.querySelector('dialog[open]')||(typeof SENSE_DRAWER!=='undefined'&&SENSE_DRAWER.open);   // never put a button over a panel someone is working in
  if(named&&!working&&typeof navCanOpen==='function'&&navCanOpen('tickets')){const id=Number(named[1]);action={label:'Review',run:()=>openTicketReview(id)};}}
 // An optional next step, e.g. {label:'Review', run:()=>...}: a real button inside the message (uikit.js keeps the message while you point at it)
 if(action&&action.label&&typeof action.run==='function'){const go=document.createElement('button');go.type='button';go.className='toast-action';go.textContent=action.label;go.addEventListener('click',()=>{if(typeof uiToastLeave==='function')uiToastLeave(node);else node.remove();action.run();});node.insertBefore(go,node.children[1]||null);}
 // An error stays until the person closes it. A message with a button waits longer than most, so it can be closed too.
 if(error||node.querySelector('.toast-action')){const close=document.createElement('button');close.type='button';close.className='toast-close';close.setAttribute('aria-label','Close this message');close.textContent='×';close.addEventListener('click',()=>{if(typeof uiToastLeave==='function')uiToastLeave(node);else node.remove();});node.appendChild(close);}
 if(pendingTicket)node.dataset.pendingTicket=String(pendingTicket);
 const host=$('toasts');
 try{if(host.showPopover){if(host.matches(':popover-open'))host.hidePopover();host.showPopover();}}catch{}   // re-shown each time so it sits above an open dialog (a modal dialog hides ordinary page content, errors included)
 if(typeof uiToastAdd==='function'){uiToastAdd(node);return;}   // the stack, timer and swipe live in uikit.js
 host.appendChild(node);if(!error)setTimeout(()=>node.remove(),4200);
}
// Open one change request for review from anywhere (used by a message's Review button).
// What to do next after a save: a new project can be opened straight from the message.
function savedNext(result){const made=(result?.committed_records||[]).find(row=>row.type==='project');return made?{label:'Open the project',run:()=>openProject(made.id)}:null;}
// What to look at before approving, in the words the chat card uses. Several names that look alike make one line, not one each.
function flagLines(flags){const alike=/^(possible[_ ]duplicate|near_match)/i, all=(flags||[]).map(String), twins=all.filter(f=>alike.test(f)).map(f=>f.replace(/^[^:]*:\s*/,'').replace(/^same phone( number)?$/,'the same phone number'));
 const rest=all.filter(f=>!alike.test(f)).map(f=>typeof humanFlag==='function'?humanFlag(f):f.replaceAll('_',' ')).map(plainChangeCopy).map(f=>f.charAt(0).toUpperCase()+f.slice(1));
 return [...(twins.length?[`Looks like something already entered: ${twins.slice(0,3).join(', ')}${twins.length>3?` and ${twins.length-3} more`:''}`]:[]),...rest];}
async function openTicketReview(id){const gen=state.session;await switchView('tickets');if(gen!==state.session||state.view!=='tickets')return;try{state.ticketDetail=await api('/api/tickets/'+Number(id));if(gen!==state.session)return;render();document.getElementById('ticketReview')?.scrollIntoView();}catch(err){notify(err.message,true);}}
const TYPING_KEY='studioos-kept-typing';
function typingToKeep(username,chatText,dialogType,dialogValues,requestKey,chatContext){const hasValues=dialogValues&&Object.values(dialogValues).some(v=>String(v||'').trim());const chat=String(chatText||'').trim()?String(chatText):'';const filePending=chatContext?.attachmentPending===true;if(!chat&&!hasValues&&!filePending)return null;return {user:username,chat,chatContext:chat||filePending?chatContext:null,dialogType:hasValues?dialogType:'',dialogValues:hasValues?dialogValues:{},requestKey:hasValues?requestKey:''};}
function keepTyping(){try{if(!state.user)return;const form=$('entryForm'),d=$('entryDialog');const open=d&&d.open&&form&&['project','task','cost','payment','site','siteexpense'].includes(d.dataset.type);const chatContext=typeof cxComposerContext==='function'?cxComposerContext():null;if(chatContext)chatContext.attachmentPending=!!(state.attachments?.length||state.cxPendingFileReminder);const kept=typingToKeep(state.user.username,$('chatInput')?.value,open?d.dataset.type:'',open?Object.fromEntries(new FormData(form).entries()):{},open?d.dataset.requestKey:'',chatContext);if(kept){if((kept.chat||kept.chatContext?.attachmentPending)&&typeof cxStoreComposer==='function')cxStoreComposer();sessionStorage.setItem(TYPING_KEY,JSON.stringify(kept));}}catch(e){}}   // so sign-out recovery is limited to this person, tab, conversation and project
async function restoreTyping(){
 try{
  const raw=sessionStorage.getItem(TYPING_KEY);
  if(!raw||!state.user)return;
  const kept=JSON.parse(raw), session=state.session;
  if(kept.user!==state.user.username){sessionStorage.removeItem(TYPING_KEY);return;}
  sessionStorage.removeItem(TYPING_KEY);
  let restored=false;
  if(kept.dialogType){
   await modal(kept.dialogType);
   if(state.session!==session)return;
   const dialog=$('entryDialog'), form=$('entryForm');
   if(dialog.open&&dialog.dataset.type===kept.dialogType){
    for(const [key,value] of Object.entries(kept.dialogValues||{})){
     const field=form.elements[key];
     if(field&&field.type!=='file'&&field.type!=='hidden'&&(field.tagName!=='SELECT'||Array.from(field.options).some(option=>option.value===value)))field.value=value;
    }
    syncNewProjectClient(form);
    if(kept.requestKey)dialog.dataset.requestKey=kept.requestKey;
    restored=true;
   }
  }
  if((kept.chat||kept.chatContext?.attachmentPending)&&kept.chatContext&&typeof cxComposerContext==='function'){
   const context=cxComposerContext();
   if(context&&context.tab===kept.chatContext.tab&&context.projectId===kept.chatContext.projectId){
    state.sessionId=kept.chatContext.sessionId==='new'?'':kept.chatContext.sessionId;
    try{if(state.sessionId)sessionStorage.setItem('studioos-chat-id',state.sessionId);else sessionStorage.removeItem('studioos-chat-id');}catch(e){}
    if(typeof cxRestoreComposer==='function')cxRestoreComposer();
    if(!String(state.draftText||'').trim())state.draftText=kept.chat;
    if(kept.chatContext.attachmentPending)state.cxPendingFileReminder=true;
    if(typeof cxStoreComposer==='function')cxStoreComposer();
    const input=$('chatInput');if(input)input.value=state.draftText;
    restored=true;
   }
  }
  if(restored)notify('Welcome back. What you were typing has been kept.');
 }catch(e){}
}
function head(title,subtitle,buttonLabel='',action=''){if(action==='project'&&!roleIn('APPROVER_ROLES'))buttonLabel='';if(action==='cost'&&!hasFinance())buttonLabel='';if(action==='site'&&!roleIn('SITE_EXPENSE_ROLES'))buttonLabel='';if(action==='task'&&!roleIn('VIEW_PROPOSER_ROLES'))buttonLabel='';if(action==='index-nas'&&!isApprover())buttonLabel='';
 const mode = action === 'project' ? 'projects' : action === 'task' ? 'tasks' : '';
 const shortcut = mode && typeof automationShortcut === 'function' ? automationShortcut(mode) : '';
 const primary = buttonLabel ? `<button class="btn btn-primary" data-action="${esc(action)}">+ &nbsp;${esc(buttonLabel)}</button>` : '';
 return `<div class="headline"><div><h1>${esc(title)}</h1><div class="subhead">${esc(subtitle)}</div></div>${shortcut ? `<div class="ops-actions">${shortcut}${primary}</div>` : primary}</div>`;}
function statusWords(status){return ({pending:'Waiting for approval',draft:'Draft',approved:'Approved',rejected:'Rejected',replaced:'Replaced by a newer submission',withdrawn:'Taken back',returned:'Returned for correction',committed:'Saved',reversed:'Undone',in_review:'In review',approved_design_only:'Design approved',done:'Done',open:'Open'})[status]||String(status||'').replaceAll('_',' ');}   // plain words for a status
// F7: a submission closed because a newer one took its place (the server's SUPERSEDED_REVIEW_NOTE) is not a refusal.
function isReplacedItem(item){return item?.status==='rejected'&&item.note==='Replaced by a newer submission for review.';}
// F21: a request that has not been decided is waiting for approval, whatever its stored draft state is called.
function ticketStatusWords(status){return statusWords(status==='draft'||status==='in_review'?'pending':status);}
// F21: one colour meaning everywhere. Green is saved or approved, amber is waiting, red is refused, grey is closed without a result.
function ticketTone(status){return ({committed:'good',approved:'good',rejected:'critical',reversed:'gray',replaced:'gray',withdrawn:'gray'})[status]||'warn';}
function pill(label,variant=''){return `<span class="tag ${variant}">${esc(label)}</span>`;}
function empty(icon,title,caption,action){const btn=action&&action.label&&action.view?`<div class="empty-action"><button type="button" class="btn btn-secondary btn-sm" data-view="${esc(action.view)}">${esc(action.label)}</button></div>`:'';return `<div class="empty"><div class="empty-big">${icon}</div><strong>${esc(title)}</strong><br>${esc(caption)}${btn}</div>`;}
// A company setup somebody already sent: say so everywhere, so the owner does not send a second one that can never be approved.
function companySetupWaiting(){return (state.tickets||[]).find(t=>!['committed','reversed','rejected','withdrawn','replaced'].includes(t.review_status||t.status)&&(t.items||[]).some(i=>i.item_type==='finance_setup'&&['pending','approved'].includes(i.status)));}
function companySetupWaitingHtml(t){return `<h3>Your company setup is waiting for approval</h3><p>${esc(requestTitle(t))}. ${esc(requestBy(t))}. Money opens as soon as it is approved.</p><button type="button" class="btn btn-primary" data-action="open-ticket" data-open-inbox data-id="${Number(t.id)}">Open the request</button>`;}
// A project or a bill needs a company. Say where that stands and go there: to the request that waits, or to the form.
function companyNeeded(){const t=companySetupWaiting();if(!isAdmin()){notify(t?'The company setup is waiting for approval. Try again once the owner has approved it.':'Ask the owner to set up the company first.',true);return;}
 if(t){notify('Your company setup is waiting for approval. Approve it first.',false,null,{label:'Open the request',run:()=>openTicketReview(Number(t.id))});return;}
 notify('Set up your company first.');switchView('ledger');Promise.resolve(uFinanceReady).then(()=>document.querySelector('[data-u="setup-finance"]')?.click());}
function companyFirst(label='Open Accounting & setup'){const t=companySetupWaiting();return t?`<div class="empty">${companySetupWaitingHtml(t)}</div>`:empty('₹','Set up your company first','Add the company and its bank account once. Then this screen fills in.',{label,view:'ledger'});}
function financial(){const s=state.summary||{costs:{actual:0,commitments:0,known_costs:0},total_budget:0};return `<div class="financial-strip"><div class="financial-tile"><div class="label">Approved project budgets</div><div class="num">${inr(s.total_budget)}</div><small>Across all projects</small></div><div class="financial-tile"><div class="label">Incurred costs</div><div class="num">${inr(s.costs.actual)}</div><small>Expenses and supplier bill costs</small></div><div class="financial-tile"><div class="label">Purchase commitments</div><div class="num">${inr(s.costs.commitments)}</div><small>Orders not in expenses</small></div><div class="financial-tile"><div class="label">Expenses and orders</div><div class="num">${inr(s.costs.known_costs)}</div><small>Expenses + commitments</small></div></div>`;}
function projectRows(limit=0) {
 const rows = limit ? state.budgets.slice(0,limit) : state.budgets;
 if (!rows.length) return empty('▤','No projects yet','Create a project to get started.');
 return '<div class="table-wrap"><table class="data-table budget-table"><thead><tr><th>Project</th><th>Stage</th><th>Approved budget</th><th>Expenses and orders</th><th>Budget used</th><th>Headroom</th></tr></thead><tbody>'+rows.map(p=>
  '<tr><td data-label="Project"><strong>'+esc(p.name)+'</strong><div class="muted">'+esc(p.client||'No client')+'</div></td><td data-label="Stage">'+(typeof homeStage==='function'?'<div class="hm-stage-cell">'+homeStage(p.stage)+'</div>':pill(p.stage,'gray'))+
  '</td><td data-label="Approved budget">'+(p.budget_undecided?'<span class="muted">Not decided</span>':inr(p.budget))+'</td><td data-label="Expenses and orders">'+inr(p.known_costs)+'</td><td data-label="Budget used">'+(p.budget_undecided||!(Number(p.budget)>0)?'<span class="muted">—</span>':(pct=>'<div class="hm-spend"><strong class="'+(pct>=100?'hm-over':pct>=85?'hm-near':'')+'">'+pct+'%</strong><progress class="hm-bar'+(pct>=100?' hm-over':pct>=85?' hm-near':'')+'" max="100" value="'+Math.min(pct,100)+'" aria-label="Budget used"></progress></div>')(Math.round(Number(p.known_costs)/Number(p.budget)*100)))+'</td><td data-label="Headroom">'+(p.budget_undecided?pill('Budget not decided','gray'):pill(inr(p.remaining),p.remaining<0?'critical':'good'))+'</td></tr>'
 ).join('')+'</tbody></table></div>';
}
const ACTIVITY_BOOKKEEPING=new Set(['ticket_content_fingerprint','commit_ticket','approve_ticket_item']);   // integrity lines: kept in the Activity Log, left off Home
function activitySummary(event) {
  const ref = '#' + event.entity_id;
  if (event.action === 'ticket_content_fingerprint') return 'Approval fingerprint for request ' + ref;
  if (event.action === 'project_members') {
    return event.description.replace(/(added|removed) \[([^\]]*)\]/g, (_, action, names) =>
      action + ' ' + (names.replaceAll("'", '') || 'none'));
  }
  if (event.entity_type === 'task') {
    const task = state.tasks?.find(t => Number(t.id) === Number(event.entity_id));
    const said = event.plain || 'Task changed';
    return !task || said.includes(task.title) ? said : said + ' · ' + task.title;
  }
  return event.plain || plainChangeCopy(event.description);
}
function activityList(limit=7,everyday=false,from=state.activity) {
  const list = from.filter(a => !everyday || !ACTIVITY_BOOKKEEPING.has(a.action)).slice(0,limit);
  if (!list.length) return empty('◷','No activity','Saved actions will be recorded here.');
  return list.map(a => {
    const summary = everyday ? a.plain || plainChangeCopy(a.description) : activitySummary(a);
    const details = !everyday && summary !== a.description
      ? `<details><summary>Audit details</summary>${esc(a.description)}</details>` : '';
    const icon = {cost:'₹', task:'☑', project:'▤'}[a.entity_type] || '◷';
    return `<div class="activity-row"><div class="activity-symbol">${icon}</div><div><div class="activity-text">${esc(summary)}${details}</div><div class="activity-time">${time(a.created_at)} · ${esc(a.who || a.actor)}</div></div></div>`;
  }).join('');
}
function overview() { return homeView(); }   // Overview now lives on Home
function roleDisplayLabel(role){const map={admin:'Owner',manager:'Manager',architect:'Architect',accounts:'Accounts',site_engineer:'Site engineer',viewer:'Viewer'};return map[role]||(role?String(role).replaceAll('_',' '):'Team member');}
function draftSentMessage(approverHint){return `Sent for approval${approverHint?' to '+approverHint:''}. It is not saved yet. Find it in Inbox → Waiting.`;}
function plainStructuredValue(val){if(val===null||val===undefined||val==='')return '—';if(typeof val==='boolean')return val?'Yes':'No';if(Array.isArray(val))return val.length?val.map(plainStructuredValue).join('; '):'None';if(typeof val==='object'){const parts=Object.entries(val).filter(([,v])=>v!==null&&v!==undefined&&v!=='').map(([k,v])=>`${changeFieldLabel(k)}: ${plainStructuredValue(v)}`);return parts.length?parts.join(' · '):'—';}return String(val);}
function exportTasksCsv(){const rows=[['Task','Type','Project','Assignee','Start date','Due date','Priority','Status','Tags']];const f=state.ovFilter||{status:'all',mine:false,due:'all',sort:'due'};const me=new Set([state.user?.display_name,state.user?.username].filter(Boolean));const list=(typeof filterTaskRows==='function')?filterTaskRows(state.tasks||[],f,me):(state.tasks||[]);list.forEach(t=>rows.push([t.title||'',t.task_type_label||t.task_type||'General',t.is_personal?'Personal':(t.project||''),t.assignee||'Unassigned',t.start_date||'',t.due_date||'',t.priority||'Medium',statusWords(t.status),(t.tags||[]).join(' ')]));const cell=c=>{let s=String(c??'');const t=s.replace(/^ +/,'');if(/^[\t\r\n]/.test(s)||(/^[=+\-@]/.test(t)&&!/^-?\d+(\.\d+)?$/.test(t)))s="'"+s;return /[",\n\r]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;};const csv=rows.map(r=>r.map(cell).join(',')).join('\r\n');const blob=new Blob([csv],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`studioos-tasks-${localTodayIso()}.csv`;document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);}
function taskActions(task, canDelete) {
 const detail=`<button type="button" class="tp-act-btn" data-action="open-task-detail" data-id="${task.id}">Details</button>`;
 const complete=!task.workflow_step&&!taskIsClosed(task)?`<button type="button" class="tp-act-btn tp-act-done" data-action="complete" data-id="${task.id}" title="Mark task complete">✓ Complete</button>`:'';
 const remove=canDelete?`<button type="button" class="tp-act-btn tp-act-del" data-nw="delete-task" data-id="${task.id}" title="Delete task">Delete</button>`:'';
 const inner=complete+detail+remove;
 return inner?`<div class="tp-row-actions">${inner}</div>`:'—';
}
function customLines(list){return (list||[]).map(c=>`<div class="panel-sub">${esc(c.label)}: ${esc(c.value)}</div>`).join('');}
function tasks(){const canDelete=roleIn('APPROVER_ROLES');const canComplete=roleIn('WORK_ROLES');const canAct=canComplete||state.user?.role==='accounts';const body=typeof tpRenderTaskViews==='function'?tpRenderTaskViews(state.tasks,{context:'global',canAct,canDelete}):(state.tasks.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th>Task</th><th>Project</th><th>Assignee</th><th>Start date</th><th>Due date</th><th>Status</th>${canAct?'<th>Action</th>':''}</tr></thead><tbody>${state.tasks.map(t=>`<tr tabindex="-1" data-record-type="task" data-record-id="${Number(t.id)}"><td><strong>${esc(t.title)}</strong>${customLines(t.custom)}</td><td>${esc(t.project)}</td><td data-person="${esc(t.assignee||'')}">${esc(t.assignee||'Unassigned')}</td><td>${t.start_date?esc(t.start_date):'—'}</td><td>${t.due_date?esc(t.due_date):'—'}</td><td>${pill(statusWords(t.status),t.status==='done'?'good':'warn')}</td>${canAct?`<td>${taskActions(t,canDelete)}</td>`:''}</tr>`).join('')}</tbody></table></div>`:empty('☑','No tasks yet','Create tasks manually or by talking to AI.'));return head('Tasks','Project work and your own tasks. Finished ones are tucked away.','New task','task')+`<section class="panel"><div class="panel-head"><div><div class="panel-title">Task register</div><div class="panel-sub">${roleIn('TASK_CREATE_ROLES')?'What you add or change here is saved at once, unless it needs someone’s approval.':'Tasks you can see that are still to do.'}</div></div>${state.tasks.length?'<button type="button" class="btn btn-secondary btn-sm" data-action="export-tasks-csv">Export CSV</button>':''}</div>${body}</section>`;}
function budgets() {
 const report = state.budgetLedger?.session === state.session ? state.budgetLedger?.data : null;
 const kinds = {DIRECT_EXPENSE_POSTED:'Expense', SUPPLIER_BILL_ACCEPTED:'Supplier bill', DIRECT_BILL_POSTED:'Direct supplier bill',
  TEXT_ENTRY_POSTED:'Books entry', JOURNAL_REVERSAL:'Reversal', STAFF_CLAIM:'Staff expense'};
 const rows = report ? [
  ...(report.orders||[]).map(row=>['Purchase order',row.number,row.amount_paise]),
  ...(report.entries||[]).map(row=>[kinds[row.source_event]||'Posted entry','#'+row.journal_id,row.side==='credit'?-row.amount_paise:row.amount_paise]),
 ] : [];
 const list = report ? (rows.length ?
  '<div class="table-wrap"><table class="data-table"><thead><tr><th>Type</th><th>Reference</th><th class="num">Amount</th></tr></thead><tbody>'+
   rows.map(([type,ref,amount])=>'<tr><td>'+esc(type)+'</td><td>'+esc(ref)+'</td><td class="num">'+inr(amount/100)+'</td></tr>').join('')+
  '</tbody></table></div>' : '<p class="panel-body muted">No Books entries for this project.</p>') : '';
 const options=(state.projects||[]).map(p=>'<option value="'+Number(p.id)+'"'+(p.id===report?.project_id?' selected':'')+'>'+esc(p.name)+'</option>').join('');
 return head('Budgets and costs','Posted expenses, supplier bill costs and approved purchase orders from Books.')+financial()+
  '<section class="panel"><div class="panel-head"><div class="panel-title">Project financial position</div></div>'+projectRows()+'</section>'+
  '<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Books entries</div></div>'+
  '<div class="panel-body"><div class="money-toolbar"><div class="money-toolbar-group"><button type="button" class="btn btn-primary" data-action="books-expense">+ Record expense</button>'+
  (isAdmin()?'<button type="button" class="btn btn-secondary" data-action="books-order">+ New purchase order</button>':'')+
  '<button type="button" class="btn btn-secondary" data-action="books-payment">Record payment</button></div>'+
  (options?'<form id="budgetBooksForm" class="money-inline-filter"><label class="g-field" for="budgetBooksProject"><span>Project</span><select id="budgetBooksProject" name="project" class="form-input">'+options+
   '</select></label><button class="btn btn-secondary" type="submit">Show entries</button></form>':'')+'</div></div>'+list+
  (report?.truncated||report?.orders_truncated?'<p class="panel-body muted">This list shows only part of the project history. The totals include all posted entries.</p>':'')+'</section>'+
  (roleIn('APPROVER_ROLES')&&options?'<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Propose project budget</div><div class="panel-sub">Set or revise a project’s approved budget. Nothing changes until approved.</div></div></div><div class="panel-body"><form id="budgetProposeForm"><div class="g-form"><label class="g-field"><span>Project</span><select name="project_id" class="form-input" required>'+options+'</select></label><label class="g-field"><span>Approved budget (₹)</span><input name="amount_rupees" class="form-input" inputmode="decimal" required placeholder="e.g. 2500000"></label></div><div class="money-form-actions"><button class="btn btn-primary" type="submit">Propose budget change</button></div></form></div></section>':'');
}
function site(){const scope=state.scope?.project_id;const list=state.site.filter(report=>!scope||Number(report.project_id)===Number(scope));const pick=scope?'':state.sitePick||'';const names=[...new Set(list.map(s=>s.project).filter(Boolean))].sort();const day=s=>String(s.report_date||s.created_at||'');const rows=list.filter(s=>!pick||s.project===pick).sort((a,b)=>day(b).localeCompare(day(a))||b.id-a.id);const filter=names.length>1?`<div class="pl-tools"><select class="form-input pl-filter" id="sitePick" aria-label="Show reports for"><option value="">All projects</option>${names.map(n=>`<option value="${esc(n)}"${n===pick?' selected':''}>${esc(n)}</option>`).join('')}</select><span class="muted pl-count">${rows.length} report${rows.length===1?'':'s'}</span></div>`:'';return head('Site reports','What happened on site, newest first.','New site report','site')+(roleIn('SITE_EXPENSE_ROLES')?`<div class="mb-14"><button class="btn btn-secondary btn-sm" data-action="siteexpense">+ Site expense (up to ₹5,000)</button></div>`:'')+filter+`<section class="panel"><div class="panel-body">${rows.length?rows.map(s=>`<div class="activity-row" tabindex="-1" data-record-type="site_report" data-record-id="${Number(s.id)}"><div class="activity-symbol">▧</div><div><div class="activity-text"><button type="button" class="link-btn" data-site-report="${Number(s.id)}"><strong>${esc(s.project)}</strong></button>${siteNoteHtml(s.note)}</div><div class="activity-time">${s.report_date?esc(plDate(s.report_date)):time(s.created_at)}${s.by?' · by '+esc(s.by):''}${s.photos?.length?` · ${s.photos.length} photo${s.photos.length===1?'':'s'}`:''}</div></div></div>`).join(''):empty('▧','No site reports','Site engineers can start reporting project activities here.')}</div></section><div class="section-gap">${myPettyCashPanel()}</div>`;}
document.addEventListener('change',e=>{if(e.target.id==='sitePick'){state.sitePick=e.target.value;render();}});
function docCategorySelect(d){const list=state.docCategories.categories;return `<select class="form-input" data-doc-category="${Number(d.id)}" aria-label="Category for ${esc(d.name)}"><option value="">Uncategorized</option>${list.map(c=>`<option value="${esc(c)}"${c===d.category?' selected':''}>${esc(c)}</option>`).join('')}</select>`;}
// One report, opened: every line, who wrote it, and its photos.
function openSiteReport(id){const s=(state.site||[]).find(x=>x.id===Number(id));if(!s)return;const box=document.createElement('dialog');box.className='modal site-report-dialog';box.setAttribute('aria-labelledby','siteReportTitle');
 box.innerHTML=`<div class="modal-head"><h3 id="siteReportTitle">${esc(s.project)}</h3><button type="button" class="icon-btn" data-report-shut aria-label="Close" title="Close">✕</button></div><p class="muted">${esc([s.report_date?plDate(s.report_date):time(s.created_at),s.by&&'written by '+s.by].filter(Boolean).join(', '))}</p>${siteNoteHtml(s.note)}
 ${s.photos?.length?`<div class="site-report-photos">${s.photos.map((url,i)=>`<a href="${esc(url)}" target="_blank" rel="noopener"><img src="${esc(url)}" alt="Photo ${i+1} of this report" loading="lazy"></a>`).join('')}</div>`:'<p class="muted">No photos with this report.</p>'}
 <div class="modal-actions"><button type="button" class="btn btn-secondary" data-action="open-project" data-id="${Number(s.project_id)}">Open the project</button><button type="button" class="btn btn-primary" data-report-shut>Close</button></div>`;
 box.addEventListener('close',()=>box.remove());box.addEventListener('click',e=>{if(e.target.closest('[data-report-shut],[data-action]'))box.close();});document.body.append(box);box.showModal();}
document.addEventListener('click',e=>{const row=e.target.closest('[data-record-type="site_report"]');if(row&&state.view==='site'&&!e.target.closest('a'))openSiteReport(row.dataset.recordId);});
function documents(){const viewer=state.user?.role==='viewer';const pick=Number(state.docPick)||0;const named=(state.projects||[]).filter(p=>state.docs.some(d=>d.project_id===p.id));const shown=state.docs.filter(d=>!pick||d.project_id===pick);return head(viewer?'Project documents':'Documents',viewer?'Files indexed for your projects.':'Files found in the project folder on your NAS. StudioOS lists them and never changes them.','Scan NAS folder','index-nas')+(named.length>1?`<div class="pl-tools"><select class="form-input pl-filter" id="docPick" aria-label="Show files for"><option value="">All projects</option>${named.map(p=>`<option value="${Number(p.id)}"${p.id===pick?' selected':''}>${esc(p.name)}</option>`).join('')}</select><span class="muted pl-count">${shown.length} file${shown.length===1?'':'s'}</span></div>`:'')+`<div class="panel"><div class="panel-head"><div><div class="panel-title">Document index</div><div class="panel-sub">Click any document to open or download it. The original files stay in the project folder.</div></div>${viewer?'':pill(state.settings?.nas_configured?'Project folder connected':'Project folder not connected',state.settings?.nas_configured?'good':'warn')}</div>${shown.length?`<div class="table-wrap"><table class="data-table doc-table"><thead><tr><th>Document</th><th>Project</th><th>Added</th><th>Category</th><th>Format</th><th>Place in the folder</th><th>Size</th><th>File</th></tr></thead><tbody>${shown.map(d=>`<tr tabindex="-1" data-record-type="document" data-record-id="${Number(d.id)}"><td><a class="cx-link" href="/api/documents/${Number(d.id)}/file" target="_blank" rel="noopener"><strong>${esc(d.name)}</strong></a></td><td>${esc((state.projects||[]).find(p=>p.id===d.project_id)?.name||'No project')}</td><td>${d.created_at?esc(time(d.created_at)):'—'}</td><td>${isApprover()&&state.docCategories?.categories?docCategorySelect(d):pill(d.category||'Uncategorized',d.category?'ok':'gray')}</td><td>${pill(d.doc_type||'file','gray')}</td><td><span class="code">${esc(d.relative_path)}</span></td><td>${(d.size_bytes/1024).toFixed(0)} KB</td><td><a class="btn btn-secondary btn-sm" href="/api/documents/${Number(d.id)}/file" target="_blank" rel="noopener">Open</a></td></tr>`).join('')}</tbody></table></div>`:empty('▥','No documents yet',viewer?'Project files will appear here once shared.':state.settings?.nas_configured?(isApprover()?'The project folder is connected. Press Scan NAS folder to list what is in it, or add a file on a project’s Files page.':'Nothing has been listed from the project folder yet. You can add a file on a project’s Files page.'):'The project folder is not connected yet. You can still add a file on a project’s Files page.')}</div>`;}
document.addEventListener('change',e=>{if(e.target.id==='docPick'){state.docPick=e.target.value;render();}});
function aiExperiencePanel(){
 const data=state.aiExperience?.provider===state.settings?.provider ? state.aiExperience : null;
 const usd=micro=>'$'+(Number(micro||0)/1e6).toFixed(4);
 let content='<button class="btn btn-secondary" type="button" data-action="load-ai-experience">View AI usage and quality</button>';
 if(data){
  const options=key=>'<option value="">Use the active model</option>'+data.models.map(model=>
   `<option value="${esc(model)}" ${data.routing[key]===model?'selected':''}>${esc(model)}</option>`).join('');
  const rows=data.usage.map(row=>`<tr><td>${esc(row.provider)} · ${esc(row.model)}</td><td>${Number(row.calls)}</td><td>${usd(row.charged_micro)}</td><td>${usd(row.reserved_micro)}</td><td>${Number(row.slow)}</td><td>${Number(row.needs_review)}</td></tr>`).join('');
  const operations=data.operations;
  const op=operations?.outcomes;
  const operationSummary=op?`<h3>Metered chat operations</h3>
    <p>${Number(op.done)} completed · ${Number(op.failed)} failed · ${Number(op.cancelled)} cancelled · ${Number(op.interrupted)} interrupted · ${Number(op.running)+Number(op.queued)} pending · ${Number(op.unavailable)} without a recorded outcome</p>
    <p>${usd(operations.charged_micro)} reported · ${usd(operations.reserved_micro)} reserved · ${Number(operations.blocked)} blocked calls · ${Number(operations.unresolved)} calls awaiting billing resolution</p>
    <p>Reported spend per completed operation: ${operations.reported_micro_per_completed==null?'Unavailable':usd(operations.reported_micro_per_completed)}. Includes reported spend on failed attempts in this period.</p>`:'';
  const brief=data.briefing;
  const briefOutcome={ok:'Prepared',failed:'Failed',paused:'Paused',already_prepared:'Already prepared',reviewer_unavailable:'Reviewer unavailable'};
  const workflows=brief?.automations||[];
  const automationPanel=workflows.length?`<h3>In-app automations</h3>
    <p>Reviewer: ${esc(brief.reviewer||'Not configured')} · Studio time. Configure recipients and scope in All settings → Chat.</p>
    ${workflows.map(flow=>{
      const label=!flow.server_enabled?'Server disabled':flow.paused?'Paused':flow.ready?'Active':'Check reviewer, recipient and scope';
      const outcomes={...briefOutcome,clear:'Nothing needs attention',already_prepared:'No new delivery'};
      const runText=r=>esc(r.on)+' · '+esc(outcomes[r.outcome]||r.outcome);
      return `<section class="panel section-gap"><div class="panel-body">
        <strong>${esc(flow.scope)}</strong><p>${esc(label)} · ${esc(flow.schedule)}</p>
        ${flow.recipient?`<p>For ${esc(flow.recipient)}${flow.company?' · '+esc(flow.company):''}</p>`:''}
        ${flow.runs.length?`<details><summary>Last check: ${runText(flow.runs[0])}</summary><ul>${flow.runs.map(r=>'<li>'+runText(r)+'</li>').join('')}</ul></details>`:'<p>No runs yet.</p>'}
        <div class="row-actions">
        ${flow.server_enabled?`<button type="button" class="btn btn-secondary" data-action="ask-auto-pause" data-job="${esc(flow.job)}" data-paused="${flow.paused}">${flow.paused?'Resume':'Pause'}</button>`:''}
        ${flow.can_retry?`<button type="button" class="btn btn-secondary" data-action="ask-auto-run" data-job="${esc(flow.job)}">${flow.runs[0]?.outcome==='failed'?'Retry':'Check now'}</button>`:''}
        </div></div></section>`;
    }).join('')}`:'';
  const briefing=brief?`<h3>Scheduled Ask Sensy briefing</h3>
    <p>${!brief.server_enabled?'Disabled on the server':brief.paused?'Paused':'Scheduled'} · ${String(Number(brief.hour)).padStart(2,'0')}:00 studio time · ${esc(brief.reviewer||'No active reviewer')}</p>
    <p>In-app only. Change the reviewer, time or pause in All settings under Chat.</p>
    ${brief.can_retry?'<button type="button" class="btn btn-secondary btn-sm" data-action="retry-ask-studio-brief">Prepare today’s briefing</button>':''}
    ${brief.runs.length?`<ul>${brief.runs.map(run=>`<li>${esc(run.on)} · ${esc(briefOutcome[run.outcome]||run.outcome)}</li>`).join('')}</ul>`:'<p>No runs recorded.</p>'}`:'';
  const reasons=data.reasons.map(row=>`<li>${esc(row.reason||'No reason given')} <span class="muted">· ${esc(dayText(row.date))}</span><br><span class="muted">Asked: ${esc(row.question)}</span><br><span class="muted">Answered: ${esc(row.answer)}</span></li>`).join('');
  content=`<p>Last ${Number(data.days)} days · ${Number(data.feedback.up||0)} helpful · ${Number(data.feedback.down||0)} not helpful</p>
   ${rows?`<div class="table-wrap"><table class="data-table"><thead><tr><th>Provider and model</th><th>Calls</th><th>Reported spend</th><th>Reserved</th><th>5 seconds or more</th><th>Billing to check</th></tr></thead><tbody>${rows}</tbody></table></div>`:'<p>No metered calls in this period.</p>'}
   ${operationSummary}
   ${briefing}${automationPanel}
   ${reasons?`<h3>Recent answers marked not helpful</h3><p class="muted">Client names, amounts, phone numbers and e-mail addresses are hidden.</p><ul>${reasons}</ul>`:''}
   <form id="aiRoutingForm" class="g-form mt-12">
   <label class="g-field"><span>Model for simple messages</span><select name="fast_model" class="form-input">${options('fast_model')}</select></label>
   <label class="g-field"><span>Model for complex messages</span><select name="strong_model" class="form-input">${options('strong_model')}</select></label>
   ${data.models.length?'':'<p class="muted">Additional options appear when their prices are set on the server.</p>'}
   <div class="row-actions"><button class="btn btn-primary btn-sm" type="submit">Save model choices</button><button class="btn btn-secondary btn-sm" type="button" data-action="load-ai-experience">Refresh usage</button></div></form>`;
 }
 return `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">AI usage and quality</div></div><div class="panel-body">${content}</div></section>`;
}
function settings(){
 const s=state.settings||{provider:'demo',providers:[]};
 const editId=state.aiEditProvider||null;
 const testRes=state.aiTestResult||null;
 const rows=s.providers.map(p=>{
  const srcLabel=p.id==='demo'?'Built-in offline parser':p.configured?(p.source==='saved'?`Connected (saved in Settings${p.key_hint?' · '+p.key_hint:''})`:`Connected (server key${p.key_hint?' · '+p.key_hint:''})`):'Not connected yet';
  const modelText=p.id==='demo'?'Recognizes basic sample phrases without an API key.':`${srcLabel} · Model: ${p.model||'default'}`;
  const isEditing=isAdmin()&&editId===p.id&&p.id!=='demo';
  const testBanner=testRes&&testRes.provider===p.id?`<div class="notice ${testRes.ok?'':'fail'} mt-12"><span><strong>${testRes.ok?'✓ Working':'✕ Not working'}:</strong> ${esc(testRes.message)}</span></div>`:'';
  const formHtml=isEditing?`<form class="g-form mt-12 ai-connect-form" data-ai-config-form="${esc(p.id)}"><label class="g-field"><span>API key ${p.configured?'(leave blank to keep current key)':''}</span><input type="password" name="api_key" class="form-input" autocomplete="off" placeholder="${esc(p.key_placeholder||'Paste API key')}" ${p.configured?'':'required'}></label><label class="g-field"><span>Model</span><input name="model" class="form-input" value="${esc(p.model||'')}" maxlength="120" list="model-options-${esc(p.id)}" required><datalist id="model-options-${esc(p.id)}">${(p.suggested_models||[]).map(m=>`<option value="${esc(m)}"></option>`).join('')}</datalist></label><label class="checkbox-row"><input type="checkbox" name="activate" checked> <span>Use ${esc(p.label||p.id)} right away</span></label><div class="row-actions"><button type="submit" class="btn btn-primary btn-sm">Save &amp; test</button>${p.source==='saved'?`<button type="button" class="btn btn-secondary btn-sm" data-action="disconnect-provider" data-provider="${esc(p.id)}">Disconnect</button>`:''}<button type="button" class="btn btn-secondary btn-sm" data-action="cancel-provider-edit">Cancel</button></div></form>`:'';
  const actions=[
   p.id===s.provider?pill('Active','good'):`<button class="btn btn-secondary btn-sm" data-action="switch-provider" data-provider="${esc(p.id)}" ${p.configured?'':'disabled title="Connect an API key first"'}>Use this AI</button>`,
   isAdmin()?`<button class="btn btn-secondary btn-sm" data-action="test-provider" data-provider="${esc(p.id)}" ${p.configured?'':'disabled title="Connect an API key first"'}>Test connection</button>`:'',
   isAdmin()&&p.id!=='demo'?`<button class="btn btn-secondary btn-sm" data-action="edit-provider" data-provider="${esc(p.id)}">${p.configured?'Edit':'Connect'}</button>`:'',
  ].filter(Boolean).join(' ');
  return `<div class="provider-row"><div><div class="provider-title"><span class="status-dot ${p.configured?'on':''}"></span>${esc(p.label||p.id)}</div><div class="provider-desc">${esc(modelText)}</div>${testBanner}${formHtml}</div><div class="row-actions">${actions}</div></div>`;
 }).join('');
 return head('AI settings','Which AI answers questions and reads messages, and its key. Switching never changes your records.')+
  `<section class="panel"><div class="panel-head"><div><div class="panel-title">Connect and test your AI</div><div class="panel-sub">Keys stay on the server and are never shown again. To change how chat messages become drafts, open <button type="button" class="link-btn" data-view="aireader">AI reader</button>.</div></div></div><div class="panel-body">${rows}</div></section>`+
  (isAdmin()?aiExperiencePanel():'');   // the project and task rules that sat here moved to Rules and working time
}
function friendlyValue(k,value,itemType){   // names and rupees in review, not raw ids or paise
 const num=Number(value);const ok=value!==null&&value!==''&&Number.isInteger(num);
 if((k==='project'||k==='project_id')&&ok){const p=(state.projects||[]).find(x=>Number(x.id)===num);if(p)return p.name;}
 if(k==='cost_id'&&ok){const c=(state.costs||[]).find(x=>Number(x.id)===num);if(c)return c.title+(c.project?' ('+c.project+')':'');}
 if(k==='id'&&ok&&itemType==='update_task'){const t=(state.tasks||[]).find(x=>Number(x.id)===num);if(t)return t.title;}
 if(k==='id'&&ok&&itemType==='update_project'){const p=(state.projects||[]).find(x=>Number(x.id)===num);if(p)return p.name;}
 return null;}
function evidenceGrid(i){
 if(i.item_type==='finance_text_entry'&&i.facts?.length)return changeFacts(i);   // typed money: names and rupees, never saved codes and paise
 const own=i.item_type==='metadata_record'&&i.after?.values&&typeof i.after.values==='object'?{...i.after,...i.after.values}:i.after||{};if(own.values&&own!==i.after)delete own.values;      // a record keeps its boxes one level down
 const data=own, source=Object.fromEntries(Object.entries(i.field_evidence||{}).map(([k,v])=>[own!==i.after?k.replace(/^values\./,''):k,v]));
 const keys=[...new Set([...Object.keys(data),...Object.keys(source)])].filter(k=>k!=='idempotency_key'&&k!=='request_key');   // internal request keys are not for people
 const talked=!state.ticketDetail?.conversation||state.ticketDetail.conversation.some(m=>m.speaker==='assistant');      // a request from a button has no message to trace
 const typed=!talked||/^Typed form|\n\{"/.test(state.ticketDetail?.summary||'')||!Object.values(source).some(x=>x?.source_words);   // a form: the person typed every value, so there is nothing to trace
 const filled=k=>!typed||(data[k]!==null&&data[k]!==undefined&&data[k]!=='');                                                      // and a box left empty is not a missing one
 return `<div class="preview-fields">${keys.filter(filled).map(k=>{
  const value=data[k], e=source[k]||{marker: value==null||value===''?'missing':'guessed'};
  const status=e.marker||'guessed', sourceText=typed?'':e.source_words&&/^\d+$/.test(e.source_words)&&/_id$/.test(k)?'<small>You chose this</small>':e.source_words?`<small>From your message: “${esc(e.source_words)}”</small>`:'<small>Not found in your message, so check it</small>';
  const named=i.display_values?.[k]??friendlyValue(k,value,i.item_type);const v=named!==null?named:value===null||value===undefined||value===''?'— missing —':(k.endsWith('_paise')&&Number.isInteger(value))?inr(value/100):typeof value==='object'?plainStructuredValue(value):String(value);
  return `<div class="preview-field"><div class="field-key">${esc(changeFieldLabel(k))}${typed?'':` <span class="source-chip ${esc(status)}">${esc(({guessed:'Check this',missing:'Missing',interpreted:'Worked out',sourced:'From your message'})[status]||statusWords(status))}</span>`}</div><div class="field-value">${esc(v)}</div>${sourceText}<button class="field-edit" data-action="edit-ticket-field" data-id="${Number(i.id)}" data-field="${esc(k)}">Edit field</button></div>`;
 }).join('')}</div>`;
}
function previewCard(preview){if(!preview?.items?.length)return '';
 return `<section class="ticket-preview" aria-label="Proposed changes"><div class="preview-title">Change request #${Number(preview.id)} · Review before saving <span class="tag warn">DRAFT</span></div>
 ${preview.items.map(i=>`<div class="preview-item"><strong>${esc(plainChangeCopy(i.title || 'Proposed change'))}</strong> · ${esc(statusWords(i.status))}${evidenceGrid(i)}
 ${flagLines(i.flags).map(line=>`<div class="preview-flag">⚑ ${esc(line)}</div>`).join('')}</div>`).join('')}
 <button class="btn btn-primary preview-open" data-action="open-ticket" data-id="${Number(preview.id)}">Open full review</button></section>`;}

function requirementRows(h){
 const design=h.proposal||{};
 const states=(h.match_review?.last_field_preview?.field_states||[]);
 const byName=Object.fromEntries(states.map(x=>[x.name,x]));
 const fields=design.fields||[];
 const phaseLabels={draft:'Needed for draft',approve:'Needed before approval',close:'Needed to close',optional:'Optional information'};
 return ['draft','approve','close','optional'].map(level=>{
  const subset=fields.filter(f=>f.required_level===level);
  if(!subset.length)return '';
  return `<div class="requirement-group"><h4>${phaseLabels[level]}</h4><div class="newtype-fields">${subset.map(f=>{
    const assessment=byName[f.name];
    const state=assessment?.state||(f.default!==null&&f.default!==undefined?'generated':'missing');
    const appearance=state==='filled'||state==='generated'||state==='defaulted'?'sourced':state==='unknown'?'guessed':'invalid';
    const label=state==='generated'?'system generated':state==='defaulted'?'default':state;
    const allowed=f.allowed_values?.length?f.allowed_values.join(', '):f.format||'Not specified';
    return `<div class="newtype-field" data-field="${esc(f.name)}" data-state="${esc(state)}">
      <div class="req-field-header"><strong>${esc(f.name)}</strong><span class="source-chip ${appearance}">${esc(label)}</span></div>
      <small>${esc(f.meaning||f.description||'')}</small>
      <small><b>Type:</b> ${esc(f.type)} · <b>Allowed/format:</b> ${esc(allowed)}</small>
      <small><b>Default:</b> ${esc(f.default===null||f.default===undefined?'none':JSON.stringify(f.default))} · <b>Unique:</b> ${f.unique?'yes':'no'} · <b>Link:</b> ${esc(f.link||'none')}</small>
      <small><b>Edit roles:</b> ${esc((f.editable_roles||[]).join(', '))} · <b>Approval on change:</b> ${f.change_requires_approval?'yes':'no'}</small>
      <small><b>Reason:</b> ${esc(f.required_reason||'')}</small>
      <small><b>Source words:</b> ${esc(f.source_words||'(no source value supplied)')}</small>
      </div>`;}).join('')}</div></div>`;
 }).join('');
}
function capabilityFormPreview(fields){
 const allowedInput={text:'text',number:'number',date:'date',datetime:'datetime-local'};
 const chosen=(fields||[]).filter(f=>!f.read_only&&f.field!=='extra_attributes').slice(0,6);
 return `<div class="capability-sample-form">${chosen.map(f=>{
  let field='';
  if(f.control==='checkbox')field='<input disabled type="checkbox" />';
  else if(Array.isArray(f.allowed_values)&&f.allowed_values.length&&f.allowed_values.length<=20)
   field=`<select disabled><option>Choose value</option>${f.allowed_values.map(v=>`<option>${esc(v)}</option>`).join('')}</select>`;
  else if(f.control==='json-editor')field='<textarea disabled rows="2" placeholder="Structured details"></textarea>';
  else field=`<input disabled type="${allowedInput[f.control]||'text'}" placeholder="Preview — no information saved" />`;
  return `<label><span>${esc(f.label||f.field)} · ${esc(f.required_level||'optional')}</span>${field}</label>`;
 }).join('')}</div>`;
}
function capabilityPreviewCard(design){
 const b=design?.capability_blueprint;
 if(!b)return '';
 const form=b.interface?.form||{},workflow=b.workflow||{},dashboard=b.interface?.dashboards||[];
 const questions=b.questions||[];
 return `<section class="capability-preview" aria-label="Proposed self-evolving capability">
   <div class="capability-heading"><strong>Proposed capability · ${esc(b.strategy||'')}</strong><span class="source-chip guessed">Preview only</span></div>
   <p><strong>Purpose:</strong> ${esc(b.purpose||'Not confirmed — owner must explain the purpose')}</p>
   <p><strong>One record:</strong> ${esc(b.record_unit||'Not confirmed — record unit must be clarified')}</p>
   <div class="capability-parts">
     <div class="capability-part"><h4>Data design</h4><p>${Number(b.data_model?.fields?.length||0)} fields · ${(b.data_model?.relationships||[]).map(l=>esc(l.entity||'')).join(', ')||'No confirmed links'}</p><small>Uncertain fields remain flexible; original source is preserved.</small></div>
     <div class="capability-part"><h4>Workflow (inactive)</h4>${(workflow.transitions||[]).map(t=>`<div class="capability-step">${esc(t.from)} → ${esc(t.to)} · ${esc(t.action)} · approval level: ${esc(t.required_level)}</div>`).join('')}</div>
     <div class="capability-part"><h4>Generated form and list (preview)</h4><p>${Number(form.fields?.length||0)} form controls, ${(b.interface?.list?.columns||[]).length} list columns</p><small>${(b.interface?.list?.columns||[]).map(esc).join(' · ')}</small><details class="capability-form-detail"><summary>View generated form</summary>${capabilityFormPreview(form.fields)}</details></div>
     <div class="capability-part"><h4>Dashboard definitions (not queried)</h4>${dashboard.map(d=>`<div class="capability-step">${esc(d.title)} · ${esc(d.metric)} by ${esc(d.group_by)}</div>`).join('')}</div>
   </div>
   ${questions.length?`<p class="capability-questions"><strong>Needs your answers:</strong> ${questions.map(q=>esc(q.question)).join(' · ')}</p>`:''}
   <p class="muted">No code, database migration, dashboard query, or new workflow is executed. Approval covers the design; runtime activation requires a separate implementation and review.</p>
 </section>`;
}
function evolutionDashboardsUI(result){
 if(!result||!Array.isArray(result.charts))return '';
 return `<section class="capability-live" aria-label="Live approved record dashboards"><h3>Live records (permission-filtered)</h3><p class="muted">Counts from stored records, not model-generated SQL.</p>${result.charts.map(x=>`<div class="capability-live-chart"><strong>${esc(x.title)} · ${Number(x.total)||0} records</strong>${x.groups.length?x.groups.map(g=>`<div class="capability-chart-row"><span>${esc(g.label)}</span><progress class="capability-progress" max="${Math.max(1,...x.groups.map(v=>Number(v.count)||0))}" value="${Number(g.count)||0}"></progress><strong>${Number(g.count)||0}</strong></div>`).join(''):'<p class="muted">No accessible records yet.</p>'}</div>`).join('')}</section>`;
}
function evolutionDiagnosisUI(fit){
 const d=fit.problem_diagnosis;
 if(!d)return '';
 return `<section class="capability-advice"><h3>Problem analysis · ${esc(d.provider||'')}</h3><p class="muted">Advisory only; not an approval or workflow instruction.</p>${(d.suggestions||[]).map(x=>`<div class="capability-advice-item"><strong>${esc(x.kind)}</strong><p>${esc(x.reason)}</p><small>Source: ${esc(x.evidence||'No exact quote')}</small></div>`).join('')}${(d.questions||[]).length?`<p><strong>Further questions:</strong> ${d.questions.map(esc).join(' · ')}</p>`:''}</section>`;
}
function newTypeCard(h){
 const fit=h.match_review||{},design=h.proposal||{},risks=design.risks||[];
 return `<section class="newtype-card" aria-label="design review new-data preview">
 <div class="newtype-card-head"><strong>Holding inbox #${Number(h.id)} · ${esc(statusWords(h.state))}</strong>${pill(fit.decision||'parked','warn')}</div>
 <p class="newtype-source"><strong>Your original words:</strong> ${esc(h.raw_payload?.text||'')}</p>
 <p class="muted">Checked ${Number(fit.inspected_tables||0)} tables and ${Number(fit.inspected_fields||0)} fields. No dynamic table has been created.</p>
 ${(fit.near_fits||[]).length?`<p><strong>Possible existing fits:</strong> ${fit.near_fits.map(x=>esc(x.table)).join(', ')}</p>`:''}
 ${design.table_name?`<h4>Minimal proposal: ${esc(design.table_name)}</h4><p>${esc(design.description||'')}</p>
 <p class="muted">Database rules are proposed, not installed in design review.</p>
 ${requirementRows(h)}
 ${capabilityPreviewCard(design)}
 <p class="muted">Source-only sample records: ${(design.sample_records||[]).length}. ${risks.includes('insufficient_source_values_for_2_to_3_sample_records')?'Insufficient actual values; nothing invented.':''}</p>`:''}
 ${fit.last_field_preview?`<p><strong>Last field preview:</strong> ${fit.last_field_preview.valid?'Valid for selected phase':'Incomplete / not approvable'} · ${(fit.last_field_preview.blocking||[]).length} blocking fields</p>`:''}
 ${(h.questions||[]).length&&h.state==='proposed'?`<p><strong>Questions:</strong> ${h.questions.map(q=>esc(q.text)).join(' · ')}</p>`:''}
 ${(h.attachments||[]).length?`<p>${h.attachments.map(f=>esc(f.filename)+' (SHA256 '+esc(f.sha256.slice(0,12))+'…)').join(', ')}</p>`:''}
 ${risks.map(r=>`<div class="preview-flag">⚑ ${esc(r)}</div>`).join('')}
 ${fit.untrusted_instructions_detected?'<div class="preview-flag">⚠ Untrusted instructions detected in source. Ignored as instructions.</div>':''}
 <button class="btn btn-primary" data-action="open-new-type" data-id="${Number(h.id)}">Review in Waiting for a place</button></section>`;
}
function newTypeDetail(h){
 const design=h.proposal||{}, fit=h.match_review||{};
 return `<section class="panel section-gap" id="newTypeReview"><div class="panel-head"><div><div class="panel-title">Holding item #${Number(h.id)} · ${esc(statusWords(h.state))}</div><div class="panel-sub">The raw source cannot be changed. Approval records a design only.</div></div><button class="btn btn-secondary" data-action="close-new-type">Close</button></div>
 <div class="panel-body">${newTypeCard(h)}
 ${h.state==='proposed'?`<div class="req-try"><h3>Preview a hypothetical record — no save</h3><p class="muted">Try example field values as structured details. Missing and unknown fields are highlighted above; no business record is created.</p>
 <form id="previewRequirementForm" data-id="${Number(h.id)}"><textarea name="record" rows="4" spellcheck="false" placeholder='{ "project_id": 1, "area": "Kitchen", "description": "Cracked tile" }'></textarea>
 <label>Check required fields at <select name="phase"><option value="draft">Draft</option><option value="approve" selected>Approval</option><option value="close">Closure</option></select></label>
 <button type="submit" class="btn btn-secondary">Check field requirements</button></form></div>`:''}
 ${design.capability_blueprint?`<div class="capability-operations"><button class="btn btn-secondary" data-action="diagnose-new-type" data-id="${Number(h.id)}">Analyze problem with selected AI</button>${h.state==='approved_design_only'?`<button class="btn btn-secondary" data-action="dashboard-new-type" data-id="${Number(h.id)}">Load live dashboards</button>`:''}</div>${evolutionDiagnosisUI(fit)}${state.newTypeDashboard?.id===h.id?evolutionDashboardsUI(state.newTypeDashboard):''}${h.state==='approved_design_only'?`<form class="capability-check-form" id="capabilityCheckWorkflow" data-id="${Number(h.id)}"><h3>Evaluate lifecycle policy (read-only)</h3><label>Existing record ID <input name="record_id" inputmode="numeric" type="number" min="1" required></label><label>Requested stage <select name="destination"><option value="active">Draft → Active</option><option value="closed">Active → Closed</option></select></label><button type="submit" class="btn btn-secondary">Check eligibility</button><p class="muted">The preview leaves the record as it is.</p></form>${state.newTypeWorkflowResult?.id===h.id?`<div class="capability-advice-item"><strong>${state.newTypeWorkflowResult.allowed?'Eligible for review':'Not eligible'}</strong><p>Missing: ${(state.newTypeWorkflowResult.missing||[]).map(esc).join(', ')||'None'}. No record changed.</p></div>`:''}`:''}`:''}
 <details class="newtype-advanced"><summary>Advanced: full structure and evidence</summary><pre class="newtype-json">${esc(JSON.stringify({fit,design},null,2))}</pre></details>
 ${h.state==='proposed'?`<h3>Answer only what is missing</h3><form id="newTypeAnswers" data-id="${Number(h.id)}" class="newtype-questions">${(h.questions||[]).map(q=>`<label>${esc(q.text)}<textarea rows="2" name="${esc(q.id)}" placeholder="Leave blank if unknown">${esc(h.answers?.[q.id]||'')}</textarea></label>`).join('')}<button type="submit" class="btn btn-primary">Update proposed design</button></form>
 <div class="approval-buttons">${isAdmin()?`<button class="btn btn-primary" data-action="approve-new-type" data-id="${Number(h.id)}">Approve structure (design only)</button>`:''}<button class="btn btn-secondary" data-action="edit-new-type" data-id="${Number(h.id)}">Edit design</button><button class="btn btn-secondary" data-action="keep-new-type" data-id="${Number(h.id)}">Keep in inbox only</button><button class="btn btn-danger" data-action="reject-new-type" data-id="${Number(h.id)}">Reject proposal</button></div>`:''}
 </div></section>`;
}
function newTypesView(){let rows=state.newTypes||[];return head('Waiting for a place','Unmatched information is parked here; Admin alone can approve schema designs.')+
 `<section class="panel"><div class="panel-head"><div><div class="panel-title">Holding inbox</div><div class="panel-sub">Raw words and attachments are retained. No migration runs in design review.</div></div></div>
 ${rows.length?rows.map(h=>`<div class="approval-card ticket-list-row"><div><strong>Holding #${Number(h.id)}</strong> ${pill(statusWords(h.state),h.state==='approved_design_only'?'good':'warn')}<p>${esc((h.raw_payload?.text||'').slice(0,150))}</p><small>${esc(h.match_review?.decision||'')} · ${(h.attachments||[]).length} attachments</small></div><button class="btn btn-primary" data-action="open-new-type" data-id="${Number(h.id)}">Review</button></div>`).join(''):empty('▧','Inbox is empty','Describe a new type of information in chat to park it here.')}</section>
 ${state.newTypeDetail?newTypeDetail(state.newTypeDetail):''}`;}

// What a request is about, in one line (the server's headline), and who asked for it.
/* Finished work sent for review: approving the request is the reviewer's yes to the work, so the task's review is approved with it
   and nobody has to press a second Approve on the task. */
function reviewWorkItem(t){
 const item=(t?.items||[]).length===1?t.items[0]:null, data=item?.after||item?.after_data||{};
 return item?.item_type==='update_task'&&data.status==='in_review'&&(data.review_history||[]).at(-1)?.action==='submitted'&&roleIn('TASK_CREATE_ROLES')?data:null;
}
async function finishReviewedWork(t){
 const work=reviewWorkItem(t);
 if(work)await api('/api/tasks/'+Number(work.id)+'/review-decision',{method:'POST',body:JSON.stringify({decision:'approve',note:''})});
}
function requestTitle(t){return t.headline||changeRequestSummary(t.summary);}
function requestBy(t){return t.made_by_studioos?'A rule or a set-up step in StudioOS asked for this':t.submitter_id===state.user?.id?'You sent this':t.requested_by?'Asked by '+t.requested_by:'';}
async function requestTakeBack(id){
 if(!await askConfirm('Take this request back? Nobody will be asked to approve it. You can send a new one any time.','Take it back'))return false;
 try{
  const t=await api('/api/tickets/'+Number(id)+'/withdraw',{method:'POST'});
  if(state.ticketDetail?.id===t.id)state.ticketDetail=t;
  await refresh();notify('Request taken back.');return true;
 }catch(err){notify(err.message,true);return false;}
}
function changeRequestSummary(text){
 const message=String(text||'').trim();
 if(message.startsWith('Typed form reviewed as a draft'))return 'Submitted from a form.';
 const cleaned=message.replace(/\s*\{"[\s\S]*$/,'').replace(/\s*\{[^{}]{20,}\}\s*/g,' ').replace(/\s*\[[^\[\]]{20,}\]\s*/g,' ').replace(/\s+/g,' ').trim();
 return plainChangeCopy(cleaned||message);
}
function tickets(){let rows=state.tickets||[];const offset=state.ticketPageOffset||0;const rawLen=state.ticketPageRawCount!==undefined?state.ticketPageRawCount:rows.length;const rangeText=rows.length?`Showing ${offset+1}–${offset+rows.length}`:'Showing 0';const seg=state.ticketInboxSeg;const emptyBlock=seg==='needs'?empty('✓','All caught up','Nothing needs your review right now.'):seg==='sent'?empty('◇','Nothing waiting on others','Change requests you send for approval appear here.'):seg==='updates'?empty('◇','No completed requests yet','Approved and undone change requests appear here.'):empty('◇','No change requests yet','Send a business update in chat to create a change request.');return head('Change requests','Review proposed changes and save the ones you approve.')+`<section class="panel"><div class="panel-head"><div><div class="panel-title">Proposed changes</div></div></div>${rows.length?rows.map(t=>`<div class="approval-card ticket-list-row"><div><strong>Change request #${t.id}</strong> ${pill(statusWords(t.review_status||t.status),t.review_status==='rejected'?'critical':t.status==='committed'?'good':'warn')}<p>${esc(changeRequestSummary(t.summary))}</p><small>${t.items.length} ${t.items.length===1?'item':'items'} · ${time(t.created_at)}</small></div><button class="btn btn-primary" data-action="open-ticket" data-id="${t.id}">Review change</button></div>`).join(''):emptyBlock}</section><div class="g-actions ticket-pager"><button class="btn btn-secondary" data-action="ticket-page" data-offset="${Math.max(0,offset-100)}" ${offset===0?'disabled':''}>Newer requests</button><span class="muted">${rangeText}</span><button class="btn btn-secondary" data-action="ticket-page" data-offset="${offset+100}" ${rawLen<100?'disabled':''}>Older requests</button></div>${state.ticketDetail?ticketDetail(state.ticketDetail):''}`;}
function bankBatchReview(t){
 if(['committed','reversed'].includes(t.status)||!t.items?.length||t.items.some(i=>!['finance_reconcile_bank','finance_bank_match'].includes(i.item_type)||!['pending','approved'].includes(i.status))||!hasFinance())return '';
 if(t.can_approve!==true&&t.can_commit!==true)return '<p class="muted">An authorized reviewer must review and save these bank matches.</p>';
 return `<section class="panel section-gap"><div class="panel-body"><h3>Review bank matches</h3><p>Check every proposed match below against the statement. Each match keeps its own approval record. Saving rechecks the evidence and exact bank amount; a failed check prevents the changes from being saved.</p><label><input type="checkbox" id="bankBatchChecked"> I checked every proposed match against the statement.</label><button class="btn btn-primary" data-action="approve-bank-batch" data-id="${Number(t.id)}">Approve and save bank matches</button></div></section>`;
}
function changeFieldLabel(key){
 const known={
  tds_paise:'TDS (₹)',tds_account_id:'TDS account',deposit_account_id:'Deposit account',
  ar_account_id:'Accounts receivable',cgst_account_id:'CGST account',sgst_account_id:'SGST account',
  igst_account_id:'IGST account',rounding_account_id:'Rounding account',estimated_minutes:'Estimated effort',
  bank_ifsc:'Bank IFSC',bank_masked_number:'Bank account (last digits only)',default_tds_section:'Default TDS section',
  rcm_kind:'Reverse charge',tds_section:'TDS section',po_id:'Purchase order',attachment_id:'Attachment',
  before_amount_paise:'Previous amount (₹)',gst_treatment:'GST treatment',gstin:'GSTIN',pan:'PAN',payment_terms_days:'Payment terms (days)',name:'Name',title:'Description',amount_paise:'Amount (₹)',project:'Project',project_id:'Project',entity_id:'Company',company_id:'Company',project_ids_to_assign:'Projects to assign',client_id:'Client',supplier_id:'Supplier',party_id:'Contact',kind:'Type',cost_id:'Related expense',note:'Note',vendor_id:'Supplier',paid_through_id:'Paid through',expense_account_id:'Expense account',receipt_id:'Receipt',personal_payment:'Paid personally',claim_id:'Staff claim',payment_date:'Payment date',ap_code:'AP code',ar_code:'AR code',bank_masked:'Bank account (masked)',no_vendor:'No supplier',no_vendor_name:'Paid to',suggested_vendor_name:'Suggested vendor',tax_rate_bps:'GST rate',rate_paise:'Rate (₹)',total_paise:'Total (₹)',subtotal_paise:'Subtotal (₹)',tax_paise:'Tax (₹)',rounding_paise:'Rounding adjustment (₹)'};
 return known[key]||key.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
}
function formatProposedLines(lines, names = []){
 return lines.map((ln, index)=>{
  if(!ln||typeof ln!=='object')return String(ln);
  const parts=[];
  const references = names[index] || {};
  if(ln.side==='debit'||ln.side==='credit')parts.push(ln.side==='debit'?'Debit':'Credit');
  if(ln.description||ln.title||typeof ln.item==='string')parts.push(String(ln.description||ln.title||ln.item));
  const rate = ln.rate_paise ?? ln.unit_rate_paise, quantity = ln.quantity ?? ln.qty;
  if(quantity!=null&&rate!=null)parts.push(`${quantity} × ${paiseText(rate,{fixed:true})}`);
  if(ln.amount_paise!=null)parts.push(paiseText(ln.amount_paise,{fixed:true}));
  if(ln.sac_hsn)parts.push(`SAC/HSN ${ln.sac_hsn}`);
  parts.push(...Object.values(references));
  if(ln.tax_rate_bps!=null)parts.push(`GST ${(ln.tax_rate_bps/100).toFixed(ln.tax_rate_bps%100?2:0)}%`);
  return parts.length?parts.join(' · '):plainStructuredValue(ln);
 }).join('; ');
}
function reviewValue(type,key,value){
 if(typeof value==='string' && (key==='date'||key.endsWith('_date')||key==='valid_until'))return dayText(value);
 if(key==='gst_treatment'){
  const choices=PARTY_GST_TREATMENTS[type==='create_vendor'?'vendor':'client'];
  return choices.find(([code])=>code===value)?.[1]??value;
 }
 if(type==='create_task'||type==='update_task'){
  if(key==='review_stage')return tpStageWords(value);
  if(key==='review_history'&&Array.isArray(value))return value.map(event=>[({submitted:'Submitted for review',approve:'Review approved',request_changes:'Changes requested'})[event.action]||'Review updated',event.actor,event.at?time(event.at):'',event.note].filter(Boolean).join(' · ')).join('; ');
  if(key==='status' && TP_KANBAN_COLUMNS.some(c=>c.key===value))return tpStatusWord(value);
  if(key==='visibility' && Object.hasOwn(TP_VISIBILITY_WORDS,value))return TP_VISIBILITY_WORDS[value];
  if(key==='review_requirement' && value==='none')return 'No review required';
  if(key==='review_requirement' && Object.hasOwn(TP_REVIEW_RULE_WORDS,value))return TP_REVIEW_RULE_WORDS[value];
  if(key==='task_type' && tpTypeMeta(value).key===value)return tpTypeMeta(value).label;
  if(key==='estimated_minutes' && Number.isInteger(value))return peHours(value);
 }
 if((key==='budget_status'||key==='contract_status') && value==='not_decided')return 'Not decided';
 if(key==='standard' && value==='india_interiors')return 'Indian interiors and turnkey projects';
 if(key==='account_type' && value==='accounts_receivable')return 'Accounts receivable';
 if(key==='supply_type' && value==='intra')return 'Intra-state (CGST + SGST)';
 if(key==='supply_type' && value==='inter')return 'Inter-state (IGST)';
 return value;
}

function reviewLabel(item,key){
 if(key==='contract_value_paise')return 'Contract value (₹)';
 if((item.item_type==='create_task'||item.item_type==='update_task') && key==='title')return 'Task title';
 if(item.display_values?.[key]){
  if(key==='invoice_id')return 'Invoice number';
  if(key==='quote_id')return 'Quote number';
  if(key==='bill_id')return 'Bill number';
  if(key==='manual_journal_id'&&item.item_type==='finance_reverse_manual_journal')return 'Original journal';
  if(key==='transfer_id'&&item.item_type==='finance_reverse_transfer')return 'Original transfer';
  if(key==='user_id')return 'Person';
 }
 return changeFieldLabel(key);
}

// The server says what a change is about in the words on the forms (approval_facts.py), so every screen says it the same way.
function changeFacts(item){
 return `<dl class="change-values">${item.facts.map(f=>`<dt>${esc(f.label)}</dt><dd>${esc(f.value)}</dd>`).join('')}</dl>`;
}
// Twelve monthly budgets sent together are one yearly budget: the year for each account comes first, the months are folded away.
function yearBudgetFacts(items){
 if((items||[]).length<2||items.some(i=>i.item_type!=='finance_account_budget'||!i.facts?.length))return '';
 const fact=(i,label)=>i.facts.find(f=>f.label===label)?.value||'';
 const years=new Map();
 for(const i of items){const k=[fact(i,'Account'),fact(i,'Financial year'),fact(i,'Project')].join('|');years.set(k,[...(years.get(k)||[]),i]);}
 const row=(a,b)=>b?`<dt>${esc(a)}</dt><dd>${esc(b)}</dd>`:'';
 return `<dl class="change-values">${row('Company',fact(items[0],'Company'))}${[...years.values()].map(l=>
  row('Account',fact(l[0],'Account'))+row('Financial year',fact(l[0],'Financial year'))+row('Project',fact(l[0],'Project'))+
  row('For the whole year',paiseText(l.reduce((n,i)=>n+Number(i.after?.budget_paise||0),0)))).join('')}</dl>`;
}
function proposedValues(item, data){
 if(data===item.after&&item.facts?.length)return changeFacts(item);
 if(item.item_type==='person_custom_fields'&&data?.custom){
  const person=item.display_values?.user_id||'Staff account';
  const details=Object.entries(data.custom).map(([key,value])=>`<dt>${esc(item.person_fields?.[key]||changeFieldLabel(key))}</dt><dd>${esc(value)}</dd>`).join('');
  return `<dl class="change-values"><dt>Person</dt><dd>${esc(person)}</dd>${details}</dl>`;
 }
 const current = data === item.after;
 const shownData = current && item.shared_review ? {...data, ...item.review_details} : (data || {});
 const entries=Object.entries(shownData).filter(([key, value])=>{
  if(key==='receipt_intake_id')return true;
  if(current&&item.item_type==='update_task'&&data?.review_history?.at(-1)?.evidence&&['links','attachments'].includes(key))return false;
  if(IMMUTABLE_ITEM_KEYS.has(key))return false;
  if(!current||!item.shared_review)return true;
  if(['leave_id','entry_id','source'].includes(key)&&['leave_cancel','time_submit'].includes(item.item_type))return false;
  return value!=null && value!=='' && (!/_id$/.test(key)||item.display_values?.[key]!=null||typeof value==='string');
 });
 return entries.length?'<dl class="change-values">'+entries.map(([key,value])=>{
  if(key==='client' && !value && data.client_id)return '';
  let shown=item.display_values?.[key]??friendlyValue(key,value,item.item_type);
  if(shown===null||shown===undefined){
   if(typeof value==='boolean')shown=value?'Yes':'No';
   else if(key.endsWith('_paise')&&Number.isInteger(value))shown=paiseText(value,{fixed:true});
   else if(key==='minutes'&&Number.isInteger(value)&&item.item_type==='time_submit')shown=twMins(value);
   else if(key.endsWith('_bps')&&Number.isInteger(value))shown=(value/100).toFixed(value%100?2:0)+'%';
   else if(key==='lines'&&Array.isArray(value))shown=formatProposedLines(value,current?item.line_names:undefined);
   else shown=reviewValue(item.item_type,key,value);
  }
  if(key==='receipt_intake_id'&&Number.isSafeInteger(value)&&value>0){
   return `<dt>Receipt</dt><dd><a href="/api/intake/items/${value}/file">Download receipt photo</a></dd>`;
  }
  if(shown==='')shown='—';
  return `<dt>${esc(reviewLabel(item,key))}</dt><dd>${esc(typeof shown==='object'&&shown!==null?plainStructuredValue(shown):shown??'—')}</dd>`;
 }).join('')+'</dl>':'<p class="muted">No values</p>';
}
function changeSaveReview(id){
 const ticket=state.ticketDetail;
 if(ticket?.id!==Number(id))return null;
 const checks=[...$('ticketReview').querySelectorAll('[name="change-check"]')];
 if(!changeChecksDone(checks))return null;
 const fingerprints=ticket.items.every(item=>item.review_fingerprint)
   ?Object.fromEntries(ticket.items.map(item=>[item.id,item.review_fingerprint])):undefined;
 return {confirmed:checks.map(check=>check.value),review_fingerprints:fingerprints};
}
// A link's own name, when it says more than the address or the stock words "Review evidence".
function linkName(link) {
  const label = String(link?.label || '').trim();
  return label && label !== 'Review evidence' && label !== link.url ? label : '';
}
function submissionEvidence(entry, title = 'Evidence for this submission') {
 const evidence = entry?.evidence;
 if (entry?.action !== 'submitted' || !evidence) return '';
 const items = [...(evidence.links || []), ...(evidence.attachments || [])].map(file => {
  const url = file.url || '';
  const label = file.name || linkName(file) || url;
  const artifact = /^https?:\/\//i.test(url)
   ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : esc(label);
  return `<li>${artifact}</li>`;
 });
 return `<section aria-label="${esc(title)}"><h4>${esc(title)}</h4>${items.length ? `<ul>${items.join('')}</ul>` : '<p>No evidence selected.</p>'}</section>`;
}

// The two things a person confirms before approving, asked the same way in Inbox and in the box that opens after a form.
const CHANGE_CHECKS={duplicate:'I checked for a duplicate',amount:'I checked the amount'};
function changeChecksHtml(items){
 const flags=items.flatMap(item=>item.flags||[]).join(' ').toLowerCase();
 const need=[/possible_duplicate|near_match_existing/.test(flags)&&'duplicate',/unusually_high_amount|amount_from_file/.test(flags)&&'amount'].filter(Boolean);
 return need.length?`<fieldset class="change-checks"><legend>Before you approve</legend>${need.map(key=>`<label><input type="checkbox" name="change-check" value="${key}"> ${CHANGE_CHECKS[key]}</label>`).join('')}<p class="change-check-error" role="alert" hidden></p></fieldset>`:'';
}
// Says which tick is missing, beside the tick, where it covers no button.
function changeChecksDone(checks){
 const left=checks.filter(check=>!check.checked),said=checks[0]?.closest('.change-checks')?.querySelector('.change-check-error');
 if(said){said.hidden=!left.length;said.textContent=left.length?`Tick ${left.map(check=>`“${CHANGE_CHECKS[check.value]}”`).join(' and ')} first.`:'';}
 if(left.length)left[0].focus();
 return !left.length;
}
document.addEventListener('change',event=>{
 if(event.target.name!=='change-check')return;
 const box=event.target.closest('.change-checks'),said=box?.querySelector('.change-check-error');
 if(said&&!said.hidden)changeChecksDone([...box.querySelectorAll('[name="change-check"]')]);
});

function ticketDetail(t){
 const active=!['committed','reversed'].includes(t.status);
 const reviewStatus=t.review_status||t.status;
 const pending=t.items.filter(item=>item.status==='pending');
 const bank=bankBatchReview(t);
 const yearBudget=yearBudgetFacts(t.items);
 const oneStep=active && !bank && t.can_approve===true && pending.length>0;
 const checks=changeChecksHtml(pending);
 const canSave=active && t.can_commit===true && reviewStatus!=='rejected' && reviewStatus!=='withdrawn' && reviewStatus!=='replaced';   // a request that was refused has nothing to save
 const buttons=(i)=>!active||i.status==='rejected'?'':i.status==='returned'?`<p>Returned for correction: ${esc(plainChangeCopy(i.note||''))}</p>${state.user?.id===t.submitter_id||isAdmin()?`
 <button class="btn btn-secondary" data-action="edit-ticket-item" data-id="${i.id}">Fix change</button><button class="btn btn-primary" data-action="resubmit-item" data-id="${i.id}">Send again</button>`:''}`:
 `${i.can_approve===true&&(!oneStep||pending.length>1)?`<button class="btn btn-primary" data-action="approve-ticket-item" data-id="${i.id}">Approve item</button>`:''}
 ${i.can_approve===true||oneStep||t.can_approve===true||state.user?.id===t.submitter_id?`<button class="btn btn-secondary" data-action="edit-ticket-item" data-id="${i.id}">Edit change</button>`:''}
 ${i.can_return===true?`<button class="btn btn-secondary" data-action="return-item" data-id="${i.id}">Return for correction</button>`:''}
 ${i.can_reject===true?`<button class="btn btn-danger" data-action="reject-ticket-item" data-id="${i.id}">Reject change</button>`:''}`;
 return `<section class="panel section-gap ticket-review" id="ticketReview"><div class="panel-head"><div><h2 class="panel-title">${esc(requestTitle(t))}</h2>
 <p class="panel-sub">${esc([ticketStatusWords(reviewStatus),requestBy(t),time(t.created_at),'Request #'+Number(t.id)].filter(Boolean).join(' · '))}</p></div><button class="btn btn-secondary" data-action="close-ticket">Close</button></div>
 <div class="panel-body">${bank}${yearBudget?`<div class="approval-card"><h3>Yearly budget</h3>${yearBudget}</div><details><summary>Each month</summary>`:''}${t.items.map(i=>`<div class="approval-card"><h3>${esc(plainChangeCopy(i.title||'Proposed change'))}</h3>${isReplacedItem(i)?pill(statusWords('replaced'),ticketTone('replaced')):pill(statusWords(t.status==='committed'&&i.status==='approved'?'committed':i.status),ticketTone(t.status==='committed'&&i.status==='approved'?'committed':i.status))}
 ${i.status==='rejected'&&i.note?`<p>${isReplacedItem(i)?'':'Rejected: '}${esc(i.note)}</p>`:''}
 ${i.item_type === 'update_task' ? submissionEvidence(i.after?.review_history?.at(-1)) : ''}
 ${active && typeof wmPreviewControl === "function" ? wmPreviewControl(i,t.id) : ""}${proposedValues(i,i.after)}${approvalFiles(i)}<details><summary>Every field</summary>${i.before?`<h4>Before</h4>${proposedValues(i,i.before)}<h4>After</h4>`:''}${evidenceGrid(i)}</details>
 ${approvalWarnings(i)}<div class="approval-buttons">${buttons(i)}</div></div>`).join('')}${yearBudget?'</details>':''}
 ${oneStep?`<div class="change-approval">${checks}<button class="btn btn-primary" data-action="approve-save-change" data-id="${t.id}">${pending.length>1?"Approve and save all":reviewWorkItem(t)?"Approve the work":"Approve and save"}</button></div>`:''}
 ${active&&t.can_approve!==true&&pending.length>0?`<p class="muted">${esc(t.reason||'An authorized reviewer needs to review this change.')}</p>`:''}
 ${canSave?`<button class="btn btn-primary" data-action="commit-ticket" data-id="${t.id}">Save approved changes</button>`:''}
 ${active&&state.user?.id===t.submitter_id&&t.items.some(i=>['pending','returned'].includes(i.status))&&!t.items.some(i=>i.status==='approved')?`<button class="btn btn-secondary" data-action="withdraw-ticket" data-id="${t.id}">Take this request back</button>`:''}
 ${active&&pending.length>1&&pending.every(i=>i.can_reject===true)?`<button class="btn btn-danger" data-action="reject-all-ticket" data-id="${t.id}">Reject all ${pending.length}</button>`:''}
 ${reviewStatus==='committed'&&isAdmin()?(t.can_undo?`<button class="btn btn-danger" data-action="reverse-ticket" data-id="${t.id}">Undo save</button>`:t.undo_note?`<p class="muted ticket-undo-note">${esc(t.undo_note)}</p>`:''):''}
 <details><summary>History of this request</summary><div class="ticket-transcript">${(t.conversation||[]).map(m=>`<p>${m.speaker==='user'?'':m.speaker==='system'?'':'<strong>Ask Sensy:</strong> '}${text(m.speaker==='user'&&!m.text.startsWith('Typed form reviewed as a draft')?m.text:changeRequestSummary(m.text))}</p>`).join('')}</div></details>
 </div></section>`;
}

function approvalWarnings(item){
 return flagLines(item.flags).map(line=>`<p class="preview-flag">${esc(line)}</p>`).join('');
}
function approvalFiles(c){
 const links=(c.attachments||[]).map(file=>{
  const path=`/api/expense-images/${Number(file.id)}`+(file.ticket_id?`?ticket_id=${Number(file.ticket_id)}`:'');
  const label=esc(file.filename);
  const content=file.is_image?`<img src="${esc(path)}" alt="${label}" loading="lazy">`:label;
  return `<a href="${esc(path)}" target="_blank" rel="noopener">${content}</a>`;
 });
 return links.length?`<p class="approval-files">${links.join('')}</p>`:'';
}
function approvals(){return tickets();}
function projectNames(ids){const names=Object.fromEntries((state.projects||[]).map(p=>[p.id,p.name]));return (ids||[]).map(id=>names[id]||('#'+id)).join(', ');}
function personNamed(id){const u=(state.users||[]).find(x=>x.id===Number(id));return u?.display_name||u?.username||'this person';}
// Closing an account names the person and the work they still hold, so nothing is left with somebody who has gone.
async function askCloseAccount(id){const u=(state.users||[]).find(x=>x.id===id)||{},names=new Set([u.display_name,u.username].filter(Boolean));
 const open=(state.tasks||[]).filter(t=>names.has(t.assignee)&&!(t.is_closed??t.status==='done'));
 const typed=await askFields(`Close ${personNamed(id)}’s account`,`<p>They are signed out everywhere and can’t sign in again.</p>${open.length?`<p><strong>${open.length} open task${open.length===1?'':'s'}</strong> stay${open.length===1?'s':''} in their name: ${open.slice(0,5).map(t=>esc(t.title)).join('; ')}${open.length>5?`; and ${open.length-5} more`:''}. Give ${open.length===1?'it':'them'} to somebody else in Tasks.</p>`:'<p>They have no open tasks.</p>'}
  <label class="field"><span>Why is the account being closed?</span><textarea class="form-input" name="reason" rows="2" maxlength="300" required></textarea></label>`,'Close account',v=>v.reason.trim().length<5?'Write at least 5 characters.':'');
 return typed?typed.reason:null;}
// What a new role changes is said before it is chosen: which projects they see, and that they sign in again.
async function askNewRole(id){const u=(state.users||[]).find(x=>x.id===id)||{};
 const roles=['manager','architect','site_engineer','accounts','viewer'].filter(r=>r!==u.role);
 return askFields(`Change ${personNamed(id)}’s role`,`<p>Now: <strong>${esc(roleDisplayLabel(u.role))}</strong>. They are signed out, and the new role starts when they sign in again. Managers and accounts see every project; the other roles see only the projects they are added to.</p>
  <label class="field"><span>New role</span><select class="form-input" name="role" required><option value="">Choose a role</option>${roles.map(r=>`<option value="${r}">${esc(roleDisplayLabel(r))}</option>`).join('')}</select></label>
  <label class="field"><span>Why is it changing?</span><textarea class="form-input" name="reason" rows="2" maxlength="300" required></textarea></label>`,'Change role',v=>!v.role?'Choose the new role.':v.reason.trim().length<5?'Write at least 5 characters.':'');}
function peopleButton(p){return isAdmin()?`<button class="btn btn-secondary btn-sm" data-action="project-members" data-id="${Number(p.id)}">People</button>`:'';}
function userActions(x){if(x.role==='admin'||x.id===state.user?.id)return '<span class="muted">Owner</span>';
 return `<div class="row-actions"><button class="btn btn-secondary btn-sm" data-action="user-edit-details" data-id="${Number(x.id)}">Change details</button><button class="btn btn-secondary btn-sm" data-action="user-role" data-id="${Number(x.id)}">Change role</button><button class="btn btn-secondary btn-sm" data-action="user-toggle" data-id="${Number(x.id)}" data-active="${x.active?'1':'0'}">${x.active?'Close account':'Open account again'}</button>`+
  `<button class="btn btn-secondary btn-sm" data-action="reset-password" data-id="${Number(x.id)}">Reset password</button>`+
  `<button class="btn btn-secondary btn-sm" data-passkey-link="${Number(x.id)}">Sign-in link</button>`+
  `<button class="btn btn-secondary btn-sm" data-passkey-recover="${Number(x.id)}">Lost device</button>`+
  (x.two_factor?`<button class="btn btn-secondary btn-sm" data-action="user-reset-2fa" data-id="${Number(x.id)}">Reset two-factor</button>`:'')+`</div>`;}
/* Owner decision: the salary on a person's profile gives their hourly cost (salary ÷ hours worked in a month). Only the
   owner sees this screen; everyone else sees just the hourly cost on project time. */
function salaryLine(x){const s=x.salary;
 return `<div class="muted">${s?`Salary ${esc(inr(s.monthly_salary_paise/100))} a month · ${esc(inr(s.hourly_cost_paise/100))} an hour from ${esc(dayText(s.effective_from))} (${Number(s.monthly_hours)} hours a month)`:'No salary set'}</div>`+
  `<button class="btn btn-secondary btn-sm" data-action="set-salary" data-id="${Number(x.id)}" data-name="${esc(x.display_name)}">Set salary</button>`;}
function team(){const me=state.user||{};return head('Team and roles','Create logins, control access and assign people to projects.','Add person','user')+'<div id="inviteSlot"></div>'+
 (isAdmin()&&!me.two_factor?`<div class="notice warn">Your Admin account has no two-factor login yet. <button class="btn btn-secondary btn-sm" data-view="account">Set it up</button></div>`:'')+
 `<section class="panel"><div class="panel-head"><div><div class="panel-title">Team accounts</div><div class="panel-sub">The owner, managers and accounts see every project. Everyone else sees only projects you assign (Projects → People).</div></div></div><div class="table-wrap"><table class="data-table team-table"><thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Projects</th><th>Two-factor</th><th>Status</th><th>Actions</th></tr></thead><tbody>${state.users.map(x=>`<tr><td data-label="Name"><strong>${esc(x.display_name)}</strong> <button type="button" class="btn btn-secondary btn-sm team-more" data-team-more aria-expanded="false">${esc(statusWords(x.role))}<span class="sr-only">, show details of ${esc(x.display_name)}</span></button>${salaryLine(x)}${x.custom_fields?.length?`<details><summary>Extra details</summary><dl class="change-values">${x.custom_fields.map(field=>`<dt>${esc(field.label)}</dt><dd>${esc(field.value)}</dd>`).join('')}</dl></details>`:''}</td><td data-label="Username">${esc(x.username)}</td><td data-label="Role">${pill(x.role.replaceAll('_',' '),'gray')}</td><td data-label="Projects">${x.sees_all_projects?'All projects':esc(projectNames(x.project_ids)||'None assigned')}</td><td data-label="Two-factor">${x.two_factor?pill('On','good'):pill('Off','gray')}</td><td data-label="Status">${x.active?'Active':pill('Deactivated','critical')}</td><td data-label="Actions">${userActions(x)}</td></tr>`).join('')}</tbody></table></div></section>`;}
// On a phone each person is one line; pressing it shows their details and buttons.
document.addEventListener('click',e=>{const b=e.target.closest?.('[data-team-more]');if(!b)return;const row=b.closest('tr');b.setAttribute('aria-expanded',String(row.classList.toggle('is-open')));});
function accountField(form,label,name,type='password',autocomplete='off',extra=''){return `<div class="field"><label for="${form}-${name}">${label}</label><input class="form-input" id="${form}-${name}" name="${name}" type="${type}" autocomplete="${autocomplete}" required ${extra}></div>`;}
function codeField(form){return accountField(form,'6-digit code from your app (or a recovery code)','code','text','one-time-code','minlength="6" maxlength="40"');}
function twoFactorBody(){const t=state.twoFactor||{},setup=state.twoFactorSetup,codes=state.recoveryCodes;
 if(codes)return `<p><strong>Save these recovery codes now.</strong> Each one works once if you lose your phone. They will not be shown again.</p><ol class="recovery-codes">${codes.map(c=>`<li><code>${esc(c)}</code></li>`).join('')}</ol><button class="btn btn-primary" data-action="dismiss-codes">I have saved these codes</button>`;
 if(setup){const key=(setup.secret||'').match(/.{1,4}/g)?.join(' ')||'';
  return `<ol class="steps"><li>Install an authenticator app on your phone (Google Authenticator, Microsoft Authenticator, Authy or 1Password).</li><li>Scan the QR code in your authenticator app.<img class="authenticator-qr" src="data:image/png;base64,${esc(setup.qr_png)}" alt="Two-factor setup code"> On your phone, you can also tap <a class="btn btn-secondary btn-sm" href="${esc(setup.otpauth_uri)}">Add to authenticator app</a>, or choose “enter a setup key” in the app and type this key:<div class="secret-key"><code>${esc(key)}</code></div></li><li>Enter the 6-digit code the app shows.</li></ol>
  <form id="twoFactorEnableForm" class="form-grid">${accountField('tfe','6-digit code','code','text','one-time-code','inputmode="numeric" minlength="6" maxlength="6"')}<div class="row-actions"><button class="btn btn-primary" type="submit">Turn on two-factor login</button><button class="btn btn-secondary" type="button" data-action="cancel-2fa-setup">Cancel</button></div></form>`;}
 if(!t.enabled)return `<p class="muted">After you turn this on, signing in needs your password and a 6-digit code from your phone. ${t.required?'<strong>Required for the Admin account.</strong>':'Strongly recommended for the Admin and anyone who approves money.'}</p><form id="twoFactorSetupForm" class="form-grid">${accountField('tfs','Confirm your password','password','password','current-password')}<button class="btn btn-primary" type="submit">Set up two-factor login</button></form>`;
 return `<p>Two-factor login is on. Recovery codes left: <strong>${Number(t.recovery_codes_left||0)}</strong>.</p>
  <details class="account-more"><summary>Moving to a new phone</summary><p class="muted">Confirm with your current app or a recovery code. Then enter a code from the new phone to finish.</p><form id="twoFactorSetupForm" class="form-grid">${accountField('tfr','Confirm your password','password','password','current-password')}${codeField('tfr')}<button class="btn btn-secondary" type="submit">Set up on a new phone</button></form></details>
  <details class="account-more"><summary>Get new recovery codes</summary><form id="twoFactorCodesForm" class="form-grid">${accountField('tfc','Your password','password','password','current-password')}${codeField('tfc')}<button class="btn btn-secondary" type="submit">Replace my recovery codes</button></form></details>
  ${t.required?'':`<details class="account-more"><summary>Turn off two-factor login</summary><form id="twoFactorDisableForm" class="form-grid">${accountField('tfd','Your password','password','password','current-password')}${codeField('tfd')}<button class="btn btn-secondary" type="submit">Turn off</button></form></details>`}`;}
// A full copy of the business records as one file (Admin only). It lived on the AI settings page, which had nothing to do with it.
const safetyExportPanel=()=>`<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Copy of your records</div><div class="panel-sub">Download every project, cost, task and money record as one file.</div></div><a class="btn btn-secondary" href="/api/export" download="studioos-export.json">Download records</a></div></section>`;
function safetyView(){const s=state.safety;const label={ok:['All good','good'],warn:['Check soon','warn'],fail:['Action needed','critical']};
 if(!s)return head('Data safety','Backups, the off-site safety copy and restore checks.')+empty('⛨','No status yet','The backup service has not reported yet.')+safetyExportPanel();
 const [word,variant]=label[s.overall]||label.fail;
 return head('Data safety','Backups, the off-site safety copy and restore checks. Checked automatically.')+
 `<section class="panel"><div class="panel-head"><div><div class="panel-title">Overall</div><div class="panel-sub">${s.environment==='production'?'Live data':s.environment==='test'?'Test copy (not live data)':'Development'} · ${s.updated_at?'updated '+esc(time(s.updated_at)):'no report yet'}</div></div>${pill(word,variant)}</div><div class="panel-body"><div class="safety-list">${s.checks.map(c=>`<div class="safety-row ${esc(c.level)}"><span class="safety-icon">${c.level==='ok'?'✓':c.level==='warn'?'!':'✕'}</span><div><div class="safety-title">${esc(c.title)}</div><div class="muted">${esc(c.detail)}</div></div></div>`).join('')}</div></div></section>
 <section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">If something goes wrong</div><div class="panel-sub">Step-by-step recovery instructions are included with your StudioOS operations guide.</div></div></div><div class="panel-body"><ol class="steps"><li>A backup is a snapshot. Changes made since that snapshot may be missing. Check the last successful backup and restore status before relying on it.</li><li>You can inspect an older backup as a separate copy without touching live records.</li><li>Before rolling back, follow the recovery guide and verify that a separate copy of the current data is available.</li></ol></div></section>`+safetyExportPanel();}
function account(){const t=state.twoFactor||{};return head('My account','Your profile, password and two-factor login.')+'<div id="myProfileSlot"></div>'+
 (state.mustSetup2fa?'':'<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Email, calendar, Todoist and quiet hours</div><div class="panel-sub">How notices reach you, and when they wait.</div></div><button type="button" class="btn btn-secondary btn-sm" data-notice-choices>Choose</button></div></section>')+
 (state.mustSetup2fa?`<div class="notice warn">Two-factor login is required for the Admin account. Finish the setup below to unlock StudioOS.</div>`:'')+
 `<div class="grid-2"><section class="panel"><div class="panel-head"><div><div class="panel-title">Two-factor login</div><div class="panel-sub">A code from your phone as well as your password.</div></div>${pill(t.enabled?'On':'Off',t.enabled?'good':'warn')}</div><div class="panel-body">${twoFactorBody()}</div></section>
 <section class="panel"><div class="panel-head"><div><div class="panel-title">Change password</div><div class="panel-sub">Your other devices will be signed out.</div></div></div><div class="panel-body"><form id="changePasswordForm" class="form-grid">${accountField('cp','Current password','current_password','password','current-password')}${accountField('cp','New password (12+ characters)','new_password','password','new-password','minlength="12"')}${accountField('cp','Repeat new password','repeat_password','password','new-password','minlength="12"')}<button class="btn btn-primary" type="submit">Change password</button></form></div></section></div>`+(typeof passkeyPanel==='function'?passkeyPanel():'');}


document.addEventListener('click',e=>{if(e.target.closest('[data-notice-choices]')){e.stopPropagation();window.openNoticeChoices?.();}});
// What each automatic check does, in plain words. The names in the code stay in the code.
const CHECK_WORDS={'schema-reviewer':['New kinds of information','Looks at a new record type or field before it is added, and warns when the same thing already exists.'],
 'financial-auditor':['Money entries','Looks for amounts that do not add up, a bill entered twice, and an entry without its proof.'],
 'project-coordinator':['Project dates','Looks for late tasks and work waiting for other work.'],
 'document-controller':['Files and drawings','Looks for old drawing versions and files without a place.'],
 'data-quality':['Missing details','Looks for records that miss a name, a date or a project.'],
 'context-manager':['Long chats','Keeps a short summary of a long chat, so answers stay on the point. Your messages are never removed.']};
const SAFETY_WORDS={before_schema_migration:'A backup is made and checked before every upgrade. The upgrade stops if the backup fails.',
 business_write:'Every change to a record is written down with who made it and when.',
 chat_message:'Every chat message is kept as it was written.',context_compaction:'A long chat gets a summary. The messages behind it stay.'};
function agents(){
 const a=state.agents||{agents:[],hooks:[],write_events:0,chat_messages:0,context_summaries:0};
 const row=(title,words,on)=>`<div class="provider-row"><div><div class="provider-title">${esc(title)}</div><div class="provider-desc">${esc(words)}</div></div>${pill(on?'On':'Missing',on?'good':'critical')}</div>`;
 return head('Automatic checks','What StudioOS checks by itself. A check only warns; a person always decides.')+
  `<div class="stats"><div class="stat"><div class="stat-top">Changes written down</div><div class="stat-value">${a.write_events||0}</div></div><div class="stat"><div class="stat-top">Chat messages kept</div><div class="stat-value">${a.chat_messages||0}</div></div></div>`+
  `<div class="grid-2"><section class="panel"><div class="panel-head"><div><div class="panel-title">What is checked</div></div></div><div class="panel-body">${(a.agents||[]).map(x=>{const [title,words]=CHECK_WORDS[x.id||x.slug]||[x.name,''];return row(title,words,x.defined);}).join('')}</div></section>`+
  `<section class="panel"><div class="panel-head"><div><div class="panel-title">What always happens</div></div></div><div class="panel-body">${(a.hooks||[]).map(x=>row(SAFETY_WORDS[x.event]||statusWords(x.event),'',x.status==='enabled')).join('')}</div></section></div>`+
  `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Check an idea first</div><div class="panel-sub">Write what you would like to keep track of. You see whether StudioOS already has a place for it. Nothing is changed.</div></div></div><div class="panel-body"><form id="agentReviewForm" class="chat-form"><textarea id="agentReviewInput" aria-label="Your idea" class="chat-input" rows="2" placeholder="For example: keep each supplier’s GST number and their advances" required></textarea><button class="btn btn-primary" type="submit">Check</button></form><div id="agentReviewResult" class="muted mt-12">No idea checked yet.</div></div></section>`;}

document.addEventListener('DOMContentLoaded',()=>{try{window.__pristineState=JSON.parse(JSON.stringify(state));}catch(e){}});   // every screen's starting values, taken once all scripts have loaded
function clearSessionData(){
 state.chatController?.abort();const keep=new Set(['sessionId','session']);for(const k of Object.keys(state)){if(!keep.has(k))delete state[k];}
 if(window.__pristineState)Object.assign(state,JSON.parse(JSON.stringify(window.__pristineState)));
 if(typeof clearUniversalSession==='function')clearUniversalSession();
 if(typeof chatOffer!=='undefined')chatOffer=null;
 if(typeof ppPhotoFor!=='undefined')ppPhotoFor=null;
 if(typeof flowClearHold==='function')flowClearHold();
 const overlays=$('ovRoot');if(overlays){overlays.hidden=true;overlays.replaceChildren();}
 const outbox=$('outboxChip');if(outbox){outbox.hidden=true;outbox.replaceChildren();}
 const main=$('mainContent');if(main)main.innerHTML='';}   // nothing from the previous person stays in memory or on screen
const AUTH_SCREENS={
 loginForm:['Welcome to StudioOS',"Sign in to your studio's private command centre.",'loginUsername'],
 setupForm:['Set up StudioOS','Create the owner account. This is done once. The setup code is in the settings you installed StudioOS with.','setupCode'],
 forgotForm:['Reset your password','You need your phone and one of the recovery codes saved when you turned on two-factor login.','forgotUsername'],
 emailForm:['Add your email','StudioOS sends your work reminders here. You need an email address to continue.','myEmail'],
 resetForm:['Reset your password','We will email you a link to set a new one.','resetEmail'],
 profileForm:['Set up your profile','Your team sees your name and photo. Your phone number is how the studio reaches you.','profileName']};
function showAuthForm(id){
 for(const key of Object.keys(AUTH_SCREENS)){const form=$(key);form.hidden=key!==id;if(key!==id&&key!=='loginForm')form.reset();}
 const [title,intro,focus]=AUTH_SCREENS[id];$('authTitle').textContent=title;$('authIntro').textContent=intro;
 if(id==='loginForm')loginStep(false);
 $('loginError').classList.remove('ok');for(const id of ['setupError','forgotError','emailError','resetError','profileError'])$(id).textContent='';$(focus).focus();
}
async function offerGoogle(){try{$('googleLogin').hidden=!(await api('/api/auth/google/status')).sign_in;}catch(error){/* the button stays hidden */}}
offerGoogle();
async function offerSetup(){try{if((await api('/api/auth/setup')).needed&&!state.user)showAuthForm('setupForm');}catch(error){/* the sign-in form stays */}}
async function authSubmit(e,errorId,busyText,send){
 e.preventDefault();const form=e.target,error=$(errorId),btn=form.querySelector('.auth-submit');error.textContent='';
 if(btn.disabled)return;
 const v=Object.fromEntries(new FormData(form));
 if((v.password??v.new_password)!==v.repeat){error.textContent='The two passwords do not match.';return;}
 delete v.repeat;
 const prev=btn.innerHTML;btn.disabled=true;btn.setAttribute('aria-busy','true');btn.textContent=busyText;
 try{await send(v);}
 catch(err){error.textContent=err.status===403&&typeof err.data?.detail==='string'?err.data.detail:err.message;}
 finally{btn.disabled=false;btn.removeAttribute('aria-busy');btn.innerHTML=prev;}
}
$('forgotOpen').addEventListener('click',async()=>{const name=$('loginUsername').value;
 let byEmail=false;try{byEmail=(await api('/api/auth/reset/status')).email;}catch(e){/* the phone codes still work */}
 if(byEmail){showAuthForm('resetForm');if(name.includes('@'))$('resetEmail').value=name;}else{showAuthForm('forgotForm');$('forgotUsername').value=name;}});
$('resetCodes').addEventListener('click',()=>{const name=$('loginUsername').value;showAuthForm('forgotForm');$('forgotUsername').value=name;});
$('resetBack').addEventListener('click',()=>showAuthForm('loginForm'));
$('resetForm').addEventListener('submit',e=>authSubmit(e,'resetError','Sending…',async v=>{
 const r=await api('/api/auth/reset/request',{method:'POST',body:JSON.stringify({email:v.email.trim()})});
 showAuthForm('loginForm');$('loginPassword').value='';$('loginError').textContent=r.message;$('loginError').classList.add('ok');
}));
$('forgotBack').addEventListener('click',()=>showAuthForm('loginForm'));
$('setupForm').addEventListener('submit',e=>authSubmit(e,'setupError','Creating…',async v=>{
 const r=await api('/api/auth/setup',{method:'POST',body:JSON.stringify(v)});
 if(r.enrolment_link){showAuthForm('loginForm');passkeyLinkDialog(v.display_name,r.enrolment_link,r.enrolment_expires_at,false);return;}   // passwords are off: the owner makes the first passkey with this link
 showAuthForm('loginForm');state.view=homeViewFor(r.user&&r.user.role);signedIn(r);await refresh();switchView(state.view);
}));
$('forgotForm').addEventListener('submit',e=>authSubmit(e,'forgotError','Saving…',async v=>{
 const r=await api('/api/auth/forgot-password',{method:'POST',body:JSON.stringify(v)});
 showAuthForm('loginForm');$('loginUsername').value=v.username;$('loginPassword').value='';
 $('loginError').textContent=`Password changed. Wait for a new code on your phone, then sign in. Recovery codes left: ${Number(r.recovery_codes_left)}.`;
}));
$('emailForm').addEventListener('submit',e=>authSubmit(e,'emailError','Saving…',async v=>{
 const email=v.email.trim();
 if(email.toLowerCase()!==v.email_again.trim().toLowerCase())throw new Error('The two email addresses do not match.');
 await api('/api/auth/email',{method:'POST',body:JSON.stringify({email})});
 $('emailForm').reset();if(state.profileNeeded)await askForProfile();else enterApp();
 api('/api/notifications/email/test',{method:'POST'}).then(()=>notify('Email saved. We sent you a test email.')).catch(()=>notify('Email saved. A test email could not be sent yet.'));
}));
$('emailSignOut').addEventListener('click',signOut);
let profileShown={};   // what the account already holds, so a box this screen does not show is saved unchanged
async function askForProfile(){
 document.querySelector('.shell').inert=true;$('loginLayer').classList.remove('hidden');$('profileForm').reset();$('setupPhotoShown').hidden=true;showAuthForm('profileForm');
 profileShown=await api('/api/me/profile');
 for(const [id,key] of [['profileName','display_name'],['profilePhone','phone'],['profileBorn','date_of_birth'],['profileAddress','address']])if(!$(id).value)$(id).value=profileShown[key]||'';
 if(profileShown.photo){$('setupPhotoShown').src=profileShown.photo;$('setupPhotoShown').hidden=false;}
}
$('profileForm').addEventListener('submit',e=>authSubmit(e,'profileError','Saving…',async v=>{
 const picture=$('profilePhoto').files[0];
 if(picture){   // the photo first: the phone number is what finishes this screen
  let small;try{small=await smallPhoto(picture);}catch(err){throw new Error('That picture could not be read. Choose a JPG or PNG, or leave it out.');}
  await api('/api/me/profile/photo',{method:'PUT',body:JSON.stringify({photo_base64:small})});window.forgetPeoplePhotos?.();}
 const saved=await api('/api/me/profile',{method:'PUT',body:JSON.stringify({display_name:v.display_name,phone:v.phone,date_of_birth:v.date_of_birth,address:v.address,about:profileShown.about||''})});
 state.profileNeeded=false;if(state.user){state.user.display_name=saved.display_name;updateIdentity();}
 $('profileForm').reset();enterApp();
 api('/api/notifications/email').then(s=>notify(s.configured&&s.has_email&&s.mode!=='off'?'Profile saved. Important notices will also come to your email.':'Profile saved.')).catch(()=>notify('Profile saved.'));
}));
$('profileSignOut').addEventListener('click',signOut);
function showLogin(message=''){
 keepTyping();
 for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();
 state.session=(state.session||0)+1;
 clearSessionData();
 state.user=null;state.mustSetup2fa=false;state.twoFactorSetup=null;state.recoveryCodes=null;state.sessionId='';
 sessionStorage.removeItem('studioos-chat-id');
 try{sessionStorage.removeItem('studioos-chat-turn');}catch(e){}   // an unfinished chat turn belongs to the person who sent it
 document.querySelector('.shell').inert=true;
 $('sidebar').classList.remove('open');
 $('toasts').replaceChildren();
 $('loginError').textContent=message;
 $('loginLayer').classList.remove('hidden');
 siteOffHide();siteOffOffer(navigator.onLine===false);
 showAuthForm('loginForm');
}
function updateIdentity(){
 const env=state.settings?.environment||'development';
 $('envLabel').dataset.env=env;document.body.dataset.env=env;$('envText').textContent=({production:'LIVE DATA',test:'TEST COPY · NOT LIVE',development:'DEVELOPMENT'})[env]||'DEVELOPMENT';
 const fin=hasFinance(),approver=isApprover(),admin=isAdmin();
 document.querySelectorAll('.finance-only').forEach(x=>x.classList.toggle('allowed',fin));
 document.querySelectorAll('.approver-only').forEach(x=>x.classList.toggle('allowed',approver));
 document.querySelectorAll('.admin-only').forEach(x=>x.classList.toggle('allowed',admin));
 const displayName=state.user?.display_name||state.user?.username||'StudioOS';
 $('userDisplay').textContent=displayName;
 $('userRole').textContent=roleDisplayLabel(state.user?.role);
 const footAvatar=document.querySelector('.foot-user .avatar');
 if(footAvatar)footAvatar.textContent=displayName.slice(0,1).toUpperCase();
 if(state.user)window.showOwnPhoto?.();
 applyRoleMenu();
}
function signedIn(r){state.user=r.user;state.roles=r.roles||{};state.mustSetup2fa=!!r.two_factor_setup_required;if(state.mustSetup2fa)state.view='account';$('loginError').textContent='';$('toasts').replaceChildren();state.profileNeeded=!!r.profile_needed&&!state.mustSetup2fa;
 if(r.email_needed)askForEmail();else if(state.profileNeeded)askForProfile().catch(err=>{$('profileError').textContent=err.message;});else enterApp();}
function enterApp(){$('loginLayer').classList.add('hidden');document.querySelector('.shell').inert=false;}
function askForEmail(){document.querySelector('.shell').inert=true;$('loginLayer').classList.remove('hidden');showAuthForm('emailForm');}   // nobody goes further without an address that reminders can reach
async function initialize(){try{let r=await api('/api/auth/me');signedIn(r);await refresh();}catch(err){if(err instanceof TypeError&&siteOffStart())return;showLogin();if(err instanceof TypeError)$('loginError').textContent='StudioOS cannot be reached. Check your connection.';offerSetup();}}   // no answer at all is not a refusal: site work can go on (offline.js)
/* Sign-in in two steps: once the password is accepted, only the code is asked for. */
function onCodeStep(){return $('loginForm').classList.contains('code-step');}
function codeMode(recovery){const input=$('loginOtp');input.value='';input.setAttribute('inputmode',recovery?'text':'numeric');input.setAttribute('autocomplete',recovery?'off':'one-time-code');input.setAttribute('autocapitalize','none');
 input.placeholder=recovery?'Recovery code':'6-digit code';$('otpRecovery').textContent=recovery?'Use the app code instead':'Use a recovery code';$('otpRecovery').dataset.recovery=recovery?'1':'';}
function loginStep(code){$('loginForm').classList.toggle('code-step',code);$('otpField').hidden=!code;$('loginBack').hidden=!code;codeMode(false);
 const submit=$('loginForm').querySelector('.auth-submit'),main=code||$('passkeyLogin').hidden;submit.classList.toggle('btn-primary',main);submit.classList.toggle('btn-secondary',!main);   // main button unless passkey is offered
 if(!code)return;
 $('authTitle').textContent='Enter your code';$('authIntro').textContent=`Open your authenticator app and enter the code for ${$('loginUsername').value}.`;$('loginOtp').focus();}
$('loginOtp').addEventListener('input',()=>{if(!$('otpRecovery').dataset.recovery&&/^\d{6}$/.test($('loginOtp').value.replace(/\s/g,'')))$('loginForm').requestSubmit();});   // the sixth digit signs in
$('otpRecovery').addEventListener('click',()=>{codeMode(!$('otpRecovery').dataset.recovery);$('loginOtp').focus();});
$('loginBack').addEventListener('click',()=>showAuthForm('loginForm'));
$('loginForm').addEventListener('submit',async e=>{
 e.preventDefault();$('loginError').textContent='';
 const btn=$('loginForm').querySelector('.auth-submit');
 if(btn&&btn.disabled)return;
 const prev=btn?btn.innerHTML:'';
 if(btn){btn.disabled=true;btn.setAttribute('aria-busy','true');btn.textContent='Signing in…';}
 try{let r=await api('/api/auth/login',{method:'POST',body:JSON.stringify({username:$('loginUsername').value,password:$('loginPassword').value,otp:$('loginOtp').value})});
  $('loginPassword').value='';loginStep(false);state.view=homeViewFor(r.user&&r.user.role);signedIn(r);await refresh();switchView(state.view);}
 catch(err){let message=err.message;
  if(err.data?.otp_required){if(onCodeStep()){$('loginOtp').value='';$('loginOtp').focus();}else{loginStep(true);message='';}}   // the first ask is the next step, not an error
  else if(err.status===401&&onCodeStep())showAuthForm('loginForm');   // the password is no longer accepted: back to it
  $('loginError').textContent=message;siteOffOffer(err instanceof TypeError);}
 finally{if(btn){btn.disabled=false;btn.removeAttribute('aria-busy');btn.innerHTML=prev;}}
});
async function confirmSignOut(owner){   // photos that never reached StudioOS are named before they are deleted
 const n=await outboxUnsentPhotos(owner).catch(()=>0);
 if(!n)return askConfirm('Sign out of StudioOS?', 'Sign out');
 const one=n===1,them=one?'it':'them';
 return askConfirm(`${one?'1 photo has':n+' photos have'} not been sent. Signing out deletes ${them} from this phone. To keep ${them}, stay signed in and send first.`, 'Delete and sign out');
}
async function forgetSiteWork(owner){sitePackClear();await siteStoreClear().catch(()=>{});await clearOfflinePhotos(owner).catch(()=>{});}   // only at a sign-out the person confirmed: a session that ends by itself must never lose a photo
async function signOut(){
 const session=state.session, button=$('logoutBtn');
 if(!state.user||button.disabled)return;
 button.disabled=true;
 try{
  const owner=state.user.id;
  if(!await confirmSignOut(owner)||state.session!==session)return;
  await api('/api/auth/logout',{method:'POST'});
  await forgetSiteWork(owner);
  showLogin();
 }catch(error){if(state.session===session)notify(error.message,true);}
 finally{button.disabled=false;}
}
$('logoutBtn').addEventListener('click',signOut);
window.addEventListener('popstate',()=>{
 if(!state.user&&$('loginLayer').classList.contains('hidden'))showLogin();
});
function render(){try{updateIdentity();const views={overview,assistant,tickets,newtypes:newTypesView,universal:universalView,ledger:ledgerView,projects,tasks,budget:budgets,site,documents,settings,approvals,team,agents,account,safety:safetyView};if(state.mustSetup2fa)state.view='account';$('mainContent').innerHTML=(views[state.view]||overview)();$('breadcrumb').textContent=({overview:'Overview',assistant:'Ask Sensy',tickets:'Change requests',newtypes:'Waiting for a place',universal:'Custom record types',ledger:'Accounting and setup',projects:'Projects',tasks:'Tasks',budget:'Budgets and costs',site:'Site reports',documents:'Documents',activity:'Activity log',settings:'AI settings',approvals:'Approvals',team:'Team and roles',agents:'Automatic checks',account:'My account',safety:'Data safety'})[state.view];document.querySelectorAll('.nav-link').forEach(b=>b.classList.toggle('active',b.dataset.view===state.view));if(state.view==='assistant'){const m=$('chatMessages');if(m)m.scrollTop=m.scrollHeight;}}catch(err){console.error('StudioOS render error',err);const mc=$('mainContent');if(mc)mc.innerHTML=`<section class="panel v-pad"><strong>This screen ran into a problem.</strong><p class="muted">${esc(err?.message||'Unexpected error')}</p><button type="button" class="btn btn-primary" data-view="home">Go to Home</button></section>`;}}
// M3: a screen whose first load failed says so and offers Try again, instead of "Loading…" for ever. Leaving the screen forgets it.
const loadFailed=new Set();let loadFailedWhy='';
function loadFailure(name,err){loadFailed.add(name);loadFailedWhy=err.message;render();}   // no pop-up as well: the page says it
function loadFailedBox(){return '<div class="notice fail" role="alert"><div>This could not load. '+(loadFailedWhy?esc(loadFailedWhy)+' ':'')+'<button type="button" class="btn btn-secondary btn-sm" data-retry-load>Try again</button></div></div>';}
document.addEventListener('click',e=>{if(e.target.closest?.('[data-retry-load]')){loadFailed.clear();if(state.refreshFailed?.length)refresh();else render();}});
function switchView(v){
 if(v!==state.view&&typeof uiToastLeaveErrors==='function')uiToastLeaveErrors();
 loadFailed.clear();
 if(state.view==='automations' && v!=='automations'){state.opsMode='tasks';state.opsFromRecords=false;}
 if(v==='me'&&state.view!=='me')state.meFrom=state.view;if((v==='approvals')!==(state.view==='approvals')){state.ticketPageOffset=0;state.ticketDetail=null;}state.view=v;document.body.classList.toggle('chat-mode',v==='assistant');render();$('sidebar').classList.remove('open');window.scrollTo(0,0);if(VIEW_DATA[v]&&state.user)return refresh();if((v==='tickets'||v==='tasks'||v==='approvals')&&state.user)return refresh();}
function optionsHtml(){const only=state.projects.length===1||state.scope?.project_id;return state.projects.length?(only?'':'<option value="">Choose a project…</option>')+state.projects.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join(''):'<option disabled>No projects — create one first</option>';}
function amountEcho(text){const t=String(text||'').trim().replace(/^(?:₹|rs\.?|inr)\s*/i,'');if(!/^[0-9][0-9,]*(\.[0-9]{1,2})?$/.test(t))return '';const whole=t.split('.')[0];if(whole.includes(',')&&!/^(?:[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}|[0-9]{1,3}(?:,[0-9]{3})+)$/.test(whole))return 'Check the commas, e.g. 1,25,000';const n=Number(t.replace(/,/g,''));if(!isFinite(n)||n<=0)return '';const words=n>=1e7?' ('+(n/1e7).toLocaleString('en-IN',{maximumFractionDigits:2})+' crore)':n>=1e5?' ('+(n/1e5).toLocaleString('en-IN',{maximumFractionDigits:2})+' lakh)':'';return inr(n)+words;}   // says the amount back as you type
const field=(label,name,type='text',placeholder='',required=true)=>`<div class="field"><label for="f-${name}">${label}</label><${type==='textarea'?'textarea':'input'} class="form-input" id="f-${name}" name="${name}" ${type==='amount'?'type="text" inputmode="decimal" autocomplete="off"':type!=='textarea'?`type="${type}"`:''} ${required?'required':''} placeholder="${esc(placeholder)}" ${type==='number'?'step="0.01" min="0"':''}>${type==='textarea'?'</textarea>':''}${type==='amount'?`<small class="muted amount-echo" data-amount-for="${name}" aria-live="polite"></small>`:''}</div>`;
function projectOwnerFields(options, project = {}, allowNew = false) {
 const {companies, clients} = options;
 const company = companies.find(row => row.id === project.company_id) || (companies.length === 1 ? companies[0] : null);
 const companyField = companies.length === 1
   ? '<div class="field"><label for="f-company_display">Company</label><input class="form-input" id="f-company_display" value="'+esc(company.name)+'" readonly><input type="hidden" name="company_id" value="'+Number(company.id)+'"></div>'
   : '<div class="field"><label for="f-company_id">Company</label><select id="f-company_id" name="company_id" class="form-input" required><option value="">Choose a company</option>'+companies.map(row=>'<option value="'+Number(row.id)+'"'+(row.id===company?.id?' selected':'')+'>'+esc(row.name)+'</option>').join('')+'</select></div>';
 const clientField = '<div class="field"><label for="f-client_id">Client (optional)</label><select id="f-client_id" name="client_id" class="form-input"><option value="">No client yet</option>'+clients.map(row=>'<option value="'+Number(row.id)+'"'+(row.id===project.client_id?' selected':'')+'>'+esc(row.name)+'</option>').join('')+(allowNew?'<option value="new">+ Add client</option>':'')+'</select></div>';
 const newClient = allowNew ? '<div class="field" id="newProjectClient" hidden><label for="f-client">New client name</label><input class="form-input" id="f-client" name="client" minlength="2" maxlength="200" disabled><small class="muted">Not in your contacts yet: the client is drafted first, with the project. Add their other details on that draft before approving.</small></div>' : '';
 return companyField + clientField + newClient;
}
function syncNewProjectClient(form) {
 const field = form.querySelector('#newProjectClient');
 if (!field) return;
 const addClient = form.elements.client_id.value === 'new';
 field.hidden = !addClient;
 form.elements.client.disabled = !addClient;
 form.elements.client.required = addClient;
}
function newClientMessage(saved) {
 return saved.new_client ? ' ' + saved.new_client + ' is new: approve the client draft along with the project.' : '';
}
function projectLinkValues(values) {
 const links = {company_id: Number(values.company_id)};
 if (values.client_id === 'new') links.client = values.client.trim();
 else links.client_id = Number(values.client_id) || null;
 return links;
}
const formSection=(title,body,hint='')=>`<fieldset class="form-section"><legend>${esc(title)}</legend>${hint?`<p class="form-section-hint">${esc(hint)}</p>`:''}<div class="form-section-body">${body}</div></fieldset>`;
// The three short forms below share the look of New task (fields.js: fcLead, fieldChip, fcFold): what it is about, one line of
// chips, and details that open when asked for.
const projectChip=()=>fieldChip({id:'f-project_id',label:esc(fieldLabel('task','project_id')),icon:'projects',control:`<select name="project_id" class="form-input" id="f-project_id" required>${optionsHtml()}</select>`});
function siteReportFormHtml(){
 const more=(key,label,placeholder,tag)=>fcFold(key,label,tag==='textarea'?`<textarea class="form-input" id="f-${key}" name="${key}" rows="2" aria-label="${label}" placeholder="${placeholder}"></textarea>`:`<input class="form-input" id="f-${key}" name="${key}" type="text" aria-label="${label}" placeholder="${placeholder}">`);
 return `<div class="fc">${fcLead('f-work_done','Work done today','name="work_done" required',{tag:'textarea',placeholder:'What work was done today?'})}
  <div class="fc-chips">${projectChip()}
   ${fieldChip({id:'f-date',label:'Report date',icon:'calendar',kind:'date',prefix:true,control:`<input class="form-input" id="f-date" name="date" type="date" required value="${localTodayIso()}" max="${localTodayIso()}">`})}
   ${fieldChip({id:'f-people_on_site',label:'People on site (number)',icon:'gang',kind:'text',unit:'on site',control:`<input class="form-input" id="f-people_on_site" name="people_on_site" type="number" required placeholder="People on site" step="1" min="0" inputmode="numeric">`})}</div>
  ${more('materials','Materials received','e.g. 40 bags cement')}${more('issues','Delays or problems','Anything that held work up','textarea')}${more('tomorrow','Plan for tomorrow','e.g. Start brickwork')}
  <div class="fc-bar"><span class="fc-adds">${fcQuick([['materials','Materials received','hardware'],['issues','Delays or problems','attention'],['tomorrow','Plan for tomorrow','calendar']])}</span></div></div>`;
}
function siteExpenseFormHtml(){
 return `<div class="fc">${fcLead('f-title','What was it for?','name="title" required')}
  ${fcLead('f-amount','Amount (₹, up to 5,000)','name="amount" required inputmode="decimal"',{cls:'fc-amount',before:'<span class="fc-rupee" aria-hidden="true">₹</span>',placeholder:'Amount, up to 5,000'})}
  <div class="fc-chips">${projectChip()}<span id="siteExpenseChips" class="fc-chips-more"></span></div>
  <div id="siteExpensePayment" class="fc-part">Loading Books options…</div>
  <p class="fc-note">Someone else approves it before it is saved (the owner can approve their own).</p></div>`;
}
function personFormHtml(){
 const extras=createFields('user').filter(f=>f.extra);
 const extra=f=>{const id='f-'+f.name;return fcFold('user-'+f.name,f.label,`<label class="sr-only" for="${esc(id)}">${esc(f.label)}</label>${regControl(f,id,'',f.custom?'custom.'+f.name:f.name)}`,Boolean(f.required),{keep:Boolean(f.required)});};
 return `<div class="fc">${fcLead('f-display_name',fieldLabel('person','display_name'),'name="display_name" required maxlength="150"',{placeholder:'Full name'})}
  <div class="fc-chips">${fieldChip({id:'f-role',label:'Role',icon:'me',prefix:true,control:`<select id="f-role" name="role" class="form-input" required><option value="architect">Architect</option><option value="site_engineer">Site engineer</option><option value="accounts">Accounts</option><option value="manager">Manager</option><option value="viewer">Viewer</option></select>`})}</div>
  <div class="fc-part"><div class="fc-grid">${fieldRow('person','username')}${fieldRow('person','password',{placeholder:'12 or more characters'})}</div></div>
  ${extras.map(extra).join('')}
  ${extras.length?`<div class="fc-bar">${fcTrayButton()}</div>${fcTray(extras.map(f=>['user-'+f.name,f.label,'draft',Boolean(f.required)]))}`:''}</div>`;
}
function formMarkup(type){const projectSelect=`<div class="field"><label for="f-project_id">${esc(fieldLabel('task','project_id'))}</label><select name="project_id" class="form-input" id="f-project_id" required>${optionsHtml()}</select></div>`;
 const extras=typeof extraCreateFields==='function'?extraCreateFields(type):'';
 if(type==='project')return fieldRow('project','name',{placeholder:'e.g. Villa A'})+projectOwnerFields(state.projectFormOptions, {}, true)+fieldRow('project','location')+fieldRow('project','client_phone')+field('Approved budget (₹)','budget','amount','',false)+extras;
 if(type==='task')return projectSelect+fieldRow('task','title',{placeholder:'e.g. Issue revised flooring drawings'})+assigneeField()+fieldRow('task','due_date')+extras;
 if(type==='user')return personFormHtml();
 if(type==='siteexpense')return siteExpenseFormHtml();
 if(type==='site')return siteReportFormHtml();
 return '';
}
async function peopleModal(projectId){const r=await api('/api/projects/'+Number(projectId)+'/members');const members=new Set(r.members.map(m=>m.user_id));
 const staff=(state.users||[]).filter(u=>!u.sees_all_projects&&u.active);const project=(state.projects||[]).find(p=>p.id===Number(projectId));
 const d=$('entryDialog');d.dataset.type='members';d.dataset.target=String(Number(projectId));$('modalTitle').textContent='People on '+(project?.name||'project');
 $('modalFields').innerHTML=`<p class="muted">${esc(r.note)}</p>`+(staff.length?`<div class="checkbox-list">${staff.map(u=>`<label class="checkbox-row"><input type="checkbox" name="user_ids" value="${Number(u.id)}" ${members.has(u.id)?'checked':''}> <span><strong>${esc(u.display_name)}</strong> · ${esc(roleDisplayLabel(u.role))}</span></label>`).join('')}</div>`:`<p>Nobody needs assigning yet: only architects, site engineers and viewers are picked project by project.</p>${isAdmin()?'<p><button type="button" class="btn btn-primary" id="peopleAddPerson">Add a person</button></p>':'<p class="muted">Ask the owner to add architects or site engineers in Team &amp; Roles.</p>'}`);
 const addPerson=$('peopleAddPerson');if(addPerson)addPerson.onclick=()=>{d.close();modal('user');};   // the empty list is a dead end without a way to add someone
 $('saveEntry').textContent='Save people';d.showModal();}
function resetPasswordModal(userId){const u=(state.users||[]).find(x=>x.id===Number(userId));const d=$('entryDialog');d.dataset.type='reset-password';d.dataset.target=String(Number(userId));
 $('modalTitle').textContent='Reset password for '+(u?.display_name||'employee');
 $('modalFields').innerHTML=`<p class="muted">They will be signed out everywhere and must use the new password. Tell them in person or by phone, not in a group chat.</p><div class="form-grid">${accountField('rp','New password (12+ characters)','new_password','password','new-password','minlength="12"')}</div>`;$('saveEntry').textContent='Reset password';d.showModal();}
function siteNoteHtml(note){return '<span class="site-note">'+String(note||'').split('\n').filter(l=>l.trim()).map(l=>'<span class="site-note-line">'+esc(l)+'</span>').join('')+'</span>';}   // F22: one labelled line per field, not one run-on paragraph
function composeSiteReport(v){const line=(label,text)=>String(text||'').trim()?label+': '+String(text).trim():'';return [line('Work done today',v.work_done),line('People on site',v.people_on_site),line('Materials received',v.materials),line('Delays or problems',v.issues),line('Plan for tomorrow',v.tomorrow)].filter(Boolean).join('\n');}   // the standard daily site report, saved as one note
function assigneeField(){   // a picker when the team list is available, so names are not typed (and mistyped)
 if(!peopleChoices().length)return fieldRow('task','assignee',{kind:'text',placeholder:'e.g. Ravi'});
 return fieldRow('task','assignee',{kind:'select',options:peopleChoices(),blank:'Not assigned yet'});}
function homeViewFor(role){return ({site_engineer:'home',accounts:'home',architect:'home',viewer:'home'})[role]||'assistant';}   // the first screen each role sees after signing in
const SITE_DRAFT_FIELDS=['project_id','work_done','people_on_site','materials','issues','tomorrow'];
function siteDraftKey(username){return 'studioos-site-draft:'+String(username||'');}
function saveSiteDraft(store,username,values){try{const kept={};for(const k of SITE_DRAFT_FIELDS)if(String(values[k]||'').trim())kept[k]=String(values[k]);if(Object.keys(kept).length)store.setItem(siteDraftKey(username),JSON.stringify(kept));else store.removeItem(siteDraftKey(username));}catch(e){}}   // a half-written site report stays on this phone until it is sent
function readSiteDraft(store,username){try{const raw=store.getItem(siteDraftKey(username));return raw?JSON.parse(raw):null;}catch(e){return null;}}
function clearSiteDraft(store,username){try{store.removeItem(siteDraftKey(username));}catch(e){}}
const IMMUTABLE_ITEM_KEYS=new Set(['id','idempotency_key','request_key','original_ticket_id','expected_digest','intake_id','record_type','record_id','expected','action','type_key','site_expense','expense_id','claim_id','receipt_intake_id','receipt_ids']);
function itemFieldPlan(after){   // how each field of a proposed item is edited; null when it has nested data (plainforms.js builds that form)
 const fields=[];for(const [k,v] of Object.entries(after||{})){if(['attachment_ids','receipt_ids'].includes(k)&&Array.isArray(v)){fields.push({key:k,kind:'readonly',value:v,display:v.length+(v.length===1?' file':' files')});continue;}
  if(k==='custom'&&v&&typeof v==='object'&&!Array.isArray(v)){
   for(const [key,value] of Object.entries(v))fields.push({key:'custom.'+key,kind:'text',value});
   continue;
  }
  if(v!==null&&typeof v==='object')return null;
  let kind='text';if(IMMUTABLE_ITEM_KEYS.has(k))kind='readonly';else if(k.endsWith('_paise'))kind='amount';else if(k==='project'||k==='project_id')kind='project';else if(k==='cost_id')kind='cost';else if(k==='assignee')kind='person';else if(/(^|_)date$/.test(k))kind='date';else if(['no_vendor','personal_payment'].includes(k))kind='boolean';else if(['vendor_id','receipt_id','paid_through_id'].includes(k))kind='optional-number';else if(typeof v==='number')kind='number';
  fields.push({key:k,kind,value:v});}
 return fields;}
// Financial drafts use typed line controls. Fields with no valid choices keep their saved value.
const factValue=(item,label)=>(item.facts||[]).find(f=>f.label===label)?.value;
async function sharedReviewPlan(item) {
 const data = item.after || {};
 if (typeof item.item_type !== 'string') return null;
 const financial = item.shared_review && /^(finance_|sales_)/.test(item.item_type);
 const leave = item.item_type==='people_leave_request';
 if (item.item_type==='people_attendance_fix') return [
  {key:'user_id',kind:'readonly',value:data.user_id,label:'Person',display:factValue(item,'Person')||'Person'},
  {key:'date',kind:'date',value:data.date,label:'Day to fix'},
  {key:'status',kind:'choice',value:data.status,label:'Mark the day as',required:true,options:[['present','Present'],['half_day','Present half the day'],['absent','Absent']]},
  {key:'note',kind:'text',value:data.note,label:'What happened'}];
 if (!financial && !leave) return itemFieldPlan(data)?.map(f=>/_id$/.test(f.key)&&f.key!=='project_id'&&typeof f.value==='number'&&(item.display_values?.[f.key]||f.key==='user_id')
  ?{...f,kind:'readonly',label:reviewLabel(item,f.key),display:item.display_values?.[f.key]||factValue(item,'Person')||'Saved choice'}:f) || null;
 const accountFields = new Set(['account_id','paid_through_id','expense_account_id','income_account_id','from_account_id','to_account_id']);
 const bankFields = new Set(['paid_through_id','from_account_id','to_account_id']);
 const [journal, bill, due, personLeave] = await Promise.all([
  financial && roleIn('MONEY_WRITE_ROLES') ? api('/api/books/journal-options').catch(()=>null) : null,
  item.item_type==='finance_direct_bill' && roleIn('MONEY_WRITE_ROLES') ? api('/api/books/bill-options').catch(()=>null) : null,
  financial && data.bill_id!=null && roleIn('MONEY_WRITE_ROLES') ? api('/api/books/bills-due').catch(()=>null) : null,
  leave ? api('/api/people/'+Number(data.user_id)+'/leave?year='+encodeURIComponent(String(data.from_date||localTodayIso()).slice(0,4))).catch(()=>null) : null,
 ]);
 const bills = [...(due?.overdue||[]),...(due?.due_this_week||[]),...(due?.due_later||[])];
 const currentBill = bills.find(row=>row.bill_id===data.bill_id && row.kind==='direct_bill');
 const entity = data.entity_id ?? currentBill?.entity_id;
 const optionsFor = (key, value, line) => {
  const names = line===null ? item.display_values : item.line_names?.[line];
  if(key==='bill_id' && /^finance_(?:direct_bill_)?payment$/.test(item.item_type)){
   return bills.filter(row=>row.kind===(item.item_type==='finance_direct_bill_payment'?'direct_bill':'po_bill')
    && row.entity_id===(entity??row.entity_id) && (row.available_payment_paise>0||row.bill_id===value))
    .map(row=>[row.bill_id,`${row.supplier_name} · ${row.invoice_number}`]);
  }
  if(!accountFields.has(key))return null;
  return (key==='account_id' && bill ? bill.accounts : journal?.accounts || []).filter(a=>a.entity_id===entity
   && (bankFields.has(key) ? ['bank','cash'].includes(a.kind) : key==='income_account_id' ? a.kind==='income'
       : key==='expense_account_id' ? ['expense','cost_of_goods_sold'].includes(a.kind) : !a.control))
   .map(a=>[a.id,names?.[key]&&a.id===value?names[key]:a.name]);
 };
 const plan = [];
 const add = (entries, line=null)=>{
  for(const [key,value] of Object.entries(entries)){
   const k=line===null?key:`lines.${line}.${key}`;
   const label=(line===null?'':`Line ${line+1} · `)+reviewLabel(item,key);
   const shown=(line===null?item.display_values:item.line_names?.[line])?.[key];
   const options=optionsFor(key,value,line);
   if(key==='custom'&&value&&typeof value==='object'&&!Array.isArray(value)){plan.push(...itemFieldPlan({custom:value}));continue;}
   if(['idempotency_key','request_key'].includes(key))plan.push({key:k,kind:'hidden',value});
   else if(key==='tax_rate_bps')plan.push({key:k,kind:'choice',value,options:gstRatesBps().map(b=>[b,b/100+'%']),label,numericChoice:true});
   else if(key==='side'&&line!==null)plan.push({key:k,kind:'choice',value,options:[['debit','Debit'],['credit','Credit']],label});
   else if(leave && key==='half_day')plan.push({key:k,kind:'choice',value,options:Object.entries(PE_HALVES),emptyLabel:'Full days',label,nullWhenEmpty:true});
   else if(leave && key==='leave_type' && personLeave?.leave_types?.length)plan.push({key:k,kind:'choice',value,options:[...new Set([value,...personLeave.leave_types])],label});
   else if(leave && key==='user_id')plan.push({key:k,kind:'readonly',value,display:item.review_details?.user_id||'Person',label:'Person'});
   else if(options?.length){
    const list=options.some(pair=>pair[0]===value)||value==null?options:[[value,shown||'Saved selection'],...options];
    plan.push({key:k,kind:'choice',value,options:list,label,numericChoice:true});
   }else if((financial && key.endsWith('_id') && key!=='project_id') || (typeof value==='object' && value!==null)){
    plan.push({key:k,kind:'readonly',value,display:shown||(value==null?'—':Array.isArray(value)?`${value.length} saved`:'Saved selection'),label});
   }else {
    const field=itemFieldPlan({[key]:value})?.[0];
    if(field)plan.push({...field,key:k,label,kind:key==='quantity'?'decimal':field.kind,emptyOriginal:value});
   }
  }
 };
 add(Object.fromEntries(Object.entries(data).filter(([key])=>key!=='lines')));
 if(Array.isArray(data.lines))data.lines.forEach((line,i)=>add(line,i));
 // An absent half-day field means full days and can still be edited.
 if(leave && !Object.hasOwn(data,'half_day'))add({half_day:null});
 return plan;
}
function itemEditorMarkup(plan){if(plan.nested)return nestedMarkup(plan);const sel=(k,label,options,chosen)=>`<div class="field"><label for="ie-${esc(k)}">${esc(label)}</label><select class="form-input" id="ie-${esc(k)}" name="${esc(k)}">${options.map(([val,text])=>`<option value="${esc(val)}" ${String(val)===String(chosen)?'selected':''}>${esc(text)}</option>`).join('')}</select></div>`;
 const entity=state.itemEdit?.entity;const words=k=>k.replace(/_paise$/,'').replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
 const label=k=>(entity&&fieldMeta(entity,k)?.label)||words(k);   // a project, task or person field is named by the registry
 return plan.map(f=>{const k=f.key,v=f.value;
  const fieldLabel=f.label||label(k);
  if(f.kind==='hidden')return '';
  if(f.kind==='decimal')return `<label class="field"><span>${esc(fieldLabel)}</span><input class="form-input" name="${esc(k)}" inputmode="decimal" value="${esc(v??'')}"></label>`;
  if(f.kind==='readonly')return `<div class="field"><label>${esc(fieldLabel)}</label><div class="muted">${esc(f.display??v)} (cannot be changed here)</div></div>`;
  if(f.contactField&&typeof contactControlHtml==='function')return `<div class="field"><label for="ie-${esc(k)}">${esc(contactFieldLabel(f.contactField,{[k]:v}))}</label>${contactControlHtml(f.contactField,{[k]:v},'ie-'+k)}</div>`;   // a client or supplier: the same labels, choices and limits as its forms (books.js)
  if(f.formField && ['text','date','choice'].includes(f.kind)){
   const control=regControl(f.formField,'ie-'+k,v,k);
   if(control)return `<div class="field"><label for="ie-${esc(k)}">${esc(f.formField.label)}</label>${control}</div>`;
  }
  if(f.kind==='amount')return `<div class="field"><label for="ie-${esc(k)}">${esc(fieldLabel.replace(/ \(₹\)$/,''))} (₹)</label><input class="form-input" id="ie-${esc(k)}" name="${esc(k)}" type="text" inputmode="decimal" autocomplete="off" value="${v?esc(String(v/100)):''}"><small class="muted amount-echo" data-amount-for="${esc(k)}" aria-live="polite">${v?esc(amountEcho(String(v/100))):''}</small><small class="muted">Enter rupees with up to two decimal places, such as 999.50.</small></div>`;
  if(f.kind==='project'){const projects=(state.projects||[]),byName=typeof v==='string',known=projects.some(p=>byName?p.name===v:Number(p.id)===Number(v));const opts=projects.map(p=>[byName?p.name:p.id,p.name]);if(!known&&v!==''&&v!=null)opts.unshift([v,'(current) '+v]);if(v===null)opts.unshift(['','No project']);return sel(k,fieldLabel,opts,v??'');}
  if(f.kind==='cost')return sel(k,'Related expense or purchase',(state.costs||[]).map(c=>[c.id,'#'+c.id+' – '+c.title+(c.project?' ('+c.project+')':'')]),v);
  if(f.kind==='person'){const people=peopleChoices();if(!people.length)return `<div class="field"><label for="ie-${esc(k)}">${esc(fieldLabel)}</label><input class="form-input" id="ie-${esc(k)}" name="${esc(k)}" type="text" value="${esc(v)}"></div>`;if(v&&!people.some(x=>x[0]===v))people.unshift([v,'(current) '+v]);return sel(k,label(k),[['','Not assigned yet'],...people],v);}
  if(f.kind==='date')return `<div class="field"><label for="ie-${esc(k)}">${esc(fieldLabel)}</label><input class="form-input" id="ie-${esc(k)}" name="${esc(k)}" type="date" value="${esc(v)}"></div>`;
  if(f.kind==='boolean')return sel(k,changeFieldLabel(k),[['true','Yes'],['false','No']],v);
  if(f.kind==='choice')return sel(k,(f.label||label(k))+(f.required?' *':''),[['',f.emptyLabel||'Choose…'],...f.options.map(o=>Array.isArray(o)?o:[o,o])],v??'');
  if(f.kind==='number'||f.kind==='optional-number')return `<div class="field"><label for="ie-${esc(k)}">${esc(fieldLabel)}</label><input class="form-input" id="ie-${esc(k)}" name="${esc(k)}" type="number" step="1" min="0" value="${esc(v??'')}"></div>`;
  return `<div class="field"><label for="ie-${esc(k)}">${esc(fieldLabel)}</label><input class="form-input" id="ie-${esc(k)}" name="${esc(k)}" type="text" value="${esc(v)}"></div>`;}).join('');}
function collectItemEdit(plan,values){if(plan.nested)return collectNested(plan,values);const after={};for(const f of plan){const k=f.key,raw=values[k];
  if(k.startsWith('lines.')){
   const [,line,key]=k.split('.');
   const lines=after.lines??=[];
   lines[line]??={};
   Object.assign(lines[line],collectItemEdit([{...f,key}],{[key]:raw}));
   continue;
  }
  if(f.kind==='hidden'){after[k]=f.value;continue;}
  if(f.numericChoice){after[k]=raw===''?null:Number(raw);continue;}
  if(f.nullWhenEmpty){after[k]=raw||null;continue;}
  if(f.kind==='decimal'){
   if(raw===''&&f.value==null){after[k]=f.value;continue;}
   const value=Number(raw);
   if(!/^\d+(?:\.\d{1,3})?$/.test(raw)||value<=0)throw new Error('Enter a quantity above zero with up to three decimal places.');
   after[k]=value;continue;
  }
  if(raw===''&&f.emptyOriginal===null){after[k]=null;continue;}
  if(k.startsWith('custom.')){(after.custom??={})[k.slice(7)]=String(raw??'');continue;}
  if(f.kind==='readonly'){after[k]=f.value;continue;}
  if(f.kind==='amount'){const paise=rupeesToPaise(raw);if(paise===null)throw new Error('Enter the amount in rupees with up to two decimal places, such as 999.50.');after[k]=paise;continue;}
  if(f.kind==='project'){if(typeof f.value==='string'){after[k]=String(raw);}else{after[k]=raw===''?null:Number(raw);}continue;}
  if(f.kind==='cost'){after[k]=Number(raw);continue;}
  if(f.kind==='boolean'){after[k]=raw==='true';continue;}
  if(f.contactField?.name==='payment_terms_days'&&!String(raw??'').trim()){after[k]=defaultTermsDays();continue;}   // empty means the usual terms, as on the contact forms
  if(f.kind==='number'||f.kind==='optional-number'){const t=String(raw==null?'':raw).trim();if(!t&&f.kind==='optional-number'){after[k]=null;continue;}if(!/^[0-9]+$/.test(t))throw new Error('This field expects a whole number.');after[k]=Number(t);continue;}
  after[k]=raw==null?'':String(raw);}
 return after;}
function openItemEditor(item,plan){if(plan&&!plan.nested&&typeof withRequiredFields==='function')plan=withRequiredFields(item,plan);if(plan&&!plan.nested&&typeof withContactFields==='function')plan=withContactFields(item,plan);const d=$('entryDialog');d.classList.remove('tp-dialog','pp-dialog');d.dataset.type='ticket-item';d.dataset.target=String(Number(item.id));state.itemEdit={id:item.id,plan,ticketId:state.ticketDetail?.id,entity:({create_project:'project',update_project:'project',create_task:'task',update_task:'task'})[item.item_type]};
 $('modalTitle').textContent='Edit this request';$('modalFields').innerHTML=`<div class="form-grid">${itemEditorMarkup(plan)}</div><p class="notice fail" id="ticketEditError" role="alert" tabindex="-1" hidden></p><p class="muted">After you save, it has to be approved again.</p>`;$('saveEntry').textContent='Save changes';$('saveEntry').disabled=false;d.showModal();}
function failedKeys(results,keys){return results.map((r,i)=>r.status==='rejected'?keys[i]:null).filter(Boolean);}   // which requests did not come back
function refreshBanner(){if(!(state.refreshFailed||[]).length)return '';return `<div class="notice fail" id="refreshBanner"><span>Some information could not be refreshed, so what you see may be out of date.</span><button class="btn btn-secondary btn-sm" data-action="retry-refresh">Try again</button></div>`;}
function formRequestKey(){
 const bytes=crypto.getRandomValues(new Uint8Array(16));
 return 'form-'+Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join('');
}   // one per opened form, so a double tap or retry reuses it
function myPettyCashPanel(){
 return `<section class="panel section-gap">
  <div class="panel-head"><h2>My petty cash</h2></div>
  <div class="panel-body"><button class="btn btn-secondary" type="button" data-petty-cash-load>Show my petty cash</button>
   <div id="myPettyCash" aria-live="polite"></div>
  </div></section>`;
}
document.addEventListener('click',async e=>{
 const button=e.target.closest('[data-petty-cash-load]');
 if(!button||button.disabled)return;
 const target=$('myPettyCash');
 button.disabled=true;
 try{
  const data=await api('/api/petty-cash/mine');
  if(!target?.isConnected)return;
  if(!data.accounts.length){target.textContent='You do not have a petty cash account yet.';return;}
  target.innerHTML=data.accounts.map(account=>`<article class="newtype-card">
   <h3>${esc(account.company_name)}</h3>
   <p>You hold <strong>${esc(inr(account.balance_paise/100))}</strong></p>
   ${account.missing_receipt_count?`<p>${Number(account.missing_receipt_count)} expense${account.missing_receipt_count===1?' needs':'s need'} a receipt photo.</p>`:''}
   <form class="form-grid" data-petty-cash-form data-account="${Number(account.id)}" data-key="${formRequestKey()}">
    ${moneyAmountField(`petty-top-up-${Number(account.id)}`, 'Top-up amount (₹)')}
    <button class="btn btn-primary" type="submit">Ask for petty cash</button>
   </form>
  </article>`).join('');
 }catch(err){if(target?.isConnected)target.textContent=err.message;}
 finally{button.disabled=false;}
});
document.addEventListener('submit',async e=>{
 const form=e.target.closest('[data-petty-cash-form]');
 if(!form)return;
 e.preventDefault();
 const button=form.querySelector('button[type="submit"]');
 if(button.disabled)return;
 const amount=rupeesToPaise(form.elements.amount.value);
 if(amount===null||amount<=0){notify('Enter a top-up amount in rupees.',true);return;}
 button.disabled=true;
 try{
  const result=await api('/api/petty-cash/proposals',{method:'POST',body:JSON.stringify({
   account_id:Number(form.dataset.account),amount_paise:amount,request_key:form.dataset.key,
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Top-up change request #'+result.ticket_id+' was sent for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{button.disabled=false;}
});
let siteExpenseOptionsRequest=0;
function syncSiteVendorChoice(form){
 const choice=form.elements.vendor_id?.value;
 for(const [field,option] of [['suggested_vendor_name','suggest'],['no_vendor_name','none']]){
  const input=form.elements[field];
  if(!input)continue;
  const shown=choice===option;
  input.closest('.field').hidden=!shown;
  input.disabled=!shown;
  input.required=shown;
 }
}
async function loadSiteExpenseOptions(initial=false){
 const dialog=$('entryDialog'),fields=$('siteExpensePayment'),form=$('entryForm'),submit=$('saveEntry');
 if(!fields||dialog.dataset.type!=='siteexpense')return;
 if(initial)delete dialog.dataset.siteBooks;
 const seq=++siteExpenseOptionsRequest,project=Number(form.elements.project_id.value);
 if(!project){$('siteExpenseChips').innerHTML='';fields.innerHTML='<p class="muted">Choose the project first. Its suppliers and petty cash show here.</p>';submit.disabled=true;return;}
 const current=()=>seq===siteExpenseOptionsRequest&&dialog.open&&fields.isConnected&&Number(form.elements.project_id.value)===project;
 submit.disabled=true;
 try{
  const options=await api('/api/site-expenses/options?project_id='+project);
  if(!current())return;
  const select=(name,label,choices,required='')=>`<div class="field"><label for="se-${name}">${label}</label><select class="form-input" id="se-${name}" name="${name}" ${required}>${choices.map(([id,txt])=>`<option value="${esc(id)}">${esc(txt)}</option>`).join('')}</select></div>`;
  dialog.dataset.siteBooks='true';
  const pettyBal=options.petty_cash_balance_paise??options.paid_through?.balance_paise;
  const pettyLabel=options.paid_through?(pettyBal!=null?`${options.paid_through.name} (${inr(pettyBal/100)} available)`:options.paid_through.name):'';
  const paying=[...(options.paid_through?[['petty',pettyLabel]]:[]),['personal','I paid for this myself']];
  const chip=(name,label,choices,o={})=>fieldChip({id:'se-'+name,label,...o,control:`<select class="form-input" id="se-${name}" name="${name}"${o.required?' required':''}>${choices.map(([id,txt])=>`<option value="${esc(id)}">${esc(txt)}</option>`).join('')}</select>`});
  $('siteExpenseChips').innerHTML=`${chip('site_payment','Paid through',paying,{icon:'payment',required:true})}
    ${chip('vendor_id','Supplier',[['','Choose a project supplier'],...options.vendors.map(v=>[v.id,v.name]),['none','No supplier (bus, tea, a shop without a bill)'],['suggest','Suggest a new supplier']],{icon:'vendor',required:true})}
    ${options.categories?.length?chip('category_id','Expense category',[['','Other expense'],...options.categories.map(c=>[c.id,c.name])],{icon:'pin'}):options.kinds?.length?chip('cost_account_id','Kind of cost',[['','Choose the kind of cost'],...options.kinds.map(c=>[c.id,c.name])],{icon:'pin',required:true}):''}
    ${fieldChip({id:'se-date',label:'Expense date',icon:'calendar',kind:'date',prefix:true,control:`<input class="form-input" id="se-date" type="date" name="expense_date" value="${esc(options.today)}" required>`})}`;
  fields.innerHTML=`<input type="hidden" name="ledger" value="true">
    ${options.vendors?.length?'':'<p>No suppliers on this project yet. For a bus fare, tea or a small shop choose "No supplier" and say who was paid. For a supplier you will use again choose "Suggest a new supplier".</p>'}
    <div class="field" hidden><label for="se-suggested-vendor">Supplier name for review <span class="req-star">*</span></label><input class="form-input" id="se-suggested-vendor" name="suggested_vendor_name" minlength="2" maxlength="200" disabled></div>
    <div class="field" hidden><label for="se-unregistered-payee">Who was paid? <span class="req-star">*</span></label><input class="form-input" id="se-unregistered-payee" name="no_vendor_name" minlength="2" maxlength="120" disabled></div>
    <div class="fc-grid"><div class="field"><label for="se-photo">Take or choose a receipt photo or PDF</label><input id="se-photo" class="form-input" type="file" accept="image/jpeg,image/png,application/pdf" capture="environment">
    <input type="hidden" name="pending_receipt_photo">
    <div id="se-missing-photo" class="notice" hidden>
     <p id="se-missing-reason">Your receipt photo was not saved with this draft. Choose the photo again, select a filed receipt, or confirm below.</p>
     <label><input id="se-without-photo" type="checkbox" aria-describedby="se-missing-reason"> Send without the receipt</label>
    </div>
    <input type="hidden" name="receipt_intake_id"><small id="se-photo-status" aria-live="polite"></small>
    <button type="button" class="btn btn-secondary btn-sm" id="se-remove-photo" hidden>Remove photo</button></div>
    ${select('receipt_id','Or choose a filed receipt',[['','No filed receipt'],...options.receipts.map(r=>[r.id,r.name])])}</div>
    ${options.company_name||!options.categories?.length?`<p>${[options.company_name&&'Company: '+esc(options.company_name)+'.',!options.categories?.length&&!options.kinds?.length&&'Filed under the default site expense category.'].filter(Boolean).join(' ')}</p>`:''}`;
  restoreEntryDraft(dialog,'project_id');
  syncSiteVendorChoice(form);
  showSitePhotoState(form);
  fcMount($('modalFields'));
  submit.disabled=false;
 }catch(err){
  if(!current())return;
  fields.replaceChildren(Object.assign(document.createElement('p'),{textContent:err.message}));
 }
}
function showSitePhotoState(form){
 const photo=$('se-photo');
 if(!photo)return;
 const uploaded=Boolean(form.elements.receipt_intake_id.value);
 const missing=form.elements.pending_receipt_photo.value==='yes'&&!uploaded&&!photo.files.length&&!form.elements.receipt_id.value;
 const acknowledgement=$('se-without-photo');
 $('se-missing-photo').hidden=!missing;
 acknowledgement.required=missing;
 if(!missing)acknowledgement.checked=false;
 $('se-photo-status').textContent=uploaded?'Receipt photo uploaded.':'';
 $('se-remove-photo').hidden=!uploaded&&!photo.files.length;
}
async function prepareSitePhoto(form, values){
 const paise=rupeesToPaise(values.amount);
 if(paise===null||paise<=0)throw new Error('Enter a valid amount in rupees.');
 if(paise>500000)throw new Error('Site expenses are limited to ₹5,000 each. Ask accounts to record larger ones.');
 const field=form.elements.receipt_intake_id;
 const photo=$('se-photo');
 if(!field||!photo)return;
 if(photo.files.length&&!field.value){
  const selected=photo.files[0];
  let payload;
  if(selected.type&&selected.type.startsWith('image/')&&selected.size>400000&&typeof ppShrink==='function'){
   try{
    const shrunk=await ppShrink(selected);
    payload={filename:selected.name.replace(/\.[^.]+$/,'')+'.jpg',base64:shrunk.base64};
   }catch(_){payload=await encodeFile(selected);}
  }else{
   payload=await encodeFile(selected);
  }
  const result=await api('/api/intake/upload',{method:'POST',body:JSON.stringify({filename:payload.filename,base64:payload.base64})});
  if(!['image/jpeg','image/png','application/pdf'].includes(result.media_type)||['quarantined','rejected'].includes(result.status))
   throw new Error('Choose a JPG, PNG, or PDF receipt that can be checked.');
  if(!field.isConnected||!$('entryDialog').open||photo.files[0]!==selected)
   throw new Error('The receipt choice changed. Review the form and send it again.');
  field.value=String(result.id);
  form.elements.pending_receipt_photo.value='';
  rememberEntryDraft({target:field});
  if(field.isConnected)showSitePhotoState(form);
 }
 if(field.value)values.receipt_intake_id=Number(field.value);
 else delete values.receipt_intake_id;
}
async function withBusyButton(btn,label,fn){
 if(btn&&btn.disabled)return;
 const prev=btn?btn.textContent:'';
 if(btn){btn.disabled=true;btn.setAttribute('aria-busy','true');if(label)btn.textContent=label;}
 try{return await fn();}
 finally{if(btn&&btn.isConnected){btn.disabled=false;btn.removeAttribute('aria-busy');if(label)btn.textContent=prev;}}
}
function showDraftRestoredBar(){
 const holder=$('modalFields');
 if(!holder||$('entryDraftBar'))return;
 holder.insertAdjacentHTML('afterbegin','<div class="notice" id="entryDraftBar"><span>Draft restored from earlier.</span><button type="button" class="btn btn-secondary btn-sm" data-action="clear-entry-draft">Start fresh</button></div>');
}
async function modal(type, opts={}){
 const session=state.session;
 if(!opts.projectId&&state.scope&&state.scope.project_id&&['task','site','siteexpense'].includes(type))opts={...opts,projectId:state.scope.project_id};   // the project chosen at the top is the default, never the first in the list
 if(['project','task','user'].includes(type)&&typeof loadCreateFormOptions==='function'){
  try{await loadCreateFormOptions(true);}
  catch(error){if(state.session===session)notify(error.message,true);return;}
  if(state.session!==session)return;
 }
 if((type==='site'||type==='siteexpense')&&!state.projects.length&&!isApprover()){notify('Ask your manager to assign you to the project first.',true);switchView('projects');return;}
 if(type==='site'&&!opts.plain&&navigator.onLine!==false&&typeof swReportNew==='function'&&await swReportNew(opts.projectId))return;   // the report in lines; the plain form stays for a site with site work off
 if(type==='task'&&typeof openTaskPanel==='function'){await openTaskPanel(opts);return;}
 if(type==='project'&&typeof openProjectPanel==='function'){await openProjectPanel(opts);return;}
 if(type==='index-nas'){scanNas(opts.button);return;}if(!['project','task','site','user','siteexpense'].includes(type))return;if(type==='project'&&!state.projectFormOptions){notify('Company and client choices are unavailable. Refresh and try again.',true);return;}if(type==='project'&&!state.projectFormOptions.companies.length){companyNeeded();return;}if(!['project','user','task'].includes(type)&&!state.projects.length){notify('Create a project first.',true);switchView('projects');return;}const d=$('entryDialog');d.classList.remove('tp-dialog','pp-dialog');d.dataset.type=type;d.dataset.requestKey=formRequestKey();$('saveEntry').disabled=false;$('modalTitle').textContent=({project:'New project',task:'New task',site:'New site report',siteexpense:'Site expense',user:'Add person'})[type];fcStart();$('modalFields').innerHTML=['site','siteexpense','user'].includes(type)?formMarkup(type):`<div class="form-grid">${formMarkup(type)}</div>`;if(typeof applyCreateRequirements==='function')applyCreateRequirements(type,$('entryForm'));$('saveEntry').textContent=type==='site'?'Save site report':(type==='user'?'Save entry':'Send for approval');d.showModal();const restored=restoreEntryDraft(d);if(restored)showDraftRestoredBar();if(type==='site'){let draft=readSiteDraft(window.localStorage,state.user?.username);if(draft&&opts&&opts.projectId&&draft.project_id&&String(draft.project_id)!==String(opts.projectId)){draft=null;notify('You have an unsent site report for another project. Writing one here will replace that draft.');}if(draft){for(const [k,v] of Object.entries(draft)){const el=$('entryForm').elements[k];if(el&&el.type!=='file')el.value=v;}showDraftRestoredBar();notify('Your unsent site report draft was restored.');}}
 if(type==='siteexpense')d.dataset.expenseDefaultProject=String(opts.projectId||'');
 if(opts&&opts.projectId){
  const sel=document.querySelector('#modalFields select[name="project_id"], #modalFields select[name="project"]');
  if(sel&&[...sel.options].some(o=>o.value===String(opts.projectId))){
   if(type!=='siteexpense'||!restored||!sel.value)sel.value=String(opts.projectId);
   if(type==='site'||type==='siteexpense')sel.dataset.initialValue=sel.value;
  }
 }
 if($('modalFields').querySelector('.fc'))fcReveal($('modalFields'));   // a kept draft shows everything it holds
 if(type==='siteexpense')await loadSiteExpenseOptions(true);   // here, so no way of opening the form can leave it on "Loading"
}
async function submitModal(e){e.preventDefault();const d=$('entryDialog'),type=d.dataset.type,form=$('entryForm');
 if(typeof checkEntryForm==='function'&&type!=='task'&&!checkEntryForm(form))return;   // say what is missing instead of doing nothing
 if(type==='task'&&typeof tpBuildPayload==='function'){
  let payload;
  try{payload=d.dataset.editTaskId?tpEditPayload():tpBuildPayload();}catch(err){notify(err.message,true);return;}
  if(!d.dataset.requestKey)d.dataset.requestKey=formRequestKey();
  payload.request_key=d.dataset.requestKey;
  payload.direct_save=true;
  const saveButton=$('saveEntry');if(saveButton.disabled)return;saveButton.disabled=true;saveButton.dataset.label=saveButton.textContent;saveButton.textContent='Saving…';saveButton.setAttribute('aria-busy','true');
  const editId=d.dataset.editTaskId?Number(d.dataset.editTaskId):null;
  const url=editId?`/api/tasks/${editId}`:'/api/tasks';
  const method=editId?'PATCH':'POST';
  const datesMoved=payload.start_date!==undefined||payload.due_date!==undefined, was=tpState.openedTask||{};
  if(editId&&was.project_id&&datesMoved&&typeof scBeforeDates==='function'){   // other tasks may be linked behind this one: ask before its dates change
   const choice=await scBeforeDates(was.project_id,editId,payload.start_date===undefined?was.start_date:payload.start_date,payload.due_date===undefined?was.due_date:payload.due_date).catch(()=>'alone');
   if(choice==='stop'){saveButton.disabled=false;saveButton.textContent=saveButton.dataset.label;saveButton.removeAttribute('aria-busy');return;}
   if(choice==='moved'){delete payload.start_date;delete payload.due_date;
    if(!Object.keys(payload).some(k=>!['seen','request_key','direct_save'].includes(k))){d.close();d.classList.remove('tp-dialog');delete d.dataset.editTaskId;saveButton.disabled=false;saveButton.textContent=saveButton.dataset.label;saveButton.removeAttribute('aria-busy');refresh();return;}}
  }
  if(editId){delete payload.project_id;}
  try{const saved=await api(url,{method,body:JSON.stringify(payload)});if(!editId&&tpState.again)tpStartAnother();else{d.close();d.classList.remove('tp-dialog');delete d.dataset.editTaskId;}if(saved.queued)return;notify(saved.direct_saved?(editId?tpSavedWord(payload.task_type)+' updated.':tpSavedWord(payload.task_type)+' saved.'):saved.ticket_id?(draftSentMessage()+(saved.budget_reminder?' '+saved.budget_reminder:'')):'Entry saved successfully.');await refresh();if(saved.ticket_id&&!saved.direct_saved&&!tpState.again)await senseOfferImmediateReview(saved.ticket_id,editId?'Task change ready to check':'Task ready to check');
   if(saved.direct_saved && state.view === 'project' && state.pp?.id && await ppLoad(state.pp.id))render();
  }
  catch(err){notify(err.message,true);}finally{saveButton.disabled=false;saveButton.textContent=saveButton.dataset.label||saveButton.textContent;saveButton.removeAttribute('aria-busy');}
  return;
 }
 if(type==='project'&&d.dataset.editProjectId&&typeof ppBuildProjectUpdate==='function'){
  let data;
  try{data=ppBuildProjectUpdate();}catch(err){notify(err.message,true);return;}
  if(!data||Object.keys(data).length===1){notify('Nothing was changed, so nothing was sent.');return;}
  const saveButton=$('saveEntry');if(saveButton.disabled)return;saveButton.disabled=true;
  try{const sent=await api('/api/tickets/proposals',{method:'POST',body:JSON.stringify({kind:'update_project',data,evidence:'Project details edited in the Edit project panel'})});d.close();d.classList.remove('pp-dialog');delete d.dataset.editProjectId;notify(draftSentMessage());await refresh();await senseOfferImmediateReview(sent.ticket_id,'Project change ready to check');}
  catch(err){notify(err.message,true);}finally{saveButton.disabled=false;}
  return;
 }
 if(type==='project'&&typeof ppBuildProjectPayload==='function'){
  let payload;
  try{payload=ppBuildProjectPayload();}catch(err){notify(err.message,true);return;}
  if(!d.dataset.requestKey)d.dataset.requestKey=formRequestKey();
  payload.request_key=d.dataset.requestKey;
  const saveButton=$('saveEntry');if(saveButton.disabled)return;saveButton.disabled=true;saveButton.dataset.label=saveButton.textContent;saveButton.textContent='Saving…';saveButton.setAttribute('aria-busy','true');
  try{const saved=await api('/api/projects',{method:'POST',body:JSON.stringify(payload)});d.close();d.classList.remove('pp-dialog');notify(saved.ticket_id?(draftSentMessage()+newClientMessage(saved)+(saved.budget_reminder?' '+saved.budget_reminder:'')):'Entry saved successfully.');await refresh();if(saved.ticket_id&&typeof senseOfferImmediateReview==='function')senseOfferImmediateReview(saved.ticket_id,'Project draft created');}
  catch(err){notify(err.message,true);}finally{saveButton.disabled=false;saveButton.textContent=saveButton.dataset.label||saveButton.textContent;saveButton.removeAttribute('aria-busy');}
  return;
 }
 const values=Object.fromEntries(new FormData(form).entries());
 if(type==='project'){
  const links=projectLinkValues(values);
  delete values.client_id;
  delete values.client;
  Object.assign(values,links);
 }
 if(type==='siteexpense'&&values.ledger==='true'){
  delete values.pending_receipt_photo;
  values.ledger=true;values.no_vendor=values.vendor_id==='none';
  if(values.vendor_id!=='suggest')delete values.suggested_vendor_name;
  if(!values.no_vendor)delete values.no_vendor_name;
  if(values.category_id)values.category_id=Number(values.category_id);
  else delete values.category_id;
  if(values.cost_account_id)values.cost_account_id=Number(values.cost_account_id);
  else delete values.cost_account_id;
  values.personal_payment=values.site_payment==='personal';delete values.site_payment;
  values.vendor_id=Number(values.vendor_id)||null;values.receipt_id=Number(values.receipt_id)||null;
 }
 if(type==='new-type-design'){await saveDesignEdit(values);return;}
 if(type==='ticket-item'){const btn=$('saveEntry');if(btn.disabled)return;const edit=state.itemEdit;const error=$('ticketEditError');error.hidden=true;try{const after=collectItemEdit(edit.plan,values);btn.disabled=true;await api('/api/tickets/items/'+Number(edit.id),{method:'PATCH',body:JSON.stringify({after,note:'Edited in change request review'})});d.close();state.ticketDetail=await api('/api/tickets/'+Number(edit.ticketId));await refresh();notify('Item updated. It needs approving again.');}catch(err){error.textContent=err.message;error.hidden=false;error.focus();}finally{btn.disabled=false;}return;}
 if(type==='members'||type==='reset-password'){try{
   if(type==='members'){const ids=new FormData(form).getAll('user_ids').map(Number);await api('/api/projects/'+Number(d.dataset.target)+'/members',{method:'PUT',body:JSON.stringify({user_ids:ids})});notify('Project people updated.');}
   else{await api('/api/users/'+Number(d.dataset.target)+'/reset-password',{method:'POST',body:JSON.stringify({new_password:values.new_password})});notify('Password reset. They have been signed out everywhere.');}
   d.close();await refresh();}catch(err){notify(err.message,true);}return;}const map={project:'/api/projects',task:'/api/tasks',site:'/api/site-reports',siteexpense:'/api/site-expenses',user:'/api/users'};if(type==='site'){values.note=composeSiteReport(values);for(const k of ['work_done','people_on_site','materials','issues','tomorrow'])delete values[k];}for(let k of ['project_id','cost_id'])if(values[k])values[k]=Number(values[k]);if(['project','task','user'].includes(type)&&typeof regCollect==='function')regCollect(type,values);if(!d.dataset.requestKey)d.dataset.requestKey=formRequestKey();if(type!=='user')values.request_key=d.dataset.requestKey;if(type==='site'||type==='task')values.direct_save=true;const saveButton=$('saveEntry');if(saveButton.disabled)return;saveButton.disabled=true;saveButton.dataset.label=saveButton.textContent;saveButton.textContent='Saving…';saveButton.setAttribute('aria-busy','true');try{if(type==='siteexpense'&&values.ledger===true)await prepareSitePhoto(form,values);const saved=await api(map[type],{method:'POST',body:JSON.stringify(values)});d.close();if(saved.enrolment_link&&typeof passkeyLinkDialog==='function')passkeyLinkDialog(saved.display_name,saved.enrolment_link,saved.enrolment_expires_at,false);clearEntryDraft(type);if(type==='site')clearSiteDraft(window.localStorage,state.user?.username);notify(saved.direct_saved?(type==='site'?'Site report saved.':'Task saved.'):saved.ticket_id?(type==='user'?'Staff account created. Extra details were sent for approval.':draftSentMessage())+newClientMessage(saved)+(saved.budget_reminder?' '+saved.budget_reminder:''):'Entry saved successfully.');await refresh();if(saved.ticket_id&&!saved.direct_saved&&!saved.enrolment_link)await senseOfferImmediateReview(saved.ticket_id,'Ready to check');
 if(type==='site' && saved.direct_saved && state.view==='project' && state.pp?.id===values.project_id){
  try{if(await ppLoad(values.project_id))render();}
  catch(err){notify('The report was saved. Refresh the project to see it.',true);}
 }
 }catch(err){notify(err.message,true);}finally{saveButton.disabled=false;saveButton.textContent=saveButton.dataset.label||saveButton.textContent;saveButton.removeAttribute('aria-busy');}}
async function scanNas(btn){return withBusyButton(btn,'Scanning…',async()=>{try{const r=await api('/api/documents/index-nas',{method:'POST'});notify(`Scanned NAS metadata. ${r.added} new documents indexed.`);await refresh();}catch(err){notify(err.message,true);}});}
async function encodeFile(file){
 const buf=await file.arrayBuffer();const bytes=new Uint8Array(buf);
 if(bytes.length>8*1024*1024)throw new Error('Attachment exceeds 8MB');
 let s='';for(let n=0;n<bytes.length;n+=8192)s+=String.fromCharCode(...bytes.subarray(n,n+8192));
 return {filename:file.name,media_type:file.type||'application/octet-stream',base64:btoa(s)};
}
async function sendChat(content){
 const v=content?.trim();if(!v)return;
 const files=Array.from($('chatFiles')?.files||[]);
 state.messages.push({role:'user',reply:v});render();
 const input=$('chatInput');if(input)input.value='';
 try{
  let r;
  if(files.length){
   let attachments=[];for(let f of files)attachments.push(await encodeFile(f));
   r=await api('/api/new-types/intake',{method:'POST',body:JSON.stringify({text:v,session_id:state.sessionId,attachments})});
   r={...r,reply:'Files and original input parked. Review the fit result and answer questions in Waiting for a place.',changed:false};
  }else r=await api('/api/chat',{method:'POST',body:JSON.stringify({message:v,session_id:state.sessionId,...(state.scope&&state.scope.project_id?{project_id:state.scope.project_id}:{})})});
  state.sessionId=r.session_id;sessionStorage.setItem('studioos-chat-id',state.sessionId);
  state.messages.push({role:'assistant',reply:r.reply,proposal:r.proposal,ticket_id:r.ticket_id,preview:r.preview,holding_item:r.holding_item});
  if(r.ticket_id||r.changed||r.holding_item)await refresh();else render();
 }catch(err){state.messages.push({role:'assistant',reply:'Error: '+err.message});render();}
}
// Delegated listeners survive rerenders.
document.addEventListener('click',async e=>{let b=e.target.closest('[data-view],[data-action],[data-prompt]');if(!b)return;if(b.dataset.view){switchView(b.dataset.view);return;}if(b.dataset.prompt){switchView('assistant');sendChat(b.dataset.prompt);return;}const a=b.dataset.action;
 if (a === 'books-expense') { await openMoneyEntry(state.budgetLedger?.data?.project_id); return; }
 if (a === 'books-order') { await openPurchaseOrder(); return; }
 if (a === 'books-payment') {
   if (isAdmin() || state.user?.role === 'accounts') { await openBooksDue(); return; }
   switchView('ledger');
   const project = state.projects.find(row=>row.id===state.budgetLedger?.data?.project_id);
   if (project?.company_id) await showVendorPayment(project.company_id);
   else document.querySelector('[data-u="load-companies"]')?.click();
   return;
 }
 if(a==='clear-entry-draft'){
  const d=$('entryDialog'),t=d?.dataset.type;
  clearEntryDraft(t);
  if(t==='site')clearSiteDraft(window.localStorage,state.user?.username);
  $('entryForm')?.reset();
  if(t==='site'||t==='siteexpense')delete $('entryForm').elements.project_id.dataset.initialValue;
  $('entryDraftBar')?.remove();
  if($('modalFields').querySelector('.fc'))fcMount($('modalFields'));
  if(t==='siteexpense'){
   const project=$('entryForm').elements.project_id;
   if([...project.options].some(option=>option.value===d.dataset.expenseDefaultProject))project.value=d.dataset.expenseDefaultProject;
   project.dataset.initialValue=project.value;
   d.dataset.requestKey=formRequestKey();
   loadSiteExpenseOptions(true);
  }
  return;
 }
 if(['diagnose-new-type','dashboard-new-type'].includes(a)){
  const id=Number(b.dataset.id);
  if(a==='diagnose-new-type'){
   if(!await askConfirm('Analyze source information using the selected AI provider? A live provider may incur API charges. Nothing will be approved or executed.'))return;
   await withBusyButton(b,'Analyzing…',async()=>{
    try{
     await api(`/api/new-types/${id}/diagnose`,{method:'POST',body:'{}'});
     state.newTypeDetail=await api('/api/new-types/'+id);
     render();document.querySelector('#newTypeReview')?.scrollIntoView({block:'start'});
    }catch(err){notify(err.message,true);}
   });
  }else{
   await withBusyButton(b,'Loading…',async()=>{
    try{
     const charts=await Promise.all([0,1].map(idx=>api(`/api/new-types/${id}/dashboard/${idx}`)));
     state.newTypeDashboard={id,charts};
     render();document.querySelector('#newTypeReview')?.scrollIntoView({block:'start'});
    }catch(err){notify(err.message,true);}
   });
  }
  return;
 }
 if(['open-new-type','close-new-type','approve-new-type','edit-new-type','keep-new-type','reject-new-type'].includes(a)){
  try{
   if(a==='close-new-type'){state.newTypeDetail=null;render();return;}
   if(a==='open-new-type'){state.newTypeDetail=await api('/api/new-types/'+Number(b.dataset.id));switchView('newtypes');document.querySelector('#newTypeReview')?.scrollIntoView({behavior:'smooth'});return;}
   const id=Number(b.dataset.id);
   if(a==='approve-new-type'){
    if(!await askConfirm('Admin approval saves ONLY the schema design. No business table will be created. Proceed?'))return;
    await api(`/api/new-types/${id}/approve-structure`,{method:'POST',body:JSON.stringify({note:'The owner approved the design.'})});
   }else if(a==='edit-new-type'){
    openDesignEditor(state.newTypeDetail||await api('/api/new-types/'+id));
    return;
   }else{
    let action=a==='keep-new-type'?'keep':'reject';
    await api(`/api/new-types/${id}/${action}`,{method:'POST',body:JSON.stringify({note:'Reviewed in design review UI'})});
   }
   state.newTypeDetail=await api('/api/new-types/'+id);await refresh();notify('New data type review updated; no database migration ran.');
  }catch(err){notify(err.message,true);}return;
 }
 if(a==='set-salary'){
  try{
   const typed=await askFields(`Salary for ${b.dataset.name}`,`<label class="field"><span>Salary each month (₹)</span><input class="form-input" name="salary" inputmode="decimal" autocomplete="off" required placeholder="45,000"></label>
    <label class="field"><span>From which date</span><input class="form-input" type="date" name="from" required value="${localTodayIso()}"></label><p class="muted">The hourly cost of their time is worked out from this. Earlier time keeps the salary of its own date.</p>`,'Send for approval',
    v=>{const p=rupeesToPaise(v.salary);return p&&p>0?'':'Type the monthly salary in rupees, for example 45,000.';});if(!typed)return;
   const paise=rupeesToPaise(typed.salary),from=typed.from;
   await api('/api/time/propose',{method:'POST',body:JSON.stringify({kind:'staff_salary_set',data:{user_id:Number(b.dataset.id),monthly_salary_paise:paise,effective_from:from}})});
   notify('Salary sent to your Inbox. Approve it to set the hourly cost.');await refresh();
  }catch(err){notify(err.message,true);}return;
 }
 if(a==='user-role'){const id=Number(b.dataset.id),want=await askNewRole(id);if(!want)return;
  try{const done=await api('/api/users/'+id+'/role',{method:'PATCH',body:JSON.stringify({role:want.role,reason:want.reason.trim()})});notify(`${personNamed(id)} is now ${roleDisplayLabel(done.role)}. They sign in again to use it.`);await refresh();}catch(err){notify(err.message,true);}return;}
 if(a==='user-edit-details'){if(typeof peOpenPerson==='function'){if(state.gk?.ui)state.gk.ui.pePersonSection='edit';peOpenPerson(b.dataset.id);}return;}   // the person's record has the same fields as Add person, filled in
 if(['project-members','reset-password','user-toggle','user-reset-2fa','dismiss-codes','cancel-2fa-setup'].includes(a)){
  try{
   if(a==='project-members'){await peopleModal(b.dataset.id);return;}
   if(a==='reset-password'){resetPasswordModal(b.dataset.id);return;}
   if(a==='dismiss-codes'){state.recoveryCodes=null;render();return;}
   if(a==='cancel-2fa-setup'){state.twoFactorSetup=null;render();return;}
   const reason=a==='user-toggle'&&b.dataset.active==='1'?await askCloseAccount(Number(b.dataset.id)):await askText(a==='user-toggle'?`Why is ${personNamed(b.dataset.id)}’s account being opened again?`:`Why reset ${personNamed(b.dataset.id)}’s two-factor login? For example, a lost phone.`,'');
   if(reason===null)return;if(reason.trim().length<5)throw new Error('Give a reason of at least 5 characters.');
   if(a==='user-toggle'){await api('/api/users/'+Number(b.dataset.id)+'/active',{method:'PATCH',body:JSON.stringify({active:b.dataset.active!=='1',reason})});notify(b.dataset.active==='1'?'Account closed and signed out.':'Account open again.');}
   else{await api('/api/users/'+Number(b.dataset.id)+'/reset-2fa',{method:'POST',body:JSON.stringify({reason})});notify('Two-factor login reset; they have been signed out.');}
   await refresh();
  }catch(err){notify(err.message,true);}return;
 }
 if(a==='new-conversation'){state.sessionId='';state.messages=[];sessionStorage.removeItem('studioos-chat-id');render();return;}
 if(a==='ticket-page'){state.ticketPageOffset=Math.max(0,Number(b.dataset.offset)||0);state.ticketDetail=null;await refresh();return;}
 if(['open-ticket','close-ticket','approve-ticket-item','reject-ticket-item','return-item','resubmit-item','withdraw-ticket','reject-all-ticket','edit-ticket-item','edit-ticket-field','reverse-ticket','commit-ticket','approve-bank-batch','approve-save-change'].includes(a)){
  try{
   if(a==='close-ticket'){const y=state.ticketListY;state.ticketDetail=null;render();if(typeof y==='number')window.scrollTo(0,y);return;}
   if(a==='reject-all-ticket'){
    const note=await askText('Reason for rejecting all of them (optional)','','Reject all');
    if(note===null)return;
    await withBusyButton(b,'Rejecting…',async()=>{state.ticketDetail=await api('/api/tickets/'+Number(b.dataset.id)+'/reject-all',{method:'POST',body:JSON.stringify({note})});await refresh();notify('All of them are rejected.');});
    return;
   }
  if(a==='withdraw-ticket'){await requestTakeBack(b.dataset.id);return;}
   if(a==='open-ticket'){
     const gen=state.session, fromHome=!['tickets','approvals'].includes(state.view);   // the request opens in Inbox, wherever its button stands
     if(fromHome)await switchView('tickets');
     if(gen!==state.session||(fromHome&&state.view!=='tickets'))return;
     // Beside the list: leave the list exactly where it was. On a phone or tablet the request takes the list's place.
     const pane=document.querySelector('.sense-split-left'), paneY=pane?.scrollTop||0, y=window.scrollY;
     if(!state.ticketDetail)state.ticketListY=y;
     const t=await api('/api/tickets/'+b.dataset.id);
     if(gen!==state.session||(fromHome&&state.view!=='tickets'))return;
     state.ticketDetail=t;render();
     const split=document.querySelector('.sense-split');
     if(!fromHome&&split&&getComputedStyle(split).gridTemplateColumns.split(' ').length>1){
      const again=document.querySelector('.sense-split-left');
      if(again)again.scrollTop=paneY;
      window.scrollTo(0,y);
      document.querySelector('.sense-split-left [data-action="open-ticket"].active')?.focus({preventScroll:true});
     }else document.getElementById('ticketReview')?.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
     return;
   }
   if(a==='approve-save-change'){
    const id=Number(b.dataset.id), session=state.session;
    const review=b.dataset.review?JSON.parse(b.dataset.review):changeSaveReview(id);
    if(!review||b.disabled)return;
    b.disabled=true;
    try{
      const done=await api('/api/tickets/'+id+'/approve-and-save',{method:'POST',body:JSON.stringify(review)});
      if(session!==state.session)return;
      const saved=await api('/api/tickets/'+id);      // this very request: they may have opened another one while it saved
      if(session!==state.session)return;
      await finishReviewedWork(saved);
      if(state.ticketDetail?.id===id)state.ticketDetail=saved;
      invalidateMoneyCaches();
      await refresh();if(session===state.session){notify('Change saved.',false,null,savedNext(done));if(typeof senseAfterDecision==='function')senseAfterDecision(id);}
    }finally{b.disabled=false;}
    return;
   }
   if(a==='approve-bank-batch'){
    if(!document.getElementById('bankBatchChecked')?.checked)throw new Error('Check every proposed match against the statement first.');
    if(!await askConfirm('Approve and save every reviewed bank match in this change request? Any failed check rolls back the entire request.'))return;
    await withBusyButton(b,'Saving…',async()=>{
     const review_fingerprints=Object.fromEntries(state.ticketDetail.items.map(item=>[item.id,item.review_fingerprint]));
     await api('/api/tickets/'+b.dataset.id+'/approve-and-save',{method:'POST',body:JSON.stringify({confirmed:[],review_fingerprints,note:'Reviewed every proposed bank match against the independent statement'})});
     state.ticketDetail=await api('/api/tickets/'+b.dataset.id);await refresh();notify('Reviewed bank matches saved.');if(typeof senseAfterDecision==='function')senseAfterDecision(Number(b.dataset.id));
    });
    return;
   }
   if(a==='reverse-ticket'){
    const reason=await askText('Why are you undoing this save? Use at least 10 characters.','');
    if(reason===null)return;
    const draft=await api('/api/tickets/'+b.dataset.id+'/reverse',{method:'POST',body:JSON.stringify({reason})});
    state.ticketDetail=await api('/api/tickets/'+draft.ticket_id);await refresh();notify('Undo request #'+draft.ticket_id+' opened. Review and approve it to undo the saved change.');return;
   }
   if(a==='edit-ticket-field'){
    const item=state.ticketDetail?.items?.find(x=>String(x.id)===String(b.dataset.id))||state.messages.map(m=>m.preview?.items||[]).flat().find(x=>String(x.id)===String(b.dataset.id));
    if(!item)throw new Error('Open the change request before editing.');
    const key=b.dataset.field;const value=item.after?.[key];
    const inPaise=key.endsWith('_paise');
    const entered=await askText(inPaise?'Edit '+key.replace(/_paise$/,'')+' in rupees, like 5,000 (you will need to reapprove the item):':'Edit '+key+' (you will need to reapprove the item):',inPaise?(value?String(value/100):''):(value==null?'':typeof value==='object'?JSON.stringify(value):String(value)));
    if(entered===null)return;
    const update={...item.after};
    if(inPaise){const paise=rupeesToPaise(entered);if(paise===null)throw new Error('Enter the amount like 5,000 or 1,25,000.');update[key]=paise;}
    else if(typeof value==='number'||(value==null&&key.endsWith('_id'))){
      if(!/^\d+$/.test(entered.trim()))throw new Error('This field expects a whole number.');
      update[key]=Number(entered);
    }else if(value!==null&&typeof value==='object'){update[key]=JSON.parse(entered);}else{update[key]=entered;}
    await api('/api/tickets/items/'+item.id,{method:'PATCH',body:JSON.stringify({after:update,note:'Edited field '+key+' from mobile review'})});
    state.ticketDetail=await api('/api/tickets/'+(state.ticketDetail?.id||item.ticket_id||state.messages.find(m=>m.ticket_id)?.ticket_id));
    await refresh();notify('Field edited. Reapproval required.');return;
   }
   if(a==='commit-ticket'){
    const allRejected=state.ticketDetail?.review_status==='rejected';
    if(!b.dataset.flowGo&&!await askConfirm(allRejected?'Record this review?':'Save all approved changes?'))return;
    const done=await api('/api/tickets/'+b.dataset.id+'/commit',{method:'POST'});
    notify(allRejected?'Review recorded. No changes were saved.':'Approved changes saved.',false,null,savedNext(done));
    state.ticketDetail=await api('/api/tickets/'+b.dataset.id);await refresh();if(typeof senseAfterDecision==='function')senseAfterDecision(Number(b.dataset.id));return;
   }
   let itemId=b.dataset.id;
   if(a==='edit-ticket-item'){
    let item=state.ticketDetail?.items?.find(x=>String(x.id)===String(itemId));
    if(!item)return;
    const session=state.session, ticketId=state.ticketDetail?.id;
    const plan=item.entry_fields?typedEntryPlan(item):await sharedReviewPlan(item);
    if(session!==state.session||ticketId!==state.ticketDetail?.id)return;
    openItemEditor(item,plan||nestedPlan(item.after));return;
   } else {
    const op=a==='approve-ticket-item'?'approve':a==='return-item'?'return':a==='resubmit-item'?'resubmit':'reject';
    const note=(op==='resubmit'||(op==='approve'&&b.dataset.flowGo==='1'))?'':await askText(op==='return'?'What needs correcting?':op==='reject'?'Reason for rejection (optional)':'Reviewer note (optional)','',op==='return'?'Return for correction':op==='reject'?'Reject change':'Approve item');
    if(note===null)return;if(op==='return'&&note.trim().length<3){notify('Say what needs correcting, so the person knows what to fix.',true);return;}
    const review_fingerprint=op==='approve'?state.ticketDetail.items.find(item=>String(item.id)===itemId)?.review_fingerprint:undefined;
    await api('/api/tickets/items/'+itemId+'/'+op,{method:'POST',body:JSON.stringify({note,review_fingerprint})});
   }
   state.ticketDetail=await api('/api/tickets/'+state.ticketDetail.id);await refresh();notify('Review recorded.');if(typeof senseAfterDecision==='function')senseAfterDecision(state.ticketDetail.id);
  }catch(err){notify(err.message,true);}return;
 }
 if (['project','task','site','siteexpense','user','index-nas'].includes(a)) {
   modal(a, {button:b});
   return;
 }
 if(a==='complete'){await withBusyButton(b,'Submitting…',async()=>{try{const draft=await api('/api/tasks/'+b.dataset.id+'/complete',{method:'PATCH'});await refresh();notify('Task completion request #'+draft.ticket_id+' opened. Review it in Change requests to save the change.');}catch(err){notify(err.message,true);}});return;}
 if(a==='switch-provider'){await withBusyButton(b,'Switching…',async()=>{try{await api('/api/settings/provider',{method:'POST',body:JSON.stringify({provider:b.dataset.provider})});notify('AI provider changed; project data is untouched.');await refresh();}catch(err){notify(err.message,true);}});return;}
 if(a==='ask-auto-pause'||a==='ask-auto-run'){
  const flow=state.aiExperience?.briefing?.automations?.find(row=>row.job===b.dataset.job);
  if(!flow||!/^ask_auto_[a-z]+$/.test(flow.job))return;
  await withBusyButton(b,'Checking…',async()=>{try{
   let message;
   if(a==='ask-auto-pause'){
    const paused=b.dataset.paused!=='true';
    await api('/api/settings/all/chat_auto_'+flow.job.slice(9)+'_paused',{method:'PUT',body:JSON.stringify({value:paused})});
    message=paused?'Automation paused.':'Pause removed. Check that the workflow is active.';
   }else{
    const result=await api('/api/rhythm/run/'+flow.job,{method:'POST'});
    const outcomes={ok:'Prepared for in-app review.',already_prepared:'Already prepared. No duplicate created.',clear:'Nothing needs attention.',paused:'Check settings and current access.',reviewer_unavailable:'Only the configured reviewer can run this check.',failed:'Check failed. Retry when the source is available.'};
    message=outcomes[result.outcome]||'Check the run history.';
   }
   state.aiExperience=await api('/api/settings/ai-experience');render();notify(message);
  }catch(err){notify(err.message,true);}});
  return;
 }
 if(a==='retry-ask-studio-brief'){await withBusyButton(b,'Preparing…',async()=>{try{
  const res=await api('/api/rhythm/run/ask_studio_brief',{method:'POST'});
  const messages={ok:'The briefing is ready in Ask Sensy.',already_prepared:'Today’s briefing is already available.',paused:'The briefing is paused.',reviewer_unavailable:'Only the active reviewer can prepare this briefing.',failed:'The briefing could not be prepared. Try again.'};
  state.aiExperience=await api('/api/settings/ai-experience');render();
  notify(messages[res.outcome]||'Briefing status unavailable.',!['ok','already_prepared'].includes(res.outcome));
 }catch(err){notify(err.message,true);}});return;}
 if(a==='load-ai-experience'){await withBusyButton(b,'Loading…',async()=>{try{
  state.aiExperience=await api('/api/settings/ai-experience');render();
 }catch(err){notify(err.message,true);}});return;}
 if(a==='edit-provider'){state.aiEditProvider=state.aiEditProvider===b.dataset.provider?null:b.dataset.provider;render();return;}
 if(a==='cancel-provider-edit'){state.aiEditProvider=null;render();return;}
 if(a==='test-provider'){await withBusyButton(b,'Testing…',async()=>{try{const res=await api('/api/settings/provider/test',{method:'POST',body:JSON.stringify({provider:b.dataset.provider})});state.aiTestResult=res;render();notify(res.message,!res.ok);}catch(err){notify(err.message,true);}});return;}
 if(a==='disconnect-provider'){if(!await askConfirm('Remove the saved API key for this provider?'))return;await withBusyButton(b,'Removing…',async()=>{try{await api(`/api/settings/provider/config/${encodeURIComponent(b.dataset.provider)}`,{method:'DELETE'});state.aiEditProvider=null;state.aiTestResult=null;notify('Saved API key removed.');await refresh();}catch(err){notify(err.message,true);}});return;}});
async function accountSubmit(form){const v=Object.fromEntries(new FormData(form).entries());
 try{
  if(form.id==='changePasswordForm'){if(v.new_password!==v.repeat_password)throw new Error('The two new passwords do not match.');
   const r=await api('/api/auth/change-password',{method:'POST',body:JSON.stringify({current_password:v.current_password,new_password:v.new_password})});form.reset();notify('Password changed.'+(r.other_sessions_ended?' Other devices were signed out.':''));return;}
  if(form.id==='twoFactorSetupForm'){state.twoFactorSetup=await api('/api/auth/2fa/setup',{method:'POST',body:JSON.stringify({password:v.password||'',code:v.code,passkey:passkeyFromForm(form)})});render();return;}
  if(form.id==='twoFactorEnableForm'){const r=await api('/api/auth/2fa/enable',{method:'POST',body:JSON.stringify({code:v.code})});state.twoFactorSetup=null;state.recoveryCodes=r.recovery_codes;
   const wasLocked=state.mustSetup2fa;state.mustSetup2fa=false;state.user={...state.user,two_factor:true};await refresh();notify(wasLocked?'Two-factor login is on. StudioOS is unlocked.':'Two-factor login is on.');return;}
  if(form.id==='twoFactorCodesForm'){const r=await api('/api/auth/2fa/recovery-codes',{method:'POST',body:JSON.stringify({password:v.password||'',code:v.code,passkey:passkeyFromForm(form)})});state.recoveryCodes=r.recovery_codes;render();return;}
  if(form.id==='twoFactorDisableForm'){if(!await askConfirm('Turn off two-factor login? Signing in will need only your password.'))return;
   await api('/api/auth/2fa/disable',{method:'POST',body:JSON.stringify({password:v.password||'',code:v.code,passkey:passkeyFromForm(form)})});state.user={...state.user,two_factor:false};await refresh();notify('Two-factor login is off.');return;}
 }catch(err){notify(err.message,true);}}
document.addEventListener('submit',async e=>{
 if(e.target.id==='aiRoutingForm'){
  e.preventDefault();
  const values=Object.fromEntries(new FormData(e.target));
  await withBusyButton(e.target.querySelector('[type="submit"]'),'Saving…',async()=>{try{
   state.aiExperience=await api('/api/settings/ai-experience/routing',{method:'POST',body:JSON.stringify(values)});
   render();notify('Model choices saved.');
  }catch(err){notify(err.message,true);}});
  return;
 }
 const aiForm=e.target&&e.target.closest&&e.target.closest('[data-ai-config-form]');
 if(aiForm){
  e.preventDefault();
  const provider=aiForm.dataset.aiConfigForm;
  const btn=aiForm.querySelector('[type="submit"]');
  if(btn?.disabled)return;
  if(btn)btn.disabled=true;
  try{
   await api('/api/settings/provider/config',{method:'POST',body:JSON.stringify({
    provider,
    api_key:aiForm.api_key.value.trim(),
    model:aiForm.model.value.trim(),
    activate:Boolean(aiForm.activate?.checked),
   })});
   const tested=await api('/api/settings/provider/test',{method:'POST',body:JSON.stringify({provider})});
   state.aiTestResult=tested;
   if(tested.ok)state.aiEditProvider=null;
   await refresh();
   notify(tested.message,!tested.ok);
  }catch(err){notify(err.message,true);}
  finally{if(btn&&btn.isConnected)btn.disabled=false;}
  return;
 }
 if(['changePasswordForm','twoFactorSetupForm','twoFactorEnableForm','twoFactorCodesForm','twoFactorDisableForm'].includes(e.target.id)){e.preventDefault();accountSubmit(e.target);return;}
 if(e.target.id==='previewRequirementForm'){
 e.preventDefault();const form=e.target;
 let record;
 try{record=JSON.parse(new FormData(form).get('record')||'{}');}
 catch(err){notify('Check the format of the example values and try again.',true);return;}
 api('/api/new-types/'+Number(form.dataset.id)+'/preview-record',{method:'POST',
   body:JSON.stringify({record,phase:new FormData(form).get('phase')})})
 .then(async()=>{state.newTypeDetail=await api('/api/new-types/'+Number(form.dataset.id));render();
   document.querySelector('#newTypeReview')?.scrollIntoView({behavior:'smooth'});
   notify('Requirements checked. This preview did not save a business record.');})
 .catch(err=>notify(err.message,true));return;
 }
if(e.target.id==='capabilityCheckWorkflow'){
 e.preventDefault();const form=e.target;const id=Number(form.dataset.id);
 const data=Object.fromEntries(new FormData(form));
 api(`/api/new-types/${id}/workflow/evaluate`,{method:'POST',body:JSON.stringify({record_id:Number(data.record_id),destination:data.destination})})
 .then(result=>{state.newTypeWorkflowResult={id,...result};render();})
 .catch(err=>notify(err.message,true));return;
}
if(e.target.id==='newTypeAnswers'){
  e.preventDefault();const form=e.target;let answers={};
  for(const [k,v] of new FormData(form).entries()){if(String(v).trim())answers[k]=String(v);}
  api('/api/new-types/'+Number(form.dataset.id)+'/answers',{method:'POST',body:JSON.stringify({answers})})
   .then(async h=>{state.newTypeDetail=h;await refresh();notify('Proposal updated; source preserved.');})
   .catch(err=>notify(err.message,true));return;
 }
if(e.target.id==='agentReviewForm'){e.preventDefault();const idea=$('agentReviewInput').value;api('/api/agents/review',{method:'POST',body:JSON.stringify({agent:'schema-reviewer',record:{idea}})}).then(result=>{const el=$('agentReviewResult');if(el)el.textContent=result.decision+': '+result.findings.map(x=>x.message).join(' · ');}).catch(err=>notify(err.message,true));return;}if(e.target.id==='chatForm'){e.preventDefault();const val=$('chatInput').value;sendChat(val);}});
document.addEventListener('keydown',e=>{if(e.target.id==='chatInput'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229&&!window.matchMedia('(max-width: 700px)').matches){e.preventDefault();sendChat(e.target.value);}});
$('entryForm').addEventListener('submit',submitModal);
// One dialog box serves many forms, and the browser remembers how far it was scrolled: every opening starts at the top.
new MutationObserver(()=>{const d=$('entryDialog');if(!d.open)return;for(const el of [d,...d.querySelectorAll('*')])if(el.scrollTop)el.scrollTop=0;}).observe($('entryDialog'),{attributes:true,attributeFilter:['open']});
$('entryDialog').addEventListener('close',()=>{
 const error=$('ticketEditError');
 if(error){error.textContent='';error.hidden=true;}
});
function hasUnsentSiteDraft(){
 // A restored expense can have receipt details before its options finish loading.
 if($('entryDraftBar')&&$('siteExpensePayment')&&!$('se-photo'))return true;
 return [...$('modalFields').querySelectorAll('input, textarea, select')].some(field=>{
  if(field.disabled)return false;
  if(['pending_receipt_photo','receipt_intake_id'].includes(field.name))return Boolean(field.value);
  if(field.type==='checkbox')return field.checked!==field.defaultChecked;
  if(field.tagName==='SELECT'){
   const initial=[...field.options].find(option=>option.defaultSelected)||field.options[0];
   return field.value!==(field.dataset.initialValue??initial?.value??'');
  }
  return field.value!==field.defaultValue;
 });
}
function typedInDialog(dialog){return [...dialog.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea')].some(x=>x.value.trim()&&x.value!==x.defaultValue);}
// Forms that keep no draft ask before what was typed is thrown away, whichever way they are closed: Escape, Back, ✕ or Cancel.
// The two field forms (daily report and site expense) keep a draft and ask only on Cancel.
const ASK_BEFORE_CLOSING={user:'Close without adding this person? What you typed is lost.',task:'Close without saving this task? What you typed is lost.',project:'Close without saving this project? What you typed is lost.'};
function markDialogEdited(event){
 const dialog=$('entryDialog');
 if(event.isTrusted!==false&&dialog.open&&dialog.contains(event.target))dialog.dataset.edited='true';
}
document.addEventListener('input',markDialogEdited);
document.addEventListener('change',markDialogEdited);
$('entryDialog').addEventListener('close',()=>{delete $('entryDialog').dataset.edited;});
async function mayCloseDialog(dialog){
 const words=ASK_BEFORE_CLOSING[dialog.dataset.type];
 return !words||!(dialog.dataset.edited||typedInDialog(dialog))||await askConfirm(words,'Close without saving');
}
$('entryDialog').addEventListener('cancel',event=>{
 const dialog=$('entryDialog'),words=ASK_BEFORE_CLOSING[dialog.dataset.type];
 if(event.target!==dialog||!words||!(dialog.dataset.edited||typedInDialog(dialog)))return;
 event.preventDefault();
 mayCloseDialog(dialog).then(yes=>{if(yes){clearEntryDraft(dialog.dataset.type);dialog.close();}});
});
$('closeModal').addEventListener('click',async()=>{const dialog=$('entryDialog');if(await mayCloseDialog(dialog)){if(ASK_BEFORE_CLOSING[dialog.dataset.type])clearEntryDraft(dialog.dataset.type);dialog.close();}});
$('cancelModal').addEventListener('click',async()=>{
 const dialog=$('entryDialog'),type=dialog.dataset.type;
 if(!await mayCloseDialog(dialog))return;
 if((type==='site'||type==='siteexpense')&&hasUnsentSiteDraft()){
  if(!await askConfirm('Discard this unsent draft?', 'Discard draft'))return;
 }
 clearEntryDraft(type);
 if(type==='site')clearSiteDraft(window.localStorage,state.user?.username);
 dialog.close();
});
function invalidateMoneyCaches(){
  if(state.bk){state.bk.home=null;state.bk.billOpts=null;state.bk.journalOpts=null;state.bk.dueData=null;}
  if(state.rp){state.rp.opts=null;state.rp.data=null;}
  if(state.sales){state.sales.options=null;state.sales.books={};}
  if(state.coa){state.coa=null;}
  if(state.gk){state.gk.cache={};}
  if(state.bm?.tool)state.bm.stale=true;
  if(typeof uFinance!=='undefined')uFinance=null;
}
// After a request is approved from the box beside a form, the page behind it shows what was just saved.
async function refreshAfterApproval(){
 invalidateMoneyCaches();
 await refresh();
 try{
  if(state.bm?.tool&&typeof bmLoad==='function'&&document.getElementById('bmPanel')){await bmLoad(state.bm.tool);render();}
  if(state.view==='project'&&state.pp?.data?.project&&typeof ppLoad==='function'&&await ppLoad(state.pp.data.project.id))render();
 }catch(err){console.warn('Load failed after approval',err);}
}
$('refreshBtn').addEventListener('click',()=>withBusyButton($('refreshBtn'),null,()=>{invalidateMoneyCaches();return refresh().then(()=>notify('Dashboard refreshed.'));}));
$('menuBtn').addEventListener('click',()=>$('sidebar').classList.toggle('open'));
document.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&$('sidebar').classList.contains('open')){
  $('sidebar').classList.remove('open');$('menuBtn').focus();
 }
});
document.addEventListener('click',event=>{
 if(!event.target.closest('#sidebar,#menuBtn'))$('sidebar').classList.remove('open');
});
// Sign-in starts only once every script has loaded. If it ran sooner, a quick answer could clear the screens' starting values before they were saved (see __pristineState above).
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initialize);else initialize();
document.addEventListener('input',e=>{const el=e.target;if(!el||el.tagName!=='INPUT'||el.getAttribute('inputmode')!=='decimal')return;const out=amountEchoNote(el);if(out)out.textContent=amountEcho(el.value);});
// The line that reads an amount back, for this very box: a form with several items has a box of the same name in each.
function amountEchoNote(el){
 const find=root=>root?.querySelector('[data-amount-for="'+CSS.escape(el.name)+'"]');
 const beside=find(el.parentElement)||find(el.closest('.field,label'));
 if(beside||!el.form)return beside||null;
 const named=el.form.elements[el.name];
 return named instanceof RadioNodeList?null:find(el.form);
}
function tableRowMatches(rowText,query){const q=String(query||'').trim().toLowerCase();return !q||String(rowText||'').toLowerCase().includes(q);}   // search: a row stays if it contains the typed words
// What was typed in a list's search box stays for that screen, for this person, until the tab is closed.
function tableSearchKey(n){return 'studioos-find:'+(state.user?.username||'')+':'+state.view+':'+n;}
function tableSearchKept(n){try{return sessionStorage.getItem(tableSearchKey(n))||'';}catch(e){return '';}}
function tableSearchKeep(n,value){try{if(value)sessionStorage.setItem(tableSearchKey(n),value);else sessionStorage.removeItem(tableSearchKey(n));}catch(e){}}
function addTableSearch(){document.querySelectorAll('.table-wrap').forEach(wrap=>{const table=wrap.querySelector('table.data-table');if(!table||wrap.classList.contains('tp-list-wrap')||wrap.dataset.hasSearch==='1'||wrap.previousElementSibling?.classList.contains('table-search'))return;const tbody=table.querySelector('tbody');const rows=[...table.querySelectorAll('tbody tr')];if(rows.length<8)return;
 wrap.dataset.hasSearch='1';
 const box=document.createElement('input');box.type='search';box.className='form-input table-search';box.placeholder='Search this list';box.setAttribute('aria-label','Search this list');
 const place=document.querySelectorAll('.table-search').length;
 const count=document.createElement('small');count.className='muted table-search-count';count.setAttribute('aria-live','polite');
 const cols=table.querySelectorAll('thead th').length||1;
 const emptyRow=document.createElement('tr');emptyRow.className='table-no-matches';emptyRow.hidden=true;emptyRow.innerHTML=`<td colspan="${cols}" class="muted">No matching rows</td>`;
 if(tbody)tbody.appendChild(emptyRow);
 box.addEventListener('input',()=>{let shown=0;rows.forEach(r=>{const ok=tableRowMatches(r.textContent,box.value);r.hidden=!ok;if(ok)shown++;});emptyRow.hidden=shown>0;count.textContent=box.value.trim()?`Showing ${shown} of ${rows.length}`:'';tableSearchKeep(place,box.value);});
 wrap.parentNode.insertBefore(box,wrap);wrap.parentNode.insertBefore(count,wrap);
 box.value=tableSearchKept(place);if(box.value)box.dispatchEvent(new Event('input'));});}
// Extra work that must follow every screen draw is registered here, in order, instead of wrapping render() again.
const afterRenderHooks=[];function onAfterRender(fn){afterRenderHooks.push(fn);}
{const _renderCore=render;render=function(){_renderCore.apply(this,arguments);for(const hook of afterRenderHooks){try{hook();}catch(e){}}};}
onAfterRender(()=>{addTableSearch();});
function waitingCounts(st){const wq=st.workQueue;   // the server counts across ALL tickets; the loaded page is only a fallback
 if(wq&&typeof wq.to_review==='number')return {tickets:wq.to_review,parked:Number(wq.parked)||0,toSave:Number(wq.approved_to_save)||0,returned:Number(wq.returned_for_correction)||0};
 const open=t=>!['committed','reversed'].includes(t.status)&&(t.items||[]).some(i=>i.status==='pending');const parkedDone=['approved_design_only','rejected','revoked_design_only','kept'];
 return {tickets:(st.tickets||[]).filter(open).length,parked:(st.newTypes||[]).filter(h=>!parkedDone.includes(h.state)).length,toSave:0,returned:0};}   // one place to see everything waiting for you
function waitingItems(st,limit=5){const c=waitingCounts(st);const open=t=>!['committed','reversed'].includes(t.status)&&(t.items||[]).some(i=>i.status==='pending');const parkedDone=['approved_design_only','rejected','revoked_design_only','kept'];
 return {counts:c,tickets:(st.tickets||[]).filter(open).slice(0,limit),parked:(st.newTypes||[]).filter(h=>!parkedDone.includes(h.state)).slice(0,limit)};}
function waitingForYou(){const w=waitingItems(state),c=w.counts;if(!c.tickets&&!c.parked&&!c.toSave&&!c.returned)return `<section class="panel v-pad"><strong>Nothing is waiting for you.</strong></section>`;   // one list of everything waiting, with a button on each row
 const ticketRows=w.tickets.map(t=>`<li class="row-between"><span><strong>${esc(requestTitle(t))}</strong> <span class="muted">${esc(requestBy(t))}</span></span><button class="btn btn-primary btn-sm" data-action="open-ticket" data-id="${Number(t.id)}">Review</button></li>`).join('');
 const parkedRows=w.parked.map(h=>`<li class="row-between"><span><strong>Waiting for a place #${Number(h.id)}</strong> <span class="muted">${esc(String(h.raw_payload?.text||'').slice(0,80))}</span></span><button class="btn btn-secondary btn-sm" data-action="open-new-type" data-id="${Number(h.id)}">Review</button></li>`).join('');
 return `<section class="panel v-pad"><strong>Waiting for you</strong><ul class="rs-history">${ticketRows}${parkedRows}</ul><div class="row-between mt-17">${c.toSave?`<button class="btn btn-secondary btn-sm" data-view="tickets">${c.toSave} approved, waiting to be saved</button>`:''}${c.returned?`<button class="btn btn-secondary btn-sm" data-view="tickets">${c.returned} sent back for correction</button>`:''}${c.tickets>w.tickets.length?`<button class="btn btn-secondary btn-sm" data-view="tickets">All ${c.tickets} change requests</button>`:''}${c.parked>w.parked.length?`<button class="btn btn-secondary btn-sm" data-view="newtypes" data-tab="waiting">All ${c.parked} waiting for a place</button>`:''}</div></section>`;}
function approvalLimitPanel(){const v=state.approvalLimit,m=state.approvalMonthly;return `<section class="panel section-gap" id="approvalLimitPanel"><div class="panel-head"><div><div class="panel-title">Manager approval limit</div><div class="panel-sub">Let Managers approve costs and payments up to this amount each, entered by someone else. Above it, only you can approve. Leave empty or 0 to switch it off.</div></div></div>
 <form class="panel-body" id="approvalLimitForm"><div class="field"><label for="f-limit">Limit per entry (₹)</label><input class="form-input" id="f-limit" name="limit" type="text" inputmode="decimal" autocomplete="off" value="${v?esc(String(v/100)):''}" placeholder="e.g. 5,000"><small class="muted amount-echo" data-amount-for="limit" aria-live="polite">${v?esc(amountEcho(String(v/100))):''}</small></div><div class="field"><label for="f-monthly">Monthly total for each Manager (₹, optional)</label><input class="form-input" id="f-monthly" name="monthly" type="text" inputmode="decimal" autocomplete="off" value="${m?esc(String(m/100)):''}" placeholder="e.g. 50,000"><small class="muted amount-echo" data-amount-for="monthly" aria-live="polite">${m?esc(amountEcho(String(m/100))):''}</small></div><div class="g-actions"><button class="btn btn-primary" type="submit">Save limits</button></div></form></section>`;}
function moneyAmountField(id, label, value='') {
 const hint=`${id}-amount-echo`;
 return `<div class="field"><label for="${esc(id)}-amount">${esc(label)}</label>
  <input class="form-input" id="${esc(id)}-amount" name="amount" inputmode="decimal" value="${esc(value)}"
   aria-describedby="${esc(hint)}" placeholder="e.g. 1,250.50" required>
  <small id="${esc(hint)}" class="muted amount-echo" data-amount-for="amount" aria-live="polite">${esc(amountEcho(value))}</small></div>`;
}
function rupeesToPaise(raw){raw=String(raw||'').trim();if(!raw||raw==='0')return 0;const echo=amountEcho(raw);if(!echo||echo.startsWith('Check'))return null;return Math.round(Number(raw.replace(/^(?:₹|rs\.?|inr)\s*/i,'').replace(/,/g,''))*100);}
document.addEventListener('submit',async e=>{if(e.target.id!=='approvalLimitForm')return;e.preventDefault();const f=new FormData(e.target);const paise=rupeesToPaise(f.get('limit')),monthly=rupeesToPaise(f.get('monthly'));
 if(paise===null||monthly===null){notify('Enter an amount such as 5,000',true);return;}
 try{const r=await api('/api/approval-limits',{method:'PUT',body:JSON.stringify({manager_per_transaction_paise:paise,monthly_per_manager_paise:monthly})});state.approvalLimit=r.manager_per_transaction_paise;state.approvalMonthly=r.monthly_per_manager_paise;notify(paise?'Manager approval limits saved.':'Manager approval limits switched off.');render();}catch(err){notify(err.message,true);}});
function personLimitsPanel(){const rows=(state.personLimits||[]);
 const body=rows.length?rows.map(p=>{const per=p.per_transaction_paise,mon=p.monthly_paise;return `<form class="person-limit-form panel-body" data-user="${Number(p.user_id)}"><div><strong>${esc(p.display_name||p.username)}</strong> <span class="muted">${p.inherits_role?'follows the limit above':'has their own limits'}</span></div>
  <div class="field"><label for="pl-per-${Number(p.user_id)}">Per entry (₹)</label><input class="form-input" id="pl-per-${Number(p.user_id)}" name="per" type="text" inputmode="decimal" autocomplete="off" value="${per?esc(String(per/100)):''}" placeholder="0 = cannot approve money"><small class="muted amount-echo" data-amount-for="per" aria-live="polite">${per?esc(amountEcho(String(per/100))):''}</small></div>
  <div class="field"><label for="pl-mon-${Number(p.user_id)}">Monthly total (₹)</label><input class="form-input" id="pl-mon-${Number(p.user_id)}" name="monthly" type="text" inputmode="decimal" autocomplete="off" value="${mon?esc(String(mon/100)):''}" placeholder="empty = no monthly total"><small class="muted amount-echo" data-amount-for="monthly" aria-live="polite">${mon?esc(amountEcho(String(mon/100))):''}</small></div>
  <div class="g-actions"><button class="btn btn-primary btn-sm" type="submit">Save for ${esc(p.display_name||p.username)}</button>${p.inherits_role?'':`<button class="btn btn-secondary btn-sm" type="button" data-person-clear="${Number(p.user_id)}">Use the role limit</button>`}</div></form>`}).join(''):'<div class="panel-body"><p class="muted">There are no active Managers yet.</p></div>';
 return `<section class="panel section-gap" id="personLimitsPanel"><div class="panel-head"><div><div class="panel-title">Limits for each Manager</div><div class="panel-sub">Give one Manager their own limits. A Manager without their own follows the limit above. Per entry 0 means they cannot approve money; a monthly total left empty means no monthly total.</div></div></div>${body}</section>`;}
async function loadPersonLimits(){state.personLimits=await api('/api/approval-limits/people');}
document.addEventListener('submit',async e=>{const form=e.target.closest&&e.target.closest('.person-limit-form');if(!form)return;e.preventDefault();const f=new FormData(form);const per=rupeesToPaise(f.get('per')),mon=rupeesToPaise(f.get('monthly'));
 if(per===null||mon===null){notify('Enter an amount such as 5,000',true);return;}
 try{await api('/api/approval-limits/people/'+Number(form.dataset.user),{method:'PUT',body:JSON.stringify({per_transaction_paise:per,monthly_paise:mon})});await loadPersonLimits();notify('Limits saved for this Manager.');render();}catch(err){notify(err.message,true);}});
document.addEventListener('click',async e=>{const b=e.target.closest&&e.target.closest('[data-person-clear]');if(!b)return;try{await api('/api/approval-limits/people/'+Number(b.dataset.personClear),{method:'DELETE'});await loadPersonLimits();notify('This Manager now follows the role limit.');render();}catch(err){notify(err.message,true);}});
onAfterRender(()=>{if(state.view==='team'&&isAdmin()&&!$('approvalLimitPanel')){if(state.approvalLimit===undefined||state.personLimits===undefined){Promise.all([api('/api/approval-limits'),api('/api/approval-limits/people')]).then(([r,people])=>{state.approvalLimit=r.manager_per_transaction_paise;state.approvalMonthly=r.monthly_per_manager_paise;state.personLimits=people;render();}).catch(()=>{});return;}$('mainContent').insertAdjacentHTML('beforeend',approvalLimitPanel()+personLimitsPanel());}});
function approvalRightsPanel(){const r=state.myRights;if(!r)return '';const list=r.can_approve_everything?'<p>As the owner you can approve everything.</p>':(r.can_approve.length?`<p>${r.can_approve.map(esc).join(' · ')}</p>`:'<p class="muted">Nothing yet, apart from the money limit below.</p>');
 return `<section class="panel section-gap" id="approvalRightsPanel"><div class="panel-head"><div class="panel-title">What you can approve</div></div><div class="panel-body">${list}${r.money_limit_rupees?`<p>Costs and payments up to <strong>${inr(r.money_limit_rupees)}</strong> each, entered by someone else.</p>`:''}${r.monthly_total_rupees?`<p>Up to <strong>${inr(r.monthly_total_rupees)}</strong> in total each month; <strong>${inr(r.approved_this_month_rupees||0)}</strong> used so far.</p>`:''}<p class="muted">${esc(r.own_entry_rule)}</p></div></section>`;}
onAfterRender(()=>{if(state.view==='approvals'&&state.user&&!$('approvalRightsPanel')){if(state.myRights===undefined){state.myRights=null;api('/api/my-approval-rights').then(r=>{state.myRights=r;render();}).catch(()=>{});return;}$('mainContent').insertAdjacentHTML('beforeend',approvalRightsPanel());}});
document.addEventListener('input',e=>{const form=e.target&&e.target.closest&&e.target.closest('#entryForm');const d=$('entryDialog');if(!form||!d||d.dataset.type!=='site'||!state.user)return;saveSiteDraft(window.localStorage,state.user.username,Object.fromEntries(new FormData(form).entries()));});
document.addEventListener('change',async e=>{
 const picker=e.target.closest&&e.target.closest('[data-doc-category]');
 if(picker){const id=Number(picker.dataset.docCategory);const doc=state.docs.find(d=>d.id===id);const value=picker.value||null;
  if(!doc||(doc.category||null)===value)return;
  picker.disabled=true;
  try{const r=await api('/api/tickets/proposals',{method:'POST',body:JSON.stringify({kind:'document_categorize',data:{document_id:id,category:value},evidence:'File category chosen on the Documents screen'})});
   notify(`File category change #${r.ticket_id} sent for approval.`);if(typeof senseOfferImmediateReview==='function')senseOfferImmediateReview(r.ticket_id,'File category ready to check');}
  catch(err){notify(err.message,true);}
  finally{picker.value=doc.category||'';picker.disabled=false;}   // the list shows the saved category until the ticket is approved
  return;}
 if(e.target.name==='client_id'&&e.target.closest('#entryForm')&&$('entryDialog').dataset.type==='project')syncNewProjectClient($('entryForm'));
 if(e.target.name==='project_id'&&e.target.closest('#entryForm')&&$('entryDialog').dataset.type==='siteexpense')loadSiteExpenseOptions();
 if(e.target.name==='vendor_id'&&e.target.closest('#entryForm')&&$('entryDialog').dataset.type==='siteexpense')syncSiteVendorChoice($('entryForm'));
 const form=e.target.closest('#entryForm');
 if(!form||$('entryDialog').dataset.type!=='siteexpense')return;
 if(e.target.id==='se-photo'){
  form.elements.receipt_intake_id.value='';
  if(e.target.files.length){
   form.elements.pending_receipt_photo.value='yes';
   form.elements.receipt_id.value='';
  }
  showSitePhotoState(form);
  rememberEntryDraft(e);
 }
 if(e.target.name==='receipt_id'&&e.target.value){
  form.elements.pending_receipt_photo.value='';
  form.elements.receipt_intake_id.value='';
  $('se-photo').value='';
  showSitePhotoState(form);
  rememberEntryDraft(e);
 }
});
document.addEventListener('click',e=>{
 if(e.target.id!=='se-remove-photo')return;
 const form=e.target.closest('#entryForm');
 form.elements.pending_receipt_photo.value='';
 form.elements.receipt_intake_id.value='';
 $('se-photo').value='';
 showSitePhotoState(form);
 rememberEntryDraft(e);
});
document.addEventListener('click',e=>{if(e.target.closest&&e.target.closest('[data-action="retry-refresh"]'))refresh();if(e.target.closest&&e.target.closest('[data-action="export-tasks-csv"]'))exportTasksCsv();const det=e.target.closest&&e.target.closest('[data-action="open-task-detail"]');if(det&&typeof openTaskDetailDrawer==='function')openTaskDetailDrawer(det.dataset.id);});
document.addEventListener('submit',async e=>{const f=e.target&&e.target.closest&&e.target.closest('#budgetProposeForm');if(!f)return;e.preventDefault();const btn=f.querySelector('[type="submit"]');if(btn?.disabled)return;const amountPaise=rupeesToPaise(f.amount_rupees.value);if(!amountPaise||amountPaise<=0){notify('Enter a positive budget amount in rupees.',true);return;}if(btn)btn.disabled=true;try{await api('/api/budgets/propose',{method:'POST',body:JSON.stringify({kind:'budget_set',data:{project_id:Number(f.project_id.value),scope:'project',amount_paise:amountPaise}})});f.reset();notify(draftSentMessage());await refresh();}catch(err){notify(err.message,true);}finally{if(btn&&btn.isConnected)btn.disabled=false;}});
onAfterRender(()=>{if(state.user&&!$('refreshBanner')&&!$('mainContent').querySelector('[data-retry-load]')&&(state.refreshFailed||[]).length&&!document.body.classList.contains('chat-mode')){$('mainContent').insertAdjacentHTML('afterbegin',refreshBanner());}});

document.addEventListener('submit', async event => {
 const form = event.target;
 if (form.id !== 'budgetBooksForm') return;
 event.preventDefault();
 const button = form.querySelector('button[type="submit"]');
 const session = state.session;
 button.disabled = true;
 try {
   const data = await api('/api/finance-ledger/project-costs/'+Number(form.elements.project.value));
   if (state.view === 'budget' && state.session === session && form.isConnected) {
     state.budgetLedger = {session,data};
     render();
     document.getElementById('budgetBooksProject')?.focus();
   }
 } catch (error) { notify(error.message,true); }
 finally { button.disabled = false; }
});
