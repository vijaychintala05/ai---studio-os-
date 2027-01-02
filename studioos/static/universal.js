'use strict';
// A business type's form: the fields it needs first, and the optional ones folded under "Optional details".
function uGroupFields(fields,render){
 const needed=fields.filter(f=>f.required),optional=fields.filter(f=>!f.required);
 if(!needed.length||!optional.length)return fields.map(render).join('');
 return `<fieldset class="form-section"><legend>Details</legend><div class="form-section-body">${needed.map(render).join('')}</div></fieldset>`+
  `<details class="form-more"><summary>Optional details (${optional.length})</summary><div class="form-section-body">${optional.map(render).join('')}</div></details>`;
}
/* One generic renderer. It never executes metadata or JavaScript obtained from records. */
let uTypes=[],uRelations=[],uSelected=null,uRecords=[],uFinance=null,uFinanceLoading=false,uNotice='',uEditing=null,uViews=[],uNotifications=[],uCalculations=[],uDocuments=[],uDocPreview=null,uDocHistory=[],uDocProjectId=0;
function clearUniversalSession(){
 if(typeof uBuilder!=='undefined')uBuilder=null;uTypes=[];uRelations=[];uSelected=null;uRecords=[];uFinance=null;uFinanceLoading=false;uNotice='';uEditing=null;
 uViews=[];uNotifications=[];uCalculations=[];uDocuments=[];uDocPreview=null;uDocHistory=[];uDocProjectId=0;
}
const uText=x=>esc(x===null?'':typeof x==='object'?JSON.stringify(x):x);
// Financial output never rounds through IEEE-754 floating point.
function uPaise(n){
 try{
  const v=BigInt(n);const a=v<0n?-v:v;
  const rs=String(a/100n);
  const grouped=rs.length>3?rs.slice(0,-3).replace(/\B(?=(\d{2})+(?!\d))/g,',')+','+rs.slice(-3):rs;
  return `${v<0n?'-':''}₹${grouped}.${String(a%100n).padStart(2,'0')}`;
 }catch{return 'Invalid amount';}
}
function uLedgerLoading(label='Loading…'){
 const output=document.getElementById('uLedgerOutput');
 if(!output)return null;
 output.innerHTML=`<div class="loading" role="status">${esc(label)}</div>`;
 // On a phone the page opens below the list, so go to its top; on a wide screen it is already in view beside the list.
 output.scrollIntoView({behavior:'smooth',block:window.innerWidth<=900?'start':'nearest'});
 return output;
}
function uAdvanceStatus(a){
 if(a.reversed)return 'Undone';
 const applied=(a.applied_to_bills||[]).filter(x=>!x.reversed).map(x=>'bill #'+x.bill_id);
 return applied.length?'Applied to '+applied.join(', '):'Unused';
}
function uAdvancesHtml(data){
 const list=Array.isArray(data)?data:(data?.advances||[]);
 if(!list.length)return '<h3>Supplier advances</h3><p class="acb-none">No supplier advances recorded yet.</p>';
 const rows=list.map(a=>[
  '#'+(a.id??a.advance_id??''), a.supplier_name||(a.supplier_id?'Supplier #'+a.supplier_id:'—'),
  a.payment_date||a.date||'—', a.payment_reference||a.reference||'—',
  uPaise(a.amount_paise??0), uPaise(a.reversed?0:(a.remaining_paise??a.unallocated_paise??0)), uAdvanceStatus(a),
 ]);
 return uLedgerTable('Supplier advances',['ID','Supplier','Date','Reference','Amount','Remaining','Status'],rows);
}
function uReversalsHtml(data){
 const list=Array.isArray(data)?data:(data?.reversals||[]);
 if(!list.length)return '<h3>Reversals</h3><p class="acb-none">No reversals recorded yet.</p>';
 const rows=list.map(r=>[
  String(r.kind||r.source_event||'Reversal').replaceAll('_',' '),
  r.entry_date||String(r.reversed_at||'').slice(0,10)||'—',
  r.original_journal_id?'#'+r.original_journal_id:'—', r.reversing_journal_id?'#'+r.reversing_journal_id:'—',
  r.reason||'—', r.ticket_id?'#'+r.ticket_id:'—',
 ]);
 return uLedgerTable('Reversals (newest first)',['What was reversed','Date','Original entry','Reversing entry','Reason','Change request'],rows);
}
function uPeriodsHtml(data){
 const list=Array.isArray(data)?data:(data?.closed_periods||data?.periods||[]);
 if(!list.length)return '<h3>Closed periods</h3><p class="acb-none">No closed accounting periods yet.</p>';
 const rows=list.map(p=>[
  p.year_month||p.period||'—', String(p.closed_at||p.created_at||'').slice(0,10)||'—',
  p.ticket_id?'#'+p.ticket_id:'—',
 ]);
 return uLedgerTable('Closed accounting periods',['Period','Closed on','Change request'],rows);
}
// Ledger correction forms pick the bill, payment or advance from a list instead of asking for typed numbers.
const UL_PICK_ACTIONS=['finance-enable-advances','finance-bill','finance-allocate-advance','finance-reverse-payment','finance-reverse-advance-allocation','finance-reverse-bill','finance-close-period'];
async function uLedgerPickLists(action,companies){
 const ids=companies.map(c=>Number(c.id));
 const each=async path=>(await Promise.all(ids.map(id=>api(path+id).catch(()=>null)))).filter(Boolean);
 const lists={purchaseOrders:[],vendors:[],advances:[],bills:[],payments:[]};
 if(['finance-bill','finance-allocate-advance','finance-reverse-bill'].includes(action)){
  const options=await api('/api/books/bill-options').catch(()=>({}));
  lists.purchaseOrders=options.purchase_orders||[];lists.vendors=options.vendors||[];
 }
 if(['finance-allocate-advance','finance-reverse-advance-allocation'].includes(action))
  lists.advances=(await each('/api/finance-ledger/advances/')).flatMap(r=>r.advances||[]);
 if(['finance-allocate-advance','finance-reverse-bill'].includes(action))
  lists.bills=(await each('/api/finance-ledger/payables/')).flatMap(r=>r.bills||[]);
 if(action==='finance-reverse-payment')
  lists.payments=(await each('/api/finance-ledger/supplier-payments/')).flatMap(r=>r.payments||[]);
 return lists;
}
function uLedgerActionFields(action,ctx){
 const rs=p=>paiseText(p,{fixed:true});
 const vendor=id=>(ctx.vendors||[]).find(v=>Number(v.id)===Number(id))?.name||'Supplier #'+id;
 const pick=(name,label,rows,empty)=>rows.length
  ?`<label class="field"><span>${esc(label)}</span><select class="form-input" name="${name}" required><option value="">Choose…</option>${rows.map(([value,text])=>`<option value="${esc(value)}">${esc(text)}</option>`).join('')}</select></label>`
  :`<p class="muted">${esc(empty)}</p>`;
 const reason=(placeholder,min)=>`<label class="field"><span>Reason</span><textarea class="form-input" name="reason" maxlength="400"${min?` minlength="${min}"`:''} required placeholder="${esc(placeholder)}"></textarea></label>`;
 const company=pick('entity_id','Company',(ctx.companies||[]).map(c=>[Number(c.id),c.name]),'Set up a company first.');
 const advances=(ctx.advances||[]).filter(a=>!a.reversed);
 if(action==='finance-enable-advances')return{title:'Turn on supplier advances',fields:`<p class="muted">Adds an account for money paid to suppliers before their bill. Do this once per company.</p>${company}<label class="field"><span>Account code for supplier advances</span><input class="form-input" name="advance_code" required maxlength="30" value="1300"></label>`};
 if(action==='finance-bill')return{title:'Propose supplier bill (against PO)',fields:pick('po_id','Purchase order',(ctx.purchaseOrders||[]).map(o=>[Number(o.id),`${o.po_number} · ${vendor(o.supplier_id)} · ${rs(o.remaining_paise)} left to bill`]),'No approved purchase order has an amount left to bill.')+`<label class="field"><span>Invoice number</span><input class="form-input" name="invoice_number" required maxlength="120" placeholder="INV-2026-001"></label>${moneyAmountField('u-bill-amt','Amount (₹)')}<label class="field"><span>Bill date</span><input class="form-input" type="date" name="bill_date" required></label><label class="field"><span>Due date</span><input class="form-input" type="date" name="due_date" required></label><label class="field"><span>Payment terms (days)</span><input class="form-input" type="number" min="0" step="1" name="payment_terms_days" value="30" required></label>`};
 if(action==='finance-allocate-advance')return{title:'Apply a supplier advance to a bill',fields:
  pick('advance','Advance',advances.filter(a=>Number(a.unallocated_paise)>0).map(a=>[`${a.kind==='cash'?'cash':'bank'}:${Number(a.id)}`,`${a.supplier_name||'Supplier #'+a.supplier_id} · ${a.payment_reference||'#'+a.id} · ${rs(a.unallocated_paise)} unused`]),'No supplier advance has money left to apply.')+
  pick('bill_id','Purchase order bill',(ctx.bills||[]).filter(b=>!b.reversed&&Number(b.outstanding_paise)>0).map(b=>[Number(b.bill_id),`${b.invoice_number} · ${vendor(b.supplier_id)} · ${rs(b.outstanding_paise)} owed`]),'No purchase order bill is owed.')+
  moneyAmountField('u-alloc-amt','Amount to apply (₹)')};
 if(action==='finance-reverse-payment')return{title:'Reverse a supplier payment',fields:pick('payment','Payment',(ctx.payments||[]).map(p=>[`${p.kind==='cash'?'cash':'bank'}:${Number(p.id)}`,`${p.payment_reference} · ${p.supplier_name||'Supplier'} · bill ${p.invoice_number} · ${rs(p.amount_paise)}${p.payment_date?' · '+p.payment_date:''}${p.bank_reconciled?' · matched in Bank feed':''}`]),'No purchase order bill payment can be reversed. Payments on everyday bills are reversed from the supplier in Books.')+reason('Why this payment is being reversed')};
 if(action==='finance-reverse-advance-allocation'){
  const applied=advances.flatMap(a=>(a.applied_to_bills||[]).filter(x=>!x.reversed).map(x=>[`${a.kind==='cash'?'cash':'bank'}:${Number(x.id)}`,`${a.supplier_name||'Supplier #'+a.supplier_id} · advance ${a.payment_reference||'#'+a.id} · bill #${x.bill_id} · ${rs(x.amount_paise)}`]));
  return{title:'Undo an advance applied to a bill',fields:`<p class="muted">The bill is owed again and the money goes back to the supplier's unused advance.</p>`+pick('allocation','Applied advance',applied,'No advance is applied to a bill.')+reason('Why this advance should come off the bill',5)};
 }
 if(action==='finance-reverse-bill')return{title:'Reverse a supplier bill',fields:`<p class="muted">Reverse any payment or applied advance on the bill first.</p>`+pick('bill_id','Purchase order bill',(ctx.bills||[]).filter(b=>!b.reversed).map(b=>[Number(b.bill_id),`${b.invoice_number} · ${vendor(b.supplier_id)} · ${rs(b.gross_paise)}`]),'No purchase order bill can be reversed. Everyday bills are reversed from the supplier in Books.')+reason('Why this bill is being reversed')};
 if(action==='finance-close-period')return{title:'Close accounting period',fields:`${company}<label class="field"><span>Month to close</span><input class="form-input" type="month" name="year_month" required value="${esc(typeof localMonthIso==='function'?localMonthIso():new Date().toISOString().slice(0,7))}"></label><label class="field"><span>Reason / verification note</span><textarea class="form-input" name="reason" maxlength="400" required placeholder="Books reconciled and verified"></textarea></label>`};
 return{title:'',fields:''};
}
/* A form whose list is empty has nothing to send: only the sentence that says so is shown. */
function uLedgerNothing(action,ctx){
 const rows=s=>(s||[]).filter(x=>!x.reversed);
 if(action==='finance-reverse-payment'&&!(ctx.payments||[]).length)return 'No purchase order bill payment can be reversed. Payments on everyday bills are reversed from the supplier in Books.';
 if(action==='finance-reverse-bill'&&!rows(ctx.bills).length)return 'No purchase order bill can be reversed. Everyday bills are reversed from the supplier in Books.';
 if(action==='finance-reverse-advance-allocation'&&!rows(ctx.advances).some(a=>rows(a.applied_to_bills).length))return 'No advance is applied to a bill.';
 if(action==='finance-allocate-advance'&&!rows(ctx.advances).some(a=>Number(a.unallocated_paise)>0))return 'No supplier advance has money left.';
 if(action==='finance-allocate-advance'&&!rows(ctx.bills).some(b=>Number(b.outstanding_paise)>0))return 'No purchase order bill is owed.';
 if(action==='finance-bill'&&!(ctx.purchaseOrders||[]).length)return 'No approved purchase order has anything left to bill.';
 return '';
}
function uLedgerActionData(action,fd,key){
 const picked=(value,label)=>{const m=/^(bank|cash):([1-9]\d*)$/.exec(String(value||''));if(!m)throw new Error('Choose '+label+'.');return{cash:m[1]==='cash',id:Number(m[2])};};
 const id=(value,label)=>{const n=Number(value);if(!Number.isInteger(n)||n<1)throw new Error('Choose '+label+'.');return n;};
 const text=value=>String(value||'').trim();
 const amount=()=>{const a=rupeesToPaise(fd.amount);if(!a||a<=0)throw new Error('Enter a valid amount in rupees.');return a;};
 if(action==='finance-enable-advances'){const code=text(fd.advance_code);if(!code)throw new Error('Enter an account code.');return{entity_id:id(fd.entity_id,'a company'),advance_code:code};}
 if(action==='finance-bill')return{po_id:id(fd.po_id,'a purchase order'),invoice_number:text(fd.invoice_number),amount_paise:amount(),bill_date:fd.bill_date,due_date:fd.due_date,payment_terms_days:Number(fd.payment_terms_days||0)};
 if(action==='finance-allocate-advance'){const a=picked(fd.advance,'an advance');return{[a.cash?'cash_advance_id':'advance_id']:a.id,bill_id:id(fd.bill_id,'a bill'),amount_paise:amount(),idempotency_key:key};}
 if(action==='finance-reverse-payment'){const p=picked(fd.payment,'a payment');return{[p.cash?'cash_payment_id':'payment_id']:p.id,reason:text(fd.reason)};}
 if(action==='finance-reverse-advance-allocation'){const a=picked(fd.allocation,'an applied advance');return{[a.cash?'cash_allocation_id':'allocation_id']:a.id,reason:text(fd.reason)};}
 if(action==='finance-reverse-bill')return{bill_id:id(fd.bill_id,'a bill'),reason:text(fd.reason)};
 if(action==='finance-close-period')return{entity_id:id(fd.entity_id,'a company'),year_month:fd.year_month,reason:text(fd.reason)};
 throw new Error('This form is not available.');
}
const U_MONEY_COLUMNS=new Set(['Debit','Credit','Balance','Amount','Remaining']);
function uLedgerTable(title,columns,rows,total=null){
 const num=i=>U_MONEY_COLUMNS.has(columns[i])?' class="num"':'';
 const line=(row,cls='')=>`<tr${cls}>${row.map((value,i) => `<td${num(i)}>${esc(value)}</td>`).join('')}</tr>`;
 return `<h3>${esc(title)}</h3><div class="w-table-wrap"><table class="w-table acb-table"><thead><tr>${columns.map((label,i) => `<th scope="col"${num(i)}>${esc(label)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>line(r)).join('')}</tbody>${total?`<tfoot>${line(total,' class="acb-total"')}</tfoot>`:''}</table></div>`;
}
function uTrialBalanceHtml(report){
 const amount=p=>Number(p)?uPaise(p):'';
 const used=report.accounts.filter(a=>Number(a.debit_paise)||Number(a.credit_paise)),idle=report.accounts.filter(a=>!used.includes(a));
 const quiet=idle.length?`<details class="acb-idle"><summary>${idle.length} account${idle.length===1?'':'s'} with no balance</summary><ul>${idle.map(a=>`<li>${esc(a.name)} <span class="muted">${esc(a.code)}</span></li>`).join('')}</ul></details>`:'';
 if(!used.length)return `<h3>Trial balance</h3><p class="acb-none">Nothing has been posted yet. The first approved bill, payment or expense will show here.</p>${quiet}`;
 return uLedgerTable('Trial balance',['Account','Code','Debit','Credit'],
  used.map(a => [a.name, a.code, amount(a.debit_paise), amount(a.credit_paise)]),
  ['Total', '', uPaise(report.total_debit_paise), uPaise(report.total_credit_paise)])+quiet;
}
function uEventWords(event){return typeof rpEventLabel==='function'?rpEventLabel(event):String(event||'').toLowerCase().replaceAll('_',' ');}
function uJournalRegisterHtml(journals){
 if (!journals.length) return '<h3>Journal register</h3><p class="acb-none">No journals posted yet.</p>';
 // One block for each entry, newest first: what was debited, then what was credited, set in from the left as in a day book.
 const blocks=[...journals].reverse().map(j=>{
  const lines=[...j.lines].sort((a,b)=>(a.side==='debit'?0:1)-(b.side==='debit'?0:1));
  return `<tbody class="acb-entry"><tr class="acb-entry-head"><th scope="rowgroup" colspan="3">${esc(uEventWords(j.source_event))} <span class="muted">${j.date?esc(dayText(j.date))+', ':''}journal ${Number(j.id)}, from <button type="button" class="cx-link" data-action="open-ticket" data-id="${Number(j.ticket_id)}">request #${Number(j.ticket_id)}</button></span></th></tr>`+
   lines.map(l=>`<tr><td class="acb-${l.side==='debit'?'dr':'cr'}">${esc(l.account_name||'Account '+l.account_id)}</td><td class="num">${l.side==='debit'?uPaise(l.amount_paise):''}</td><td class="num">${l.side==='credit'?uPaise(l.amount_paise):''}</td></tr>`).join('')+'</tbody>';
 }).join('');
 return `<h3>Journal register</h3><div class="w-table-wrap"><table class="w-table acb-table"><thead><tr><th scope="col">Entry</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th></tr></thead>${blocks}</table></div>`;
}
function uAssuranceHtml(r){
 const ok=r.passed===true;
 const fact=(label,value)=>`<div><dt>${label}</dt><dd>${value}</dd></div>`;
 return `<div class="universal-finance-audit"><h3>Books check: ${ok?'all in order':'needs a look'}</h3>
 <p class="muted">${esc(r.scope)}. ${Number(r.journal_count)} entries, ${Number(r.line_count)} lines.</p>
 ${r.findings.length?`<h4>What needs a look</h4><ul class="acb-findings">${r.findings.map(x=>`<li>${esc(x.message)} <span class="muted">${esc(x.code)}${x.journal_id?', journal '+Number(x.journal_id):''}</span></li>`).join('')}</ul>`:'<p>Nothing out of place found.</p>'}
 <dl class="acb-facts">${fact('Total debits',uPaise(r.total_debit_paise))}${fact('Total credits',uPaise(r.total_credit_paise))}${fact('Owed to suppliers in the accounts',r.ap_control_credit_paise===null?'Not set up':uPaise(r.ap_control_credit_paise))}${fact('Unpaid supplier bills',r.supplier_outstanding_paise===null?'Not available':uPaise(r.supplier_outstanding_paise))}</dl>
 <p class="muted">This is a quick check of the books, not an audit. It doesn't confirm bank balances or GST and TDS filings.</p></div>`;
}
function uDrCr(p){const s=uPaise(p);return s.startsWith('-')?s.slice(1)+' Cr':s==='₹0.00'?s:s+' Dr';}
function uGeneralLedgerHtml(r){
 const line=(label,p,cls='')=>`<tr class="${cls}"><td></td><th scope="row">${label}</th><td></td><td></td><td class="num">${uDrCr(p)}</td></tr>`;
 return `<div class="universal-finance-audit"><h3>${esc(r.account_name)} <span class="muted">${esc(r.account_code)}</span></h3>
 <p class="muted">${r.start_date||r.end_date?`${r.start_date?'From '+esc(dayText(r.start_date)):'Up'} ${r.end_date?'to '+esc(dayText(r.end_date)):'onwards'}`:'All dates'}</p>
 <div class="w-table-wrap"><table class="w-table acb-table"><thead><tr><th scope="col">Date</th><th scope="col">Entry</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th><th scope="col" class="num">Balance</th></tr></thead><tbody>
 ${line('Opening balance',r.opening_signed_debit_paise)}
 ${r.entries.map(x=>`<tr><td>${esc(dayText(x.posted_date_utc))}</td><td>${esc(uEventWords(x.source_event))} <span class="muted">journal ${Number(x.journal_id)}, <button type="button" class="cx-link" data-action="open-ticket" data-id="${Number(x.ticket_id)}">request #${Number(x.ticket_id)}</button></span></td><td class="num">${x.side==='debit'?uPaise(x.amount_paise):''}</td><td class="num">${x.side==='credit'?uPaise(x.amount_paise):''}</td><td class="num">${uDrCr(x.running_balance_paise)}</td></tr>`).join('')}</tbody>
 <tfoot><tr class="acb-total"><td></td><th scope="row">Closing balance</th><td class="num">${uPaise(r.debit_paise)}</td><td class="num">${uPaise(r.credit_paise)}</td><td class="num">${uDrCr(r.closing_signed_debit_paise)}</td></tr></tfoot></table></div>
 <p class="muted">Dr means the account holds money or value; Cr means it is owed or earned. This is the book balance, not a check against your bank statement.</p></div>`;
}
/* The screen fills itself: record types, saved views, formulas and notices load when it opens. Refresh reads them again. */
let uCatalog={session:null,busy:false,failed:false};
function uCatalogLoad(force=false){
 if(uCatalog.busy||(!force&&uCatalog.session===state.session))return;
 uCatalog={session:state.session,busy:true,failed:false};
 const keep=state.session, take=(path,set)=>api(path).then(set);
 Promise.allSettled([take('/api/universal/types',r=>{uTypes=r;}),take('/api/universal/relationship-types',r=>{uRelations=r;}),take('/api/universal/saved-views',r=>{uViews=r;}),
  take('/api/universal/workflow-notices',r=>{uNotifications=r.notices;}),take('/api/universal/calculations',r=>{uCalculations=r;}),take('/api/universal/documents',r=>{uDocuments=r;})]).then(done=>{
  if(keep!==state.session)return;
  uCatalog={session:keep,busy:false,failed:done[0].status==='rejected'};
  if(state.view==='universal')render();
 });
}
/* The choices for a field that points at a person, a project, a file or another record. */
let uChoices={};
async function uLoadChoices(type){
 const wanted=[...new Set((type?.ui_form?.fields||[]).filter(f=>f.primitive==='reference'&&f.target).map(f=>f.target))];
 await Promise.all(wanted.map(async t=>{uChoices[t]=await api('/api/graph/targets/'+encodeURIComponent(t)).catch(()=>[]);}));
}
/* Records are read in pages; the page says where it stands in the whole. */
const U_PAGE=30;
let uPage={total:0,offset:0,query:''};
function uPageHtml(){
 if(!uRecords.length)return '';
 const last=Math.min(uPage.offset+uRecords.length,uPage.total);
 return `<div class="row-actions"><span class="muted">${Number(uPage.offset)+1} to ${Number(last)} of ${Number(uPage.total)} records</span>`+
  (uPage.total>U_PAGE?` <button type="button" class="btn btn-secondary btn-sm" data-u="page" data-to="${Number(uPage.offset)-U_PAGE}"${uPage.offset?'':' disabled'}>Previous</button> <button type="button" class="btn btn-secondary btn-sm" data-u="page" data-to="${Number(uPage.offset)+U_PAGE}"${last<uPage.total?'':' disabled'}>Next</button>`:'')+'</div>';
}
function uRecordCard(r,sel){
 const id=Number(r.id),button=(u,words)=>`<button type="button" class="btn btn-secondary btn-sm" data-u="${u}" data-id="${id}">${words}</button>`;
 const values=(r.shown||[]).map(v=>`<div><strong>${esc(v.label)}:</strong> ${esc(v.type==='date'?dayText(v.text)||v.text:v.text)}</div>`).join('');
 return `<article class="newtype-card"><strong>${esc(r.label||'Record')}</strong> <span class="muted">#${id} · ${r.project?esc(r.project):'company-wide'}</span>${r.locked?' '+pill('Locked','warn'):''}<div class="universal-record-values">${values}</div>`+
  `<div class="row-actions">${r.can_change?button('edit-record','Edit')+' '+button('delete-record','Remove')+' '+button('merge-record','Merge with another')+' ':''}${r.can_change&&uRelations.some(q=>q.source_type===sel.key)?button('link-record','Link to something')+' ':''}${state.user?.role==='viewer'?'':button('copy-record','Copy')+' '}${button('comments','Comments, follow, private note'+(r.can_lock?' and lock':''))}</div>`+
  (r.why_not?`<p class="muted">${esc(r.why_not)}</p>`:uStepButtons(r))+`<div id="uTalk-${id}" data-type="${esc(r.type_key)}"></div></article>`;
}
function universalView(){
 uCatalogLoad();
 const tabs=uTypes.map(x=>`<button class="btn btn-secondary btn-sm" data-u="type" data-key="${esc(x.key)}">${esc(x.title)}</button>`).join(' ');
 const sel=uSelected;
 let body=sel?`<section class="panel"><div class="panel-head"><div><h2>${esc(sel.title)}</h2><p class="muted">${uEditing?`<strong>Editing “${esc(uEditing.label||'record')}” (#${Number(uEditing.id)}).</strong> It changes after approval.`:'Fill in the boxes to ask for a new record.'}</p>${isAdmin()?'<button class="btn btn-secondary btn-sm" data-u="extend-type">Ask to add optional fields</button>':''}</div></div><div class="panel-body"><form id="uRecordForm" class="universal-form"><label>Related project<select class="form-input" name="u-project"><option value="">No project</option>${(state.projects||[]).map(p=>`<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('')}</select></label>${uGroupFields(sel.ui_form.fields,f=>{
 const key=esc(f.key);const label=esc(f.label);const required=f.required?' required':'';
 if(f.primitive==='boolean')return `<label class="universal-field"><span>${label}</span><select class="form-input" name="u-${key}"><option value="">Unknown</option><option value="true">Yes</option><option value="false">No</option></select></label>`;
 if(f.primitive==='enum')return `<label class="universal-field"><span>${label}</span><select class="form-input" name="u-${key}"${required}><option value="">Select…</option>${f.options.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('')}</select></label>`;
 if(f.primitive==='reference'&&f.target)return `<label class="universal-field"><span>${label} ${f.required?'*':''}</span><select class="form-input" name="u-${key}" data-find${required}><option value="">Choose…</option>${(uChoices[f.target]||[]).map(o=>`<option value="${Number(o.id)}">${esc(o.label)}${o.detail?' · '+esc(o.detail):''}</option>`).join('')}</select></label>`;
 if(f.primitive==='quantity')return `<label class="universal-field"><span>${label} (exact quantity)</span><input class="form-input" inputmode="decimal" name="u-${key}" placeholder="e.g. 12.5000"${required}/><select class="form-input" name="u-unit-${key}">${f.units.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('')}</select></label>`;
 const typ=f.primitive==='date'?'date':f.primitive==='datetime'?'datetime-local':f.primitive==='integer'?'number': 'text';
 const hint=f.primitive==='money'?'Exact INR value, e.g. 1200.50':f.primitive==='decimal'?'Exact decimal value':'';
 return `<label class="universal-field"><span>${label} ${f.required?'*':''}</span><input class="form-input" type="${typ}" name="u-${key}" ${typ==='number'?'step="1"':''} placeholder="${hint}" ${required}></label>`;
 })}<button class="btn btn-primary" type="submit">${uEditing?'Send the changes for approval':'Send for approval'}</button>${uEditing?' <button class="btn btn-secondary" type="button" data-u="stop-editing">Cancel</button>':''}</form></div></section>
 <section class="panel"><div class="panel-head"><div><h3>Records</h3><p class="muted">Saved only after a change request is approved</p></div></div><div class="panel-body"><div class="universal-filter"><label>Field<select class="form-input" id="uFilterField"><option value="">All records</option>${sel.ui_form.fields.filter(f=>['text','date','integer','decimal','enum'].includes(f.primitive)).map(f=>`<option value="${esc(f.key)}">${esc(f.label)}</option>`).join('')}</select></label><label>Match<select id="uFilterOp" class="form-input"><option value="eq">Is exactly</option><option value="lte">On or before, or at most</option><option value="gte">On or after, or at least</option><option value="contains">Has the words</option></select></label><label>Value<input id="uFilterValue" class="form-input" placeholder="Filter value"></label><button class="btn btn-secondary" data-u="filter">Apply filter</button></div><div class="universal-records">${uRecords.length?uRecords.map(r=>uRecordCard(r,sel)).join(''):'<p class="muted">No records match.</p>'}</div>${uPageHtml()}<button class="btn btn-secondary" data-u="load-records">Refresh records</button> ${sel.ui_form.fields.some(f=>f.primitive==='enum')?'<button class="btn btn-secondary" data-u="stage-times">Time at each stage</button>':''} <div id="uStages"></div> ${isAdmin()?'<button class="btn btn-secondary" data-u="new-view">New saved view</button> <button class="btn btn-secondary" data-u="new-workflow">New reminder</button>':''}</div></section>`:'';
 return head('Custom record types','Your own kinds of record, with the boxes you choose. The owner approves every new kind.')+
 `<div class="universal-toolbar"><button class="btn btn-secondary" data-u="load-types">Refresh</button> ${isAdmin()?'<button class="btn btn-secondary" data-u="edit-rule">Who can change records</button>':''} ${isAdmin()?'<button class="btn btn-primary" data-u="new-type">New kind of record</button>':''}</div><div class="universal-tabs">${tabs||`<p>${uCatalog.busy?'Loading your kinds of record…':uCatalog.failed?'The kinds of record could not be loaded. Press Refresh.':'No kinds of record yet. Add the first one.'}</p>`}</div><p class="muted" id="uNotice" role="status">${esc(uNotice)}</p>${typeof uBuilderHtml==='function'?uBuilderHtml():''}${body}
 <section class="panel"><div class="panel-body"><h3>Saved views</h3>${uViews.length?'':`<p class="muted">${uCatalog.busy?'Loading…':'No saved views yet. Open a kind of record, filter it, and save the view.'}</p>`}
 ${uViews.map(v=>`<article class="newtype-card"><strong>${esc(v.title)}</strong> · ${esc(v.type_key)} <button class="btn btn-secondary btn-sm" data-u="run-view" data-key="${esc(v.key)}">Run</button> <a class="btn btn-secondary btn-sm" href="/api/universal/saved-views/${encodeURIComponent(v.key)}/export.csv">Export CSV</a></article>`).join('')}
 <h3>Formulas and document templates</h3><p class="muted">Work out a figure, or print a document, from your records. Issuing a document needs the owner’s approval. It never touches the books.</p>
 ${uCalculations.length||uDocuments.length||uCatalog.busy?'':'<p class="muted">None yet.</p>'}
 ${isAdmin()?'<button class="btn btn-secondary" data-u="new-calculation">Propose formula</button> <button class="btn btn-secondary" data-u="new-document">Describe new document type</button>':''}
 <div class="universal-filter"><label>Project for document preview<select id="uDocProject" class="form-input"><option value="">Select project</option>${(state.projects||[]).map(p=>`<option value="${Number(p.id)}" ${Number(p.id)===uDocProjectId?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label></div>
 ${uCalculations.map(c=>`<article class="newtype-card"><strong>${esc(c.title)}</strong> · ${esc(c.type_key)} · ${esc(c.key)} · change request #${Number(c.approval_ticket_id)}</article>`).join('')}
 ${uDocuments.map(d=>`<article class="newtype-card"><strong>${esc(d.title)}</strong> · ${esc(d.kind.replaceAll('_',' '))} · ${esc(d.type_key)} · Definition v${Number(d.version||1)} <button class="btn btn-secondary btn-sm" data-u="preview-document" data-key="${esc(d.key)}">Preview draft</button> <button class="btn btn-secondary btn-sm" data-u="view-document-html" data-key="${esc(d.key)}">Print view</button> <button class="btn btn-secondary btn-sm" data-u="download-document" data-key="${esc(d.key)}">Draft PDF</button> <button class="btn btn-secondary btn-sm" data-u="history-document" data-key="${esc(d.key)}">Revision history</button> ${isAdmin()?`<button class="btn btn-secondary btn-sm" data-u="revise-document" data-key="${esc(d.key)}">Revise template</button>`:''}</article>`).join('')}
 ${uDocPreview?`<article class="newtype-card universal-doc-preview"><p class="muted"><strong>UNAPPROVED DRAFT</strong> · ${esc(uDocPreview.title)} · Project #${Number(uDocPreview.project_id)}</p><div class="universal-doc-table"><table><thead><tr>${uDocPreview.columns.map(c=>`<th>${esc(c.replaceAll('_',' '))}</th>`).join('')}</tr></thead><tbody>${uDocPreview.rows.map(r=>`<tr>${r.cells.map(v=>`<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${uDocPreview.total!==null?`<p class="universal-doc-total">Calculated total: ${esc(uDocPreview.total)}</p>`:''}<p class="muted">Review all ${uDocPreview.source_records?.length||0} source records, relationships, figures and terms. This preview is not a posted financial document.</p>${uDocPreview.aggregates?.map(a=>`<div><strong>${esc(a.label)}</strong>: ${esc(a.value)}</div>`).join('')||''}${uDocPreview.sections?.map(a=>`<div class="universal-doc-section"><strong>${esc(a.title)}</strong><p>${esc(a.text)}</p></div>`).join('')||''}${isAdmin()?`<button class="btn btn-primary btn-sm" data-u="issue-document" data-key="${esc(uDocPreview.template_key)}">Propose issuing this reviewed snapshot</button>`:''}</article>`:''}
 ${uDocHistory.length?`<article class="newtype-card"><strong>Document issue / withdrawal history (append-only)</strong>${uDocHistory.map(h=>`<div class="universal-doc-history"><strong>Revision ${Number(h.revision)}</strong> · ${esc(h.state)} · Ticket #${Number(h.ticket_id)} · ${esc(h.template_key)} <a href="/api/universal/documents/issued/${Number(h.id)}.pdf" target="_blank" rel="noopener">Historical PDF</a> ${isAdmin()&&h===uDocHistory[0]&&h.state==='issued'?`<button class="btn btn-secondary btn-sm" data-u="withdraw-document" data-key="${esc(h.template_key)}" data-revision="${Number(h.revision)}">Propose withdrawal</button>`:''}<small>SHA256 ${esc(h.snapshot_hash)}</small></div>`).join('')}</article>`:''}
 <h3>Notices from your rules</h3>${uNotifications.length?'':'<p class="muted">No notices.</p>'}
 ${uNotifications.map(n=>`<article class="newtype-card"><strong>${esc(n.message)}</strong><br><span class="muted">${esc(n.type_title||'')}: ${esc(n.record||'')}${n.project?' · '+esc(n.project):''} · ${esc(time(n.created_at))}</span></article>`).join('')}</div></section>`;
}
let uFinanceReady=Promise.resolve();
/* The trial balance of the company on show. It opens the page, and comes back whenever a report or form on the right is closed. */
let uBooks={entity:0,report:null,claims:null,error:'',busy:false,at:0};
function uBooksCompany(){const list=uFinance||[];return list.find(c=>Number(c.id)===uBooks.entity)||list[0]||null;}
async function uBooksLoad(entity){
 if(uBooks.busy)return;
 uBooks={...(uBooks.entity===entity?uBooks:{report:null,claims:null}),entity,error:'',busy:true};
 const [report,claims]=await Promise.allSettled([api('/api/finance-ledger/trial-balance/'+entity),hasFinance()?api('/api/finance-ledger/staff-claims/'+entity):[]]);
 if(uBooks.entity!==entity){uBooks.busy=false;return;}
 uBooks={entity,report:report.status==='fulfilled'?report.value:null,claims:claims.status==='fulfilled'?claims.value:null,
  error:report.status==='rejected'?report.reason.message:'',busy:false,at:Date.now()};
 // Only the parts that show the books are filled in again: a form someone has opened on the right is left alone.
 const sum=document.getElementById('uBooksSum');if(sum)sum.innerHTML=uBooksSumHtml();
 const waiting=document.getElementById('uClaimsWaiting');if(waiting)waiting.textContent=uBooks.claims?.length?String(uBooks.claims.length):'';
 if(document.querySelector('#uLedgerOutput [data-books-home]'))uBooksHome();
}
function uBooksHome(){
 const output=document.getElementById('uLedgerOutput');
 if(output)output.innerHTML=uBooksHomeHtml();
 uBooksMark('trial');
}
function uBooksMark(action){
 document.querySelectorAll('.acb-index [data-u]').forEach(b=>{if(b.dataset.u===action)b.setAttribute('aria-current','true');else b.removeAttribute('aria-current');});
}
function uBooksHomeHtml(){
 if(uFinance===null)return `<div data-books-home>${uiLoading(5,'Loading companies…')}</div>`;
 const waiting=!uFinance.length&&companySetupWaiting();
 if(waiting)return `<div data-books-home class="acb-start">${companySetupWaitingHtml(waiting)}</div>`;
 if(!uFinance.length)return `<div data-books-home class="acb-start"><h3>Set up your company first</h3><p>Add the company and its bank account. Bills, payments and reports open up once the setup is approved.</p>${isAdmin()?'<button type="button" class="btn btn-primary" data-u="setup-finance">Set up company and bank</button>':'<p class="muted">Ask the owner to do this.</p>'}</div>`;
 if(uBooks.error)return `<div data-books-home><p role="alert">The books could not be opened: ${esc(uBooks.error)}</p><p>Choose Trial balance to try again.</p></div>`;
 return `<div data-books-home>${uBooks.report?uTrialBalanceHtml(uBooks.report):uiLoading(5,'Opening the books…')}</div>`;
}
function uBooksSumHtml(){
 const r=uBooks.report;if(!r)return '';
 const debit=Number(r.total_debit_paise),credit=Number(r.total_credit_paise),even=r.balanced!==false&&debit===credit;
 return uiSum([{label:'Debits',value:uPaise(debit),ruled:true},{label:'Credits',value:uPaise(credit)}],[even?'=':'≠'],{open:!even,label:'Do the books balance?',
  note:!debit&&!credit?'Nothing posted yet':even?'The books balance':`Out by ${uPaise(Math.abs(debit-credit))}`});
}
function ledgerView(){
 if(uFinance===null&&!uFinanceLoading){
  uFinanceLoading=true;
  uFinanceReady=api('/api/finance-ledger/entities').then(r=>{uFinance=r;uFinanceLoading=false;render();}).catch(err=>{uFinance=[];uFinanceLoading=false;notify(err.message,true);render();});
 }
 const c=uBooksCompany(),id=Number(c?.id||0);
 if(id&&(uBooks.entity!==id||Date.now()-uBooks.at>5000)&&!uBooks.busy)setTimeout(()=>{if(state.view==='ledger')uBooksLoad(id);},0);
 const company=c?(uFinance.length>1?`<label class="acb-company"><span class="sr-only">Company</span><select class="form-input" id="uBooksCompany">${uFinance.map(x=>`<option value="${Number(x.id)}"${x===c?' selected':''}>${esc(x.name)}</option>`).join('')}</select></label>`:`<h2 class="acb-company">${esc(c.name)}</h2>`):'';
 return head('Accounting and setup','The books hold approved entries only. Anything you start here waits for approval first.')+
 `<section class="panel acb" id="uFinanceContent">${c?`<header class="acb-head">${company}<div id="uBooksSum">${uBooksSumHtml()}</div></header>`:''}<div class="acb-body">
  <nav class="acb-index" aria-label="Accounting">
  ${c?`<div class="acb-group"><div class="acb-group-name" role="heading" aria-level="2">See the books</div>
   <button type="button" data-u="trial" data-entity="${id}" aria-current="true">Trial balance</button><button type="button" data-u="general-ledger" data-entity="${id}">General ledger</button><button type="button" data-u="journals" data-entity="${id}">Journal register</button>
   <details class="account-more"><summary>More reports</summary><button type="button" data-u="advances" data-entity="${id}">Supplier advances</button><button type="button" data-u="reversals" data-entity="${id}">Reversals</button><button type="button" data-u="periods" data-entity="${id}">Closed periods</button><button type="button" data-u="finance-expense-categories" data-entity="${id}">Expense categories</button><button type="button" data-u="integrity" data-entity="${id}">Check the books add up</button><button type="button" data-u="load-companies">Reload companies</button></details></div>
  <div class="acb-group"><div class="acb-group-name" role="heading" aria-level="2">Pay</div>
   <button type="button" data-u="finance-pay-vendor" data-entity="${id}">Pay a supplier</button>${hasFinance()?`<button type="button" data-u="staff-claims" data-entity="${id}">Pay back staff <span class="acb-waiting" id="uClaimsWaiting">${uBooks.claims?.length||''}</span></button>`:''}
   <details class="account-more"><summary>Advances and cash</summary><button type="button" data-u="finance-pay-advance" data-entity="${id}">Pay a supplier advance</button>${isAdmin()?`<button type="button" data-u="finance-allocate-advance">Apply a supplier advance to a bill</button><button type="button" data-u="finance-enable-cash" data-entity="${id}">Set up Cash in Hand</button><button type="button" data-u="finance-petty-cash-setup" data-entity="${id}">Assign petty cash</button><button type="button" data-u="finance-reverse-petty-cash">Reverse a petty cash top-up</button>`:''}</details></div>`:''}
  ${isAdmin()&&c?`<div class="acb-group"><div class="acb-group-name" role="heading" aria-level="2">Record</div>
   <button type="button" data-u="finance-bill">New supplier bill</button><button type="button" data-u="finance-statement">Import bank statement</button><button type="button" data-u="finance-reconcile">Match bank lines</button>
   <details class="account-more"><summary>Purchases and stock</summary><button type="button" data-u="finance-po">New purchase order</button><button type="button" data-u="finance-grn">Record goods receipt</button><button type="button" data-u="finance-inventory-bill">Post bill for received goods</button><button type="button" data-u="finance-issue">Issue project material</button></details></div>`:''}
  ${isAdmin()?`<div class="acb-group"><div class="acb-group-name" role="heading" aria-level="2">Set up and correct</div>
   <details class="account-more"${c||uFinance===null?'':' open'}><summary>One-time company setup</summary><button type="button" data-u="setup-finance">Set up company &amp; bank</button>${c?`<button type="button" data-u="finance-enable-advances">Enable supplier advances</button><button type="button" data-u="finance-enable-inventory">Turn on stock tracking</button>`:''}</details>
   ${c?`<details class="account-more"><summary>Undo or close</summary><button type="button" data-u="finance-reverse-payment">Reverse payment</button><button type="button" data-u="finance-reverse-advance-allocation">Undo applied advance</button><button type="button" data-u="finance-reverse-bill">Reverse bill</button><button type="button" data-u="finance-close-period">Close accounting period</button></details>`:''}</div>`:''}
  </nav><div id="uLedgerOutput" class="universal-report acb-page">${uBooksHomeHtml()}</div></div></section>`;
}
function staffReimbursementPanel(){
 return `<h3>Pay back staff</h3><p class="muted">Approved expenses that someone paid from their own pocket.</p><div id="uStaffClaims">${uiLoading(3,'Loading claims…')}</div>`;
}
/* One tap to move a record to another status. It still goes for approval, like any change. */
function uStepButtons(r){
 const f=(uSelected?.ui_form?.fields||[]).find(x=>x.primitive==='enum'&&/status|stage/i.test(x.key));
 if(!f)return '';
 return `<div class="g-actions">${(f.options||[]).filter(o=>o!==r.values?.[f.key]).map(o=>`<button type="button" class="btn btn-secondary btn-sm" data-u="step-record" data-id="${Number(r.id)}" data-field="${esc(f.key)}" data-value="${esc(o)}">Move to ${esc(o)}</button>`).join('')}</div>`;
}
/* A stored time as the time box needs it: this device's clock, without a zone. */
function uLocalTime(stored){
 const d=new Date(stored);if(Number.isNaN(d.getTime()))return '';
 return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19);
}
/* Put one record's values into the record form. */
function uFillForm(values,projectId){
 const form=document.getElementById('uRecordForm');form.elements['u-project'].value=projectId||'';
 for(const f of uSelected.ui_form.fields){
  const input=form.elements['u-'+f.key];const v=values[f.key];if(!input||v===undefined||v===null)continue;
  if(f.primitive==='reference'&&f.target&&![...input.options].some(o=>o.value===String(v)))input.add(new Option('The one chosen now',String(v)));
  input.value=f.primitive==='money'?v.amount:f.primitive==='quantity'?v.value:f.primitive==='datetime'?uLocalTime(v):String(v);
  if(f.primitive==='quantity')form.elements['u-unit-'+f.key].value=v.unit;
 }
}
/* The record being kept, with its empty fields filled from the other one. Nothing is overwritten. */
const uDays=n=>Number(n)<0.1?'under a day':`${Number(n)} day${Number(n)===1?'':'s'}`;
function uMergedValues(keep,other){
 const out={...keep};
 for(const [k,v] of Object.entries(other))if(out[k]===undefined||out[k]===null||out[k]==='')out[k]=v;
 return out;
}

/* What belongs to one record beside its boxes: comments, follow, lock and a private note. The record's own page and the list
   here both show it; the box it stands in says which kind of record it is. */
const uTalkKey=id=>document.getElementById('uTalk-'+id)?.dataset.type||uSelected?.key||'';
async function uShowComments(id){
 const box=document.getElementById('uTalk-'+id);if(!box)return;
 const key=encodeURIComponent(uTalkKey(id)),typed=document.getElementById('uSay-'+id)?.value||'';
 const [r,mine]=await Promise.all([api(`/api/universal/records/${key}/${id}/comments`),api(`/api/universal/records/${key}/${id}/my-note`)]);
 const people=(r.people||[]).map(p=>`<option value="${esc(p.username)}">${esc(p.name)}</option>`).join('');
 box.innerHTML=`<label class="field" for="uNote-${id}"><span>My private note (only you see it in StudioOS)</span><textarea class="form-input" id="uNote-${id}" maxlength="2000">${esc(mine.body)}</textarea></label><button type="button" class="btn btn-secondary btn-sm" data-u="save-note" data-id="${id}">Save my note</button>`+(r.locked?'<p><strong>Locked.</strong> It cannot be changed or removed.</p>':'')+(r.can_lock?`<button type="button" class="btn btn-secondary btn-sm" data-u="lock" data-id="${id}" data-on="${r.locked?'':'1'}">${r.locked?'Unlock':'Lock record'}</button> `:'')+`<button type="button" class="btn btn-secondary btn-sm" data-u="follow" data-id="${id}" data-on="${r.following?'':'1'}">${r.following?'Stop following':'Follow this record'}</button>`+(r.comments.map(c=>`<p><strong>${esc(c.by)}</strong> <small class="muted">${esc(time(c.at))}</small><br>${esc(c.body)}</p>`).join('')||'<p class="muted">No comments yet.</p>')+
  (r.can_add?`<label class="field" for="uSay-${id}"><span>Add a comment</span><textarea class="form-input" id="uSay-${id}" maxlength="2000">${esc(typed)}</textarea></label>${people?`<label class="field" for="uTell-${id}"><span>Tell someone about it</span><select class="form-input" id="uTell-${id}" data-u-tell="${id}"><option value="">Choose a person…</option>${people}</select></label>`:''}<button type="button" class="btn btn-primary btn-sm" data-u="add-comment" data-id="${id}">Save comment</button>`:'');
}
document.addEventListener('change',e=>{
 if(e.target.id!=='uBooksCompany')return;
 uBooks={entity:Number(e.target.value),report:null,claims:null,error:'',busy:false,at:0};render();
});
// The list on the left shows which page is open on the right.
document.addEventListener('click',e=>{
 const b=e.target.closest('.acb-index [data-u]');
 if(b&&U_BOOK_PAGES.has(b.dataset.u))uBooksMark(b.dataset.u);
},true);
const U_BOOK_PAGES=new Set(['trial','general-ledger','journals','advances','reversals','periods','finance-expense-categories','integrity','finance-pay-vendor','staff-claims','finance-pay-advance','finance-allocate-advance','finance-petty-cash-setup','finance-bill','setup-finance','finance-enable-advances','finance-reverse-payment','finance-reverse-advance-allocation','finance-reverse-bill','finance-close-period']);
async function showVendorPayment(entity, output=document.getElementById('uLedgerOutput')) {
 if (!output) return;
 const request = String(Number(output.dataset.vendorPaymentRequest || 0) + 1);
 output.dataset.vendorPaymentRequest = request;
 const [payables, options] = await Promise.all([
  api('/api/finance-ledger/payables/'+entity), api('/api/finance-ledger/entry-form/'+entity),
 ]);
 if (!output.isConnected || output.dataset.vendorPaymentRequest !== request) return;
 const bills = [
  ...payables.bills.map(bill=>({...bill, kind:'finance_payment'})),
  ...(payables.direct_bills||[]).map(bill=>({...bill, kind:'finance_direct_bill_payment'})),
 ];
 const sources = options.recipes.find(recipe=>recipe.key==='expense')?.paid_through || [];
 const available = bills.filter(bill=>bill.available_payment_paise > 0);
 if (!available.length) {
  output.textContent = bills.some(bill=>bill.pending_payment_paise > 0)
   ? 'Payments for the outstanding bills are already awaiting approval.' : 'This company has no supplier bills to pay.';
  return;
 }
 if (!sources.length) { output.textContent='Set up a paying account before recording a payment.'; return; }
 output.innerHTML = `<form id="uVendorPayForm" class="fc-page pay-card" data-key="${formRequestKey()}"><div class="fc">
  <label class="sr-only" for="supplier-payment-amount">Amount (₹)</label><div class="fc-name fc-amount"><span class="fc-rupee" aria-hidden="true">₹</span>
   <input class="form-input fc-title" id="supplier-payment-amount" name="amount" inputmode="decimal" autocomplete="off" placeholder="0.00" aria-describedby="supplier-payment-amount-echo" required><span class="req-star" aria-hidden="true">*</span></div>
  <small id="supplier-payment-amount-echo" class="muted amount-echo" data-amount-for="amount" aria-live="polite"></small>
  <div class="fc-chips">
  ${fieldChip({id:'supplier-payment-bill', label:'Bill', icon:'books', control:`<select class="form-input" id="supplier-payment-bill" name="balance" required>${available.map(bill=>
   `<option value="${bill.kind}:${Number(bill.bill_id)}" data-available="${Number(bill.available_payment_paise)}">${esc(bill.invoice_number+' · '+uPaise(bill.available_payment_paise)+' available')}</option>`
  ).join('')}</select>`})}
  ${fieldChip({id:'supplier-payment-account', label:'Paid through', icon:'payment', control:`<select class="form-input" id="supplier-payment-account" name="paid_through_id" required><option value="">Choose an account</option>${
   sources.map(account=>`<option value="${Number(account.id)}">${esc(account.name)}</option>`).join('')}</select>`})}
  ${fieldChip({id:'supplier-payment-date', label:'Payment date', icon:'calendar', kind:'date', control:`<input class="form-input" id="supplier-payment-date" type="date" name="payment_date" value="${esc(options.today)}" required>`})}
  ${fieldChip({id:'supplier-payment-ref', label:'Payment reference', icon:'scope', kind:'text', control:'<input class="form-input" id="supplier-payment-ref" name="payment_reference" maxlength="120" placeholder="Reference / UTR no." required>'})}
  </div></div>
  <button class="btn btn-primary" type="submit">Send payment for approval</button>
 </form>`;
 fcMount(output);
}
async function showSupplierAdvance(entity){
 const output=document.getElementById('uLedgerOutput');
 const options=await api('/api/finance-ledger/entry-form/'+entity);
 if(!output?.isConnected)return;
 const expense=options.recipes.find(recipe=>recipe.key==='expense');
 const projects=state.projects||[];
 if(!expense?.parties.length||!expense.paid_through.length||!projects.length){
  output.textContent='Set up a supplier, project and paying account before recording an advance.';return;
 }
 const optionsFor=rows=>rows.map(row=>`<option value="${Number(row.id)}">${esc(row.name)}</option>`).join('');
 output.innerHTML=`<form id="uSupplierAdvanceForm" class="form-grid" data-entity="${entity}" data-key="${formRequestKey()}">
  <label>Supplier<select class="form-input" name="supplier_id" required><option value="">Choose a supplier</option>${optionsFor(expense.parties)}</select></label>
  <label>Project<select class="form-input" name="project_id" required><option value="">Choose a project</option>${optionsFor(projects)}</select></label>
  <label>Paid through<select class="form-input" name="paid_through_id" required><option value="">Choose an account</option>${optionsFor(expense.paid_through)}</select></label>
  ${moneyAmountField('supplier-advance', 'Amount (₹)')}
  <label>Payment date<input class="form-input" type="date" name="payment_date" value="${esc(options.today)}" required></label>
  <label>Payment reference<input class="form-input" name="payment_reference" maxlength="120" required></label>
  <button class="btn btn-primary" type="submit">Send advance for approval</button>
 </form>`;
}
document.addEventListener('submit',async e=>{
 const form=e.target;
 if(form.id!=='uSupplierAdvanceForm')return;
 e.preventDefault();
 const button=form.querySelector('button[type="submit"]');
 if(button.disabled)return;
 const fields=form.elements,amount=rupeesToPaise(fields.amount.value);
 if(amount===null||amount<=0){notify('Enter the amount paid in rupees.',true);return;}
 button.disabled=true;
 try{
  const result=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_advance',evidence:'Supplier advance entered in Books',
   data:{entity_id:Number(form.dataset.entity),supplier_id:Number(fields.supplier_id.value),
    project_id:Number(fields.project_id.value),paid_through_id:Number(fields.paid_through_id.value),
    amount_paise:amount,payment_date:fields.payment_date.value,payment_reference:fields.payment_reference.value.trim(),
    idempotency_key:form.dataset.key},
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Advance change request #'+result.ticket_id+' is ready for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{button.disabled=false;}
});
/* M31: a purchase order can name the BOQ items it buys, so the BOQ's ordered quantity and balance move with it.
   With lines the amount is their total; without any the form works as before. The server applies the same BOQ rules. */
/* The lines of an order: an item from the project's BOQ, from the firm's item list, or typed. A BOQ item is linked, so its
   balance moves with the order. The amount is the lines added up; with no line, a total can be typed. */
function purchaseOrderLines(form, firmItems, kept, units) {
 const list = form.querySelector('[data-po-lines]'), note = form.querySelector('[data-po-boq-note]'), choices = form.querySelector('#poItemChoices');
 const amount = form.elements.amount;
 const key = text => String(text || '').trim().toLowerCase();
 const boqName = item => `${item.item_code} · ${item.description}`;
 let boq = [], request = null;
 const rows = () => [...list.children];
 const read = row => ({item: row.querySelector('[data-po-item]').value.trim(), qty: row.querySelector('[data-po-qty]').value.trim(), unit: row.querySelector('[data-po-unit]').value, rate: row.querySelector('[data-po-rate]').value.trim()});
 const quantity = text => /^\d{1,9}(\.\d{1,3})?$/.test(text) ? Number(text) : 0;      // 10, 12.5 or 12.375
 const lineTotal = (qty, rate) => Math.round(Math.round(qty * 1000) * rate / 1000);
 const filled = row => { const r = read(row); return Boolean(r.item || r.rate); };
 const linked = row => boq.find(item => key(boqName(item)) === key(read(row).item));
 function update() {
  let total = 0;
  rows().forEach((row, index) => {
   const r = read(row), qty = quantity(r.qty), rate = rupeesToPaise(r.rate), item = linked(row);
   const line = qty > 0 && rate > 0 ? lineTotal(qty, rate) : 0;
   const left = item ? Math.max(0, item.planned_qty - item.ordered_qty) : 0;
   row.querySelector('[data-po-balance]').textContent = [line ? 'Line total ' + inr(line / 100) : '',
    item ? `${item.ordered_qty} ordered of ${item.planned_qty} ${item.unit} planned, ${left} left` + (qty > left ? '. This order is more than what is left.' : '') : ''].filter(Boolean).join(' · ');
   row.querySelector('[data-po-remove]').hidden = rows().length < 2;
   row.querySelector('[data-po-name]').textContent = 'Item ' + (index + 1);
   total += line;
  });
  if (rows().some(filled)) { amount.readOnly = true; amount.value = total ? (total / 100).toFixed(2) : ''; }
  else if (amount.readOnly) { amount.readOnly = false; amount.value = ''; }
 }
 function add(focus, kept) {
  const row = document.createElement('div');
  row.className = 'form-grid po-line';
  row.innerHTML = '<label class="field po-line-item"><span data-po-name>Item</span><input class="form-input" data-po-item list="poItemChoices" maxlength="120" autocomplete="off" placeholder="Type it, or pick from the list"></label>' +
    '<label class="field"><span>Quantity</span><input class="form-input" data-po-qty inputmode="decimal" autocomplete="off" value="1"></label>' +
    '<label class="field"><span>Unit</span><select class="form-input" data-po-unit><option value="">None</option>' + (units || []).map(u => `<option>${esc(u)}</option>`).join('') + '</select></label>' +
    '<label class="field"><span>Rate each (₹)</span><input class="form-input" data-po-rate inputmode="decimal"></label>' +
    '<div class="row-actions"><button class="btn btn-secondary btn-sm" type="button" data-po-remove>Remove</button></div><p class="muted span-all" data-po-balance role="status"></p>';
  list.appendChild(row);
  if (kept) for (const key of ['item', 'qty', 'unit', 'rate']) row.querySelector(`[data-po-${key}]`).value = kept[key] ?? '';
  row.querySelector('[data-po-item]').addEventListener('change', () => {
   const rate = row.querySelector('[data-po-rate]'), item = linked(row);
   if (item?.rate_paise && !rate.value) rate.value = (item.rate_paise / 100).toFixed(2);
   const unit = row.querySelector('[data-po-unit]'), known = item?.unit || (firmItems || []).find(x => key(x.name) === key(read(row).item))?.unit;
   if (known && !unit.value) unit.value = known;
   update();
  });
  row.addEventListener('input', update);
  row.querySelector('[data-po-remove]').addEventListener('click', () => { row.remove(); update(); });
  update();
  if (focus) row.querySelector('[data-po-item]').focus();
 }
 function offer() {
  choices.innerHTML = boq.map(item => `<option value="${esc(boqName(item))}">From the BOQ</option>`).join('') +
    (firmItems || []).map(item => `<option value="${esc(item.name)}">Item list</option>`).join('');
 }
 form.querySelector('[data-po-add]').addEventListener('click', () => add(true));
 offer();
 (kept?.length ? kept : [null]).forEach(row => add(false, row));
 return {
  typed: () => rows().map(read),
  async load(projectId) {
   const mine = request = {};
   boq = []; offer(); update(); note.textContent = '';
   if (!projectId) return;
   let found = [], failed = false;
   try { found = (await api('/api/work-mgmt/boq?project_id=' + Number(projectId))).boq || []; }
   catch (_) { failed = true; }
   if (request !== mine || !form.isConnected) return;   // another project was chosen meanwhile
   boq = found; offer(); update();
   note.textContent = failed ? 'The BOQ could not be loaded. Choose the project again to link BOQ items.'
     : boq.length ? 'Pick an item from this project’s BOQ and its balance moves with the order.' : '';
  },
  lines() {
   const wanted = rows().filter(filled), seen = wanted.map(row => key(linked(row)?.description));
   return wanted.map(row => {
    const r = read(row), item = linked(row), qty = quantity(r.qty), rate = rupeesToPaise(r.rate), unit = r.unit ? {unit: r.unit} : {};
    if (!r.item || !qty || !rate || rate <= 0) throw new Error('For each item, enter its name, a quantity such as 10 or 12.5, and a rate.');
    if (!item) return {item: r.item, qty, unit_rate_paise: rate, ...unit};
    // Two BOQ items can read the same; the code then keeps their lines apart.
    const name = seen.filter(d => d === key(item.description)).length > 1 ? `${item.item_code} ${item.description}` : item.description;
    return {item: name.slice(0, 120), qty, unit_rate_paise: rate, boq_item_id: item.id, ...unit};
   });
  },
 };
}
/* An order somebody left half-way, to add its supplier for example. It comes back when the form is opened again, until it is sent. */
let poKept = null;      // {who, fields, lines}
const poKeptNow = () => poKept?.who === state.session ? poKept : null;
async function openPurchaseOrder(chosen = {}) {
 openSenseDrawer(chosen.replaces ? 'Change order ' + chosen.was : 'New purchase order', chosen.replaces ? 'This makes a new order with its own number. When it is approved, order ' + chosen.was + ' is cancelled.' : 'What you are buying, from whom, and where it should go.', '<div class="loading">Loading the order form…</div>', '', 'order');
 try {
  const options = await api('/api/books/bill-options');
  if (!SENSE_DRAWER.open || SENSE_DRAWER.kind !== 'order') return;
  purchaseOrderForm(document.getElementById('senseDrawerBody'), options, chosen);
 } catch (error) { notify(error.message, true); if (SENSE_DRAWER.kind === 'order') closeSenseDrawer(); }
}
function purchaseOrderForm(output, options, chosen = {}) {
 const choices = options.projects.filter(project => project.company_id);
 if (!choices.length || !options.vendors.length) {
  output.innerHTML = '<p class="muted">' + (!options.companies.length ? companyFirst() : !choices.length ? 'Give a project a company first. An order belongs to the project’s company.'
    : 'Add a supplier first. An order is always to a supplier.') + '</p>' + (options.companies.length && choices.length ? '<button type="button" class="btn btn-secondary" data-sense-new="vendor">Add a supplier</button>' : '');
  return;
 }
 const picker = (name, label, rows, value) => '<label class="field"><span>'+label+'</span><select class="form-input" name="'+name+
   '" required><option value="">Choose…</option>'+rows.map(row=>'<option value="'+Number(row.id)+'"'+(Number(row.id)===Number(value)?' selected':'')+'>'+esc(row.name)+'</option>').join('')+'</select></label>';
 output.innerHTML = '<form id="uPurchaseOrderForm" class="form-grid"><fieldset class="form-section"><legend>Project and supplier</legend><div class="form-section-body">'+
   picker('project_id','Project',choices,chosen.project_id || state.scope?.project_id)+'<label class="field"><span>Company · From the project</span><input class="form-input" name="company" readonly></label>'+
   picker('supplier_id','Supplier',options.vendors,chosen.supplier_id)+'</div></fieldset><fieldset class="form-section"><legend>Order details</legend><div class="form-section-body"><label class="field"><span>Order number</span><input class="form-input" name="po_number" required maxlength="120" value="'+esc(options.next_order_number||'')+'"></label>'+
   '<label class="field"><span>Order date</span><input class="form-input" type="date" name="order_date" required max="9999-12-31" value="'+esc(options.today||'')+'"></label>'+
   '<label class="field"><span>Deliver by (optional)</span><input class="form-input" type="date" name="delivery_date" max="9999-12-31"></label>'+
   '<label class="field span-all"><span>Deliver to (optional)</span><input class="form-input" name="delivery_place" maxlength="250" placeholder="Site address, or the studio"></label></div></fieldset>'+
   '<fieldset class="form-section"><legend>Items</legend><div class="form-section-body"><datalist id="poItemChoices"></datalist><p class="muted span-all" data-po-boq-note role="status"></p><div class="form-grid span-all" data-po-lines></div>'+
   '<div class="row-actions span-all"><button class="btn btn-secondary btn-sm" type="button" data-po-add>+ Add an item</button></div>'+
   '<label class="field"><span>Order total (₹)</span><input class="form-input" name="amount" inputmode="decimal" required></label>'+
   '<label class="field span-all"><span>Note to the supplier (optional)</span><textarea class="form-input" name="note" rows="2" maxlength="500"></textarea></label></div></fieldset>'+
   '<div class="notice warn span-all" data-po-refused role="status" hidden></div><div class="row-actions form-actions"><button class="btn btn-primary" type="submit">Send for approval</button></div></form>';
 const form = output.querySelector('#uPurchaseOrderForm');
 const project = () => choices.find(row => row.id === Number(form.elements.project_id.value));
 const kept = chosen.replaces ? null : poKeptNow();      // changing an order starts from that order, not from a half-typed one
 if (kept) for (const [name, value] of Object.entries(kept.fields)) if (form.elements[name] && !(name in chosen && chosen[name])) form.elements[name].value = value;
 const items = purchaseOrderLines(form, options.items, chosen.lines || kept?.lines, options.units);
 if (chosen.replaces) {
  for (const name of ['order_date', 'delivery_date', 'delivery_place', 'note']) if (chosen[name]) form.elements[name].value = chosen[name];
  if (!chosen.lines?.length) form.elements.amount.value = (Number(chosen.amount_paise) / 100).toFixed(2);
 }
 const keep = () => { if (chosen.replaces) return; poKept = {who: state.session, lines: items.typed(), fields: Object.fromEntries(['project_id', 'supplier_id', 'po_number', 'order_date', 'delivery_date', 'delivery_place', 'note'].map(name => [name, form.elements[name].value]))}; };
 form.addEventListener('input', keep);
 form.addEventListener('change', keep);
 const forProject = () => {
  const company = options.companies.find(row => row.id === project()?.company_id);
  form.elements.company.value = company?.name || '';
  // A company that enters purchases in the chat refuses orders. Say so before the form is filled in, not after.
  const why = company?.bills_refused || '', box = form.querySelector('[data-po-refused]');
  box.hidden = !why;
  box.textContent = why;
  form.querySelector('button[type="submit"]').disabled = Boolean(why);
  return items.load(project()?.id);
 };
 form.elements.project_id.addEventListener('change', forProject);
 if (project()) forProject();
 form.addEventListener('submit', async event => {
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  if (button.disabled) return;
  const selected = project(), said = name => form.elements[name].value.trim();
  let lines, amount;
  try { lines = items.lines(); amount = rupeesToPaise(form.elements.amount.value); }
  catch (error) { notify(error.message,true); return; }
  if (!selected || !amount || amount <= 0) { notify('Choose a project, and add an item or enter the order total.',true); return; }
  if (said('delivery_date') && said('delivery_date') < said('order_date')) { notify('Deliver by cannot be before the order date.',true); return; }
  button.disabled = true;
  try {
   const extra = Object.fromEntries(['order_date','delivery_date','delivery_place','note'].filter(said).map(name => [name, said(name)]));
   const sent = await api('/api/finance-ledger/proposals', {method:'POST', body:JSON.stringify({
    kind:'finance_po', evidence:'Purchase order entered for the selected project',
    data:{project_id:selected.id, entity_id:selected.company_id, supplier_id:Number(form.elements.supplier_id.value),
          po_number:said('po_number'), amount_paise:amount, ...(lines.length ? {lines} : {}), ...extra, ...(chosen.replaces ? {replaces_po_id: Number(chosen.replaces)} : {})},
   })});
   delete form.dataset.edited;   // sent: closing the panel must not ask about it
   poKept = null;
   if (SENSE_DRAWER.kind === 'order') closeSenseDrawer();
   await refresh();
   await senseOfferImmediateReview(sent.ticket_id, 'Purchase order ' + said('po_number') + ' sent for approval');
  } catch (error) { notify(error.message,true); }
  finally { button.disabled = false; }
 });
 form.querySelector(project() ? '[name="supplier_id"]' : '[name="project_id"]').focus();
}
function showPettyCashSetup(entity){
 const output=document.getElementById('uLedgerOutput');
 const company=uFinance?.find(c=>Number(c.id)===entity);
 if(!company)return;
 const staff=(state.users||[]).filter(user=>user.active&&user.role!=='viewer');
 if(!staff.length){output.textContent='Add an active staff member first.';return;}
 output.innerHTML=`<form id="uPettyCashSetupForm" class="form-grid" data-entity="${entity}">
  <label>Who will hold petty cash for ${esc(company.name)}?<select class="form-input" name="user_id" required>
   <option value="">Choose a staff member</option>
   ${staff.map(user=>`<option value="${Number(user.id)}">${esc(user.display_name||user.username)}</option>`).join('')}
  </select></label>
  <button class="btn btn-primary" type="submit">Send account setup for approval</button>
 </form>`;
}
async function showExpenseCategorySetup(entity){
 const output=document.getElementById('uLedgerOutput');
 const company=uFinance?.find(c=>Number(c.id)===entity);
 if(!company)return;
 const options=await api('/api/finance-ledger/entry-form/'+entity);
 if(!output?.isConnected)return;
 const expense=options.recipes.find(recipe=>recipe.key==='expense');
 const names=new Map(expense.items.map(account=>[account.id,account.name]));
 const rows=expense.categories.map(category=>[category.name,names.get(category.expense_account_id)||'']);
 output.innerHTML=`${rows.length?uLedgerTable('Approved categories',['Expense category','Default account'],rows):''}
  <form id="uExpenseCategoryForm" class="form-grid" data-entity="${entity}">
   <p>Choose a default expense account for ${esc(company.name)}. Use the same category name to change its default.</p>
   <label>Category name<input class="form-input" name="name" minlength="2" maxlength="120" required></label>
   <label>Default expense account<select class="form-input" name="expense_account_id" required>
    <option value="">Choose an account</option>${expense.items.map(account=>`<option value="${Number(account.id)}">${esc(account.name)}</option>`).join('')}
   </select></label>
   <button class="btn btn-primary" type="submit">Send category for approval</button>
  </form>
  ${rows.length&&isAdmin()?`<form id="uExpenseCategoryRetireForm" class="form-grid" data-entity="${entity}">
   <p>Retire a category you no longer want people to choose. Old expenses keep it; new ones cannot use it. You can add the same name again later.</p>
   <label>Category to retire<select class="form-input" name="name" required>
    <option value="">Choose a category</option>${expense.categories.map(category=>`<option value="${esc(category.name)}">${esc(category.name)}</option>`).join('')}
   </select></label>
   <button class="btn btn-secondary" type="submit">Send retirement for approval</button>
  </form>`:''}`;
}
document.addEventListener('submit',async e=>{
 const form=e.target;
 if(form.id!=='uExpenseCategoryForm')return;
 e.preventDefault();
 const button=form.querySelector('button[type="submit"]');
 if(button.disabled)return;
 button.disabled=true;
 try{
  const result=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_expense_category',evidence:'Default expense account selected in Books',
   data:{entity_id:Number(form.dataset.entity),name:form.elements.name.value.trim(),
    expense_account_id:Number(form.elements.expense_account_id.value)},
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Category change request #'+result.ticket_id+' is ready for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{button.disabled=false;}
});
document.addEventListener('submit',async e=>{
 const form=e.target;
 if(form.id!=='uExpenseCategoryRetireForm')return;
 e.preventDefault();
 const button=form.querySelector('button[type="submit"]');
 if(button.disabled)return;
 button.disabled=true;
 try{
  const result=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_expense_category_retire',evidence:'Expense category retired in Books',
   data:{entity_id:Number(form.dataset.entity),name:form.elements.name.value.trim()},
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Retirement change request #'+result.ticket_id+' is ready for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{button.disabled=false;}
});
document.addEventListener('submit',async e=>{
 const form=e.target;
 if(form.id!=='uPettyCashSetupForm')return;
 e.preventDefault();
 const button=form.querySelector('button[type="submit"]');
 if(button.disabled)return;
 button.disabled=true;
 try{
  const result=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_open_petty_cash',evidence:'Petty cash custodian selected in Books',
   data:{entity_id:Number(form.dataset.entity),user_id:Number(form.elements.user_id.value)},
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Account setup change request #'+result.ticket_id+' is ready for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{button.disabled=false;}
});
document.addEventListener('submit',async e=>{
 const form=e.target;
 if (form.id !== 'uVendorPayForm') return;
 e.preventDefault();
 const button = form.querySelector('button[type="submit"]');
 if (button.disabled) return;
 const fields = form.elements;
 const amount = rupeesToPaise(fields.amount.value);
 if (amount === null || amount <= 0) { notify('Enter the amount paid in rupees.',true); return; }
 if (amount > Number(fields.balance.selectedOptions[0]?.dataset.available)) { notify('Enter a payment up to the available amount for this bill.',true); return; }
 const [kind, billId] = fields.balance.value.split(':');
 const data = {bill_id:Number(billId), idempotency_key:form.dataset.key,
  paid_through_id:Number(fields.paid_through_id.value), amount_paise:amount,
  payment_date:fields.payment_date.value, payment_reference:fields.payment_reference.value.trim()};
 button.disabled=true;
 try {
  const result = await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind, evidence:'Supplier payment entered in Books', data,
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Payment change request #'+result.ticket_id+' is ready for approval.'}));
 } catch (error) { notify(error.message,true); }
 finally { button.disabled=false; }
});
async function showStaffClaims(entity){
 const output=uLedgerLoading('Loading claims…');
 if(!output)return;
 output.innerHTML=staffReimbursementPanel();
 const content=document.getElementById('uStaffClaims');
 const [claims,options,paid]=await Promise.all([
  api('/api/finance-ledger/staff-claims/'+entity),api('/api/finance-ledger/entry-form/'+entity),
  api('/api/finance-ledger/staff-payments/'+entity),
 ]);
 if(!content.isConnected)return;
 if(!claims.length){content.innerHTML='<p class="acb-none">Nobody is waiting to be paid back.</p>'+uStaffPaymentsHtml(paid);return;}
 const expense=options.recipes.find(r=>r.key==='expense');
 content.innerHTML=`<form id="uStaffPayForm" class="form-grid" data-key="${formRequestKey()}">
   <label>Claim<select class="form-input" name="claim_id" required>
    ${claims.map(c=>`<option value="${Number(c.id)}" data-paise="${Number(c.amount_paise)}">${esc(c.staff+' · '+c.note+' · '+uPaise(c.amount_paise))}</option>`).join('')}
   </select></label>
   <label>Paid through<select class="form-input" name="paid_through_id" required><option value="">Choose…</option>
    ${expense.paid_through.map(a=>`<option value="${Number(a.id)}">${esc(a.name)}</option>`).join('')}
   </select></label>
   <label>Payment date<input class="form-input" type="date" name="payment_date" value="${esc(options.today)}" required></label>
   <button class="btn btn-primary" type="submit">Send payment for approval</button>
  </form>`+uStaffPaymentsHtml(paid);
}
/* Paybacks that still stand, so a wrong one can be undone here; a bank-matched one needs the match reversed first. */
function uStaffPaymentsHtml(rows){
 if(!rows.length)return '';
 const body=rows.map(r=>`<tr><td>${esc(dayText(r.payment_date))}</td><td>${esc(r.staff)}</td><td>${esc(r.note)}</td><td>${esc(r.paid_through)}</td><td class="num">${esc(uPaise(r.amount_paise))}</td><td>${r.bank_matched?'<span class="muted">Matched to bank statement</span>':`<button type="button" class="btn btn-secondary btn-sm" data-u-undo-staff-pay data-id="${Number(r.id)}" data-ref="${esc(r.staff+' · '+uPaise(r.amount_paise))}">Undo payback</button>`}</td></tr>`).join('');
 return `<h3 class="w-sub">Paid back</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Paid on</th><th>Staff</th><th>Claim</th><th>Paid through</th><th class="num">Amount</th><th></th></tr></thead><tbody>${body}</tbody></table></div>`;
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-u-undo-staff-pay]');if(!b||b.disabled)return;
 const reason=await askText(`Why undo the payback to ${b.dataset.ref}? An undo is drafted for approval. Once it is approved, the claim is owed to them again; the payment and its undo stay in the ledger history.`,'','Draft undo');
 if(!reason||!String(reason).trim())return;
 b.disabled=true;
 try{
  const r=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_reverse_staff_payment',data:{payment_id:Number(b.dataset.id),reason:String(reason).trim()},
   evidence:'Staff payback undone from the staff claims screen'})});
  notify('Undo change request #'+r.ticket_id+' is ready for approval.');
 }catch(err){notify(err.message,true);b.disabled=false;}
});
document.addEventListener('submit',async e=>{
 const form=e.target;
 if(form.id!=='uStaffPayForm')return;
 e.preventDefault();
 const button=e.submitter;
 if(button?.disabled)return;
 if(button)button.disabled=true;
 try{
  const claim=form.elements.claim_id.selectedOptions[0];
  const data={claim_id:Number(claim.value),amount_paise:Number(claim.dataset.paise),
   paid_through_id:Number(form.elements.paid_through_id.value),payment_date:form.elements.payment_date.value,
   request_key:form.dataset.key};
  const result=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
   kind:'finance_reimburse_staff',data,evidence:'Staff payment selected in Books',
  })});
  form.replaceWith(Object.assign(document.createElement('p'),{textContent:'Payment change request #'+result.ticket_id+' is ready for approval.'}));
 }catch(err){notify(err.message,true);}
 finally{if(button)button.disabled=false;}
});
async function uLoadRecords(query='',offset=0){
 if(!uSelected)return;
 const ask=new URLSearchParams(query);ask.set('limit',U_PAGE);ask.set('offset',Math.max(0,offset));
 const r=await api('/api/universal/records/'+encodeURIComponent(uSelected.key)+'?'+ask);
 uRecords=r.records;uPage={total:r.total,offset:r.offset||0,query};uNotice=`${r.total} matching record${r.total===1?'':'s'}`;render();
}
// Choosing a person puts their @name into the comment, so nobody has to know sign-in names.
document.addEventListener('change',e=>{
 const id=e.target.dataset?.uTell;if(!id||!e.target.value)return;
 const say=document.getElementById('uSay-'+id);
 say.value=(say.value.trim()+' @'+e.target.value).trim()+' ';e.target.value='';say.focus();
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-u]');if(!b)return;
 const action=b.dataset.u;
 try{
  if(action==='staff-claims'){await showStaffClaims(Number(b.dataset.entity));return;}
  if(action==='load-documents'){
   [uCalculations,uDocuments]=await Promise.all([api('/api/universal/calculations'),api('/api/universal/documents')]);
   uNotice=`${uCalculations.length} formulas, ${uDocuments.length} approved document templates`;render();return;
  }
  if(['new-calculation','new-document','revise-document','new-view','new-workflow','extend-type','new-type','link-record'].includes(action)){await uOpenBuilder(action,action==='link-record'?Number(b.dataset.id):b.dataset.key);return;}
  if(action==='close-builder'){uBuilder=null;render();return;}
  if(action==='history-document'){
   const sel=document.getElementById('uDocProject');const pid=Number(sel?.value||0);
   if(!pid)throw new Error('Select a project first');
   const report=await api('/api/universal/documents/issued-history?project_id='+pid+'&template_key='+encodeURIComponent(b.dataset.key));
   uDocHistory=report.history;uNotice=`${uDocHistory.length} immutable document event(s) found.`;render();return;
  }
  if(action==='issue-document'){
   const pid=Number(document.getElementById('uDocProject')?.value||0);
   if(!pid)throw new Error('Select a project first');
   const path='/api/universal/documents/'+encodeURIComponent(b.dataset.key);
   const reviewed=await api(path+'/issue-preview?project_id='+pid);
   if(!await askConfirm('Issue EXACT reviewed snapshot of '+reviewed.snapshot.rows.length+' records? This creates an Admin change request; no accounting entry.'))return;
   const r=await api('/api/universal/proposals',{method:'POST',body:JSON.stringify({kind:'metadata_document_issue',
       data:{template_key:b.dataset.key,project_id:pid,expected_revision:reviewed.expected_revision,
             source_digest:reviewed.source_digest},
       evidence:'Human reviewed PDF draft, source record links and calculations before proposing issuance'})});
   uNotice=`Issuance proposed in change request #${r.ticket_id}. Only after Admin review will it become an issued, frozen document.`;render();return;
  }
  if(action==='withdraw-document'){
   const pid=Number(document.getElementById('uDocProject')?.value||0);
   if(!pid)throw new Error('Select a project first');
   const reason=await askText('Explain why this issued document must be withdrawn (historical PDF remains preserved).');
   if(!reason)return;
   const r=await api('/api/universal/proposals',{method:'POST',body:JSON.stringify({kind:'metadata_document_withdraw',
       data:{template_key:b.dataset.key,project_id:pid,expected_revision:Number(b.dataset.revision),reason},
       evidence:'Owner requested withdrawal with audit-preserved historical copy'})});
   uNotice=`Withdrawal change request #${r.ticket_id} awaits Admin approval.`;render();return;
  }
  if(action==='preview-document'||action==='download-document'||action==='view-document-html'){
   const selected=document.getElementById('uDocProject');
   const project=selected?Number(selected.value):0;
   if(!Number.isSafeInteger(project)||project<=0)throw new Error('Select a project for the draft document');
   const path='/api/universal/documents/'+encodeURIComponent(b.dataset.key);
   if(action==='download-document'||action==='view-document-html'){
     window.open(path+(action==='download-document'?'/preview.pdf':'/preview.html')+'?project_id='+project,'_blank','noopener');return;
   }
   uDocProjectId=project;uDocHistory=[];uDocPreview=await api(path+'/preview?project_id='+project);
   uNotice=`Unapproved draft with ${uDocPreview.rows.length} approved business records; review before issuing`;
   render();return;
  }
  if(action==='run-view'){const x=await api('/api/universal/saved-views/'+encodeURIComponent(b.dataset.key)+'/records');uNotice=`Saved view ${x.title}: ${x.total} visible records`;uRecords=x.records;uPage={total:x.total,offset:0,query:''};render();return;}
  if(action==='load-types'){uCatalogLoad(true);render();return;}
  if(action==='type'){uBuilder=null;uSelected=await api('/api/universal/types/'+encodeURIComponent(b.dataset.key));uEditing=null;uRecords=[];await uLoadChoices(uSelected);await uLoadRecords();return;}
  if(action==='page'){await uLoadRecords(uPage.query,Number(b.dataset.to));return;}
  if(action==='stop-editing'){uEditing=null;uNotice='';render();return;}
  if(action==='load-records'){await uLoadRecords();return;}
  if(action==='filter'){
   const name=document.getElementById('uFilterField').value;
   const val=document.getElementById('uFilterValue').value;
   const op=document.getElementById('uFilterOp').value;
   await uLoadRecords(name?new URLSearchParams({filter_field:name,filter_op:op,filter_value:val}).toString():'');return;
  }
  if(action==='step-record'){
   const r=await api(`/api/universal/records/${encodeURIComponent(uSelected.key)}/${Number(b.dataset.id)}`);
   if(!await askConfirm(`Send record #${r.id} for approval as “${b.dataset.value}”?`))return;
   uEditing=r;render();uFillForm(r.values,r.project_id);
   const form=document.getElementById('uRecordForm');form.elements['u-'+b.dataset.field].value=b.dataset.value;form.requestSubmit();return;
  }
  if(action==='edit-rule'){
   const now=await api('/api/universal/edit-rule');
   const ask=now.own_only?'Now: only the creator, a manager or the Admin can change a record. Allow everyone with access to change records again?':'Now: anyone with access can ask to change a record. Allow only its creator, a manager or the Admin?';
   if(!await askConfirm(ask))return;
   await api('/api/universal/edit-rule',{method:'PUT',body:JSON.stringify({own_only:!now.own_only})});
   notify(now.own_only?'Everyone with access can change records.':'Only the creator, a manager or the Admin can now change a record.');return;
  }
  if(action==='stage-times'){
   const fields=uSelected.ui_form.fields.filter(f=>f.primitive==='enum'),field=fields.find(f=>/status|stage/i.test(f.key))||fields[0];
   const r=await api(`/api/universal/stage-times/${encodeURIComponent(uSelected.key)}?field=${encodeURIComponent(field.key)}`);
   const rows=Object.entries(r.stages);
   document.getElementById('uStages').innerHTML=rows.length?`<table class="data-table"><thead><tr><th>${esc(field.label)}</th><th>Records that were here</th><th>Average days here</th><th>Longest</th></tr></thead><tbody>${rows.map(([k,v])=>`<tr><td>${esc(k)}</td><td>${Number(v.records)}</td><td>${uDays(v.average_days)}</td><td>${uDays(v.longest_days)}</td></tr>`).join('')}</tbody></table><p class="muted">A record is counted at every stage it has been through, so the numbers add up to more than the ${Number(r.records)} records. The days at the stage it is at now run up to today.</p>`:'<p class="muted">No history yet.</p>';return;
  }
  if(action==='copy-record'){
   const r=await api(`/api/universal/records/${encodeURIComponent(uSelected.key)}/${Number(b.dataset.id)}`);
   uEditing=null;uNotice=`A copy of record #${r.id} is filled in above. Change what differs, then send it for approval. Links and comments are not copied.`;render();
   uFillForm(r.values,r.project_id);document.getElementById('uRecordForm').scrollIntoView({block:'center'});return;
  }
  if(action==='merge-record'){
   const from=Number(b.dataset.id),box=document.getElementById('uTalk-'+from),key=uTalkKey(from);
   if(!b.dataset.into){
    const project=(await api(`/api/graph/record/${from}`)).project_id||null;
    const others=(await api('/api/graph/records/'+encodeURIComponent(key)+'?limit=200'+(project?'&project_id='+project:''))).records.filter(r=>r.id!==from&&(r.project_id||null)===project);
    box.innerHTML=others.length?`<label class="field" for="uInto-${from}"><span>Merge it into which one? Only records of the same project are listed.</span><select class="form-input" id="uInto-${from}" data-find><option value="">Choose…</option>${others.map(r=>`<option value="${Number(r.id)}">${esc(r.label)} · #${Number(r.id)}</option>`).join('')}</select></label><button type="button" class="btn btn-primary btn-sm" data-u="merge-record" data-id="${from}" data-into="1">Fill in the merged record</button>`
     :'<p class="muted">There is no other record of this kind in the same project.</p>';return;
   }
   const into=Number(document.getElementById('uInto-'+from).value);
   if(!into)throw new Error('Choose the record to keep.');
   if(state.view!=='universal'){await gMerge(key,from,into);return;}
   const [other,keep]=await Promise.all([from,into].map(id=>api(`/api/universal/records/${encodeURIComponent(uSelected.key)}/${id}`)));
   if((other.project_id||null)!==(keep.project_id||null))throw new Error('Both records must belong to the same project.');
   uEditing=keep;render();uFillForm(uMergedValues(keep.values,other.values),keep.project_id);
   uNotice=`Record #${into} with its empty boxes filled from #${from}. Check it and send it for approval. After it is approved, remove #${from} yourself. Links and comments stay where they are.`;
   document.getElementById('uNotice').textContent=uNotice;document.getElementById('uRecordForm').scrollIntoView({block:'center'});return;
  }
  if(action==='comments'){await uShowComments(Number(b.dataset.id));return;}
  if(action==='follow'){
   const id=Number(b.dataset.id),on=b.dataset.on==='1';
   await api(`/api/universal/records/${encodeURIComponent(uTalkKey(id))}/${id}/follow`,{method:'PUT',body:JSON.stringify({following:on})});
   await uShowComments(id);notify(on?'You will be told when this record changes.':'You stopped following it.');return;
  }
  if(action==='lock'){
   const id=Number(b.dataset.id),on=b.dataset.on==='1';
   await api(`/api/universal/records/${encodeURIComponent(uTalkKey(id))}/${id}/lock`,{method:'PUT',body:JSON.stringify({locked:on})});
   if(state.view==='work')await gOpen(id);else await uLoadRecords(uPage.query,uPage.offset);
   await uShowComments(id);notify(on?'Record locked.':'Record unlocked.');return;
  }
  if(action==='save-note'){
   const id=Number(b.dataset.id),body=document.getElementById('uNote-'+id).value;
   await api(`/api/universal/records/${encodeURIComponent(uTalkKey(id))}/${id}/my-note`,{method:'PUT',body:JSON.stringify({body})});
   notify('Your note is saved.');return;
  }
  if(action==='add-comment'){
   const id=Number(b.dataset.id),input=document.getElementById('uSay-'+id),body=input.value.trim();
   if(!body)throw new Error('Write something first.');
   const r=await api(`/api/universal/records/${encodeURIComponent(uTalkKey(id))}/${id}/comments`,{method:'POST',body:JSON.stringify({body})});
   input.value='';await uShowComments(id);
   const missed=(r.not_told||[]).map(n=>'@'+n).join(', ');
   notify('Comment saved.'+(r.told.length?' Told '+r.told.join(', ')+'.':'')+(missed?` Nobody here is called ${missed}, or they cannot open this record, so no one was told.`:''),Boolean(missed));return;
  }
  if(action==='edit-record'){
   const r=await api(`/api/universal/records/${encodeURIComponent(uSelected.key)}/${Number(b.dataset.id)}`);
   uEditing=r;render();
   uFillForm(r.values,r.project_id);
   document.getElementById('uRecordForm').scrollIntoView({block:'center'});return;
  }
  if(action==='delete-record'){
   const r=await api(`/api/universal/records/${encodeURIComponent(uTalkKey(Number(b.dataset.id)))}/${Number(b.dataset.id)}`);
   if(!await askConfirm(`Ask to remove “${r.label||'record'}” (#${r.id})? It goes after approval, and its history is kept. If it is linked to other records, remove those links first.`))return;
   const t=await api('/api/universal/proposals',{method:'POST',body:JSON.stringify({kind:'metadata_record_delete',
     data:{type_key:uTalkKey(r.id),record_id:r.id,expected_version:r.current_version},
     evidence:'Removal asked for on the record'})});
   uNotice=`Removing it waits for approval (request #${t.ticket_id}).`;notify(uNotice);if(state.view==='universal')render();return;
  }
  if(action==='load-companies'){uFinance=await api('/api/finance-ledger/entities');uBooks.at=0;render();return;}
  if(action==='integrity'){
   const id=Number(b.dataset.entity);if(!Number.isSafeInteger(id)||id<1)throw new Error('Select a legal entity');
   const output=uLedgerLoading('Verifying ledger integrity…');
   const r=await api('/api/finance-ledger/integrity/'+id);
   if(output)output.innerHTML=uAssuranceHtml(r);return;
  }
  if(action==='general-ledger'){
   const entity=Number(b.dataset.entity);
   if(!Number.isSafeInteger(entity)||entity<1)throw new Error('Select a legal entity');
   const output=uLedgerLoading('Loading accounts…');
   let accounts=[];
   try{const tb=await api('/api/finance-ledger/trial-balance/'+entity);accounts=tb.accounts||[];}catch{}
   if(!output)return;
   const accField=accounts.length
    ?`<label class="field"><span>Account</span><select class="form-input" name="account_id" required>${accounts.map(a=>`<option value="${Number(a.account_id||a.id)}">${esc(a.name+(a.code?' ('+a.code+')':''))}</option>`).join('')}</select></label>`
    :`<label class="field"><span>Account ID</span><input class="form-input" type="number" min="1" step="1" name="account_id" required placeholder="e.g. 3"></label>`;
   output.innerHTML=`<h3>General ledger</h3><form id="uGeneralLedgerForm" class="form-grid acb-ask" data-entity="${entity}">
    ${accField}
    <label class="field"><span>From</span><input class="form-input" type="date" name="start_date"></label>
    <label class="field"><span>To</span><input class="form-input" type="date" name="end_date"></label>
    <div class="row-actions"><button class="btn btn-primary" type="submit">Show ledger</button><button class="btn btn-secondary" type="button" data-u="cancel-setup-finance">Cancel</button></div>
   </form><div id="uGeneralLedgerResult"></div>`;
   output.scrollIntoView({behavior:'smooth',block:'nearest'});return;
  }
  if(['trial','journals','advances','reversals','periods'].includes(action)){
   const labels={trial:'Loading trial balance…',journals:'Loading journal register…',advances:'Loading supplier advances…',reversals:'Loading reversals…',periods:'Loading closed periods…'};
   if(action==='trial'&&uBooksCompany()){uBooksHome();uBooks.busy=false;await uBooksLoad(Number(b.dataset.entity));return;}
   const output=uLedgerLoading(labels[action]);
   const r=await api('/api/finance-ledger/'+({'trial':'trial-balance/','journals':'journals/','advances':'advances/','reversals':'reversals/','periods':'closed-periods/'}[action])+encodeURIComponent(b.dataset.entity));
   if(!output)return;
   if(action==='trial')output.innerHTML=uTrialBalanceHtml(r);
   else if(action==='journals')output.innerHTML=uJournalRegisterHtml(r);
   else if(action==='advances')output.innerHTML=uAdvancesHtml(r);
   else if(action==='reversals')output.innerHTML=uReversalsHtml(r);
   else if(action==='periods')output.innerHTML=uPeriodsHtml(r);
   return;
  }
  if(action==='finance-enable-cash'){
   const response=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
    kind:'finance_enable_cash',data:{entity_id:Number(b.dataset.entity)},
    evidence:'Cash in Hand requested for this company in Books',
   })});
   notify('Cash in Hand change request #'+response.ticket_id+' is ready for approval.');return;
  }
  if(action==='finance-pay-vendor'){uLedgerLoading('Loading supplier balances…');await showVendorPayment(Number(b.dataset.entity));return;}
  if(action==='finance-pay-advance'){uLedgerLoading('Loading advance form…');await showSupplierAdvance(Number(b.dataset.entity));return;}
  if(action==='finance-petty-cash-setup'){showPettyCashSetup(Number(b.dataset.entity));document.getElementById('uLedgerOutput')?.scrollIntoView({behavior:'smooth',block:'nearest'});return;}
  if(action==='finance-expense-categories'){uLedgerLoading('Loading expense categories…');await showExpenseCategorySetup(Number(b.dataset.entity));return;}
  if(action==='finance-reverse-petty-cash'){
   const journal=await askText('Enter the journal number for the petty cash top-up.');
   if(journal===null||!/^\d+$/.test(journal.trim()))return;
   const reason=await askText('Why are you reversing this top-up?');
   if(!reason?.trim())return;
   const response=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
    kind:'finance_reverse_petty_cash_topup',data:{journal_id:Number(journal),reason:reason.trim()},
    evidence:'Cash return reviewed in Books',
   })});
   notify('Reversal change request #'+response.ticket_id+' is ready for approval.');return;
  }
  // Bank statements and matching have their own screen (bankfeed.js): pick lines and book entries instead of typing IDs.
  if(action==='finance-statement'||action==='finance-reconcile'){switchView('bankfeed');return;}
  // Stock actions start from a chosen purchase order on their own screen (findetail.js).
  if(['finance-enable-inventory','finance-grn','finance-inventory-bill','finance-issue'].includes(action)){state.gk.ui.fdSection='stock';switchView('findetail');return;}
  if(UL_PICK_ACTIONS.includes(action)){
   const output=document.getElementById('uLedgerOutput');
   if(!output)return;
   const companies=uFinance||[];
   uLedgerLoading('Loading choices…');
   const lists=await uLedgerPickLists(action,companies);
   if(!output.isConnected)return;
   const built=uLedgerActionFields(action,{...lists,companies,projects:state.projects||[]});
   const title=built.title,fieldsHtml=built.fields,nothing=uLedgerNothing(action,lists);
   if(nothing){
    output.innerHTML=`<section class="section-gap"><h3>${esc(title)}</h3><p class="muted">${esc(nothing)}</p><div class="row-actions"><button class="btn btn-secondary" type="button" data-u="cancel-setup-finance">Close</button></div></section>`;
    output.scrollIntoView({behavior:'smooth',block:'nearest'});return;
   }
   output.innerHTML=`<form id="uLedgerActionForm" class="form-grid section-gap" data-ledger-action="${esc(action)}" data-key="${esc(formRequestKey())}">
    <h3>${esc(title)}</h3>
    ${fieldsHtml}
    <div class="row-actions"><button class="btn btn-primary" type="submit">Send for approval</button><button class="btn btn-secondary" type="button" data-u="cancel-setup-finance">Cancel</button></div>
   </form>`;
   output.scrollIntoView({behavior:'smooth',block:'nearest'});return;
  }
  if(action==='finance-po'){
   await openPurchaseOrder();
   return;
  }
  if(action==='setup-finance'){
   const output=document.getElementById('uLedgerOutput');
   if(!output)return;
   output.innerHTML=`<form id="uSetupFinanceForm" class="form-grid section-gap">
    <h3>Set up company &amp; bank</h3>
    <p class="muted">Creates a draft company and starter chart of accounts for approval.</p>
    <fieldset class="form-section"><legend>Company</legend><div class="form-section-body">
    <label class="field"><span>Company name</span><input class="form-input" name="entity_name" required maxlength="160" placeholder="e.g. Studio Design Pvt Ltd"></label>
    <label class="field"><span>GST state</span><select class="form-input" name="state_code" required><option value="">Choose the company's state</option>${Object.entries(typeof SALES_STATES!=='undefined'?SALES_STATES:{}).sort((a,b)=>a[1].localeCompare(b[1])).map(([c,n])=>`<option value="${esc(c)}">${esc(n)} (${esc(c)})</option>`).join('')}</select></label>
    </div></fieldset><fieldset class="form-section"><legend>Bank account</legend><div class="form-section-body">
    <label class="field"><span>Bank account name</span><input class="form-input" name="bank_name" required maxlength="120" placeholder="e.g. HDFC Current"></label>
    <label class="field"><span>Bank account last 4 digits</span><input class="form-input" name="bank_masked" required inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" title="The last 4 digits of the account number"></label>
    <label class="field"><span>Bank account code</span><input class="form-input" name="bank_code" required maxlength="20" value="1000"></label>
    </div></fieldset><fieldset class="form-section"><legend>Account codes</legend><div class="form-section-body">
    <label class="field"><span>Accounts Payable (AP) code</span><input class="form-input" name="ap_code" required maxlength="20" value="2100"></label>
    <label class="field"><span>Expense account code</span><input class="form-input" name="expense_code" required maxlength="20" value="5000"></label>
    </div></fieldset>
    <div class="row-actions form-actions"><button class="btn btn-primary" type="submit">Send setup for approval</button><button class="btn btn-secondary" type="button" data-u="cancel-setup-finance">Cancel</button></div>
   </form>`;
   output.scrollIntoView({behavior:'smooth'});
   return;
  }
  if(action==='cancel-setup-finance'){
   uBooksHome();
   return;
  }
 }catch(err){uNotice=err.message;notify(err.message,true);}
});
document.addEventListener('submit',async e=>{
 if(e.target.id==='uGeneralLedgerForm'){
  e.preventDefault();
  const form=e.target,btn=form.querySelector('button[type="submit"]'),resBox=document.getElementById('uGeneralLedgerResult');
  if(btn?.disabled)return;
  const entity=Number(form.dataset.entity);
  const accId=String(form.elements.account_id.value||'').trim();
  if(!/^[1-9]\d*$/.test(accId)){notify('Choose a valid account.',true);return;}
  const q=new URLSearchParams();
  if(form.elements.start_date.value)q.set('start_date',form.elements.start_date.value);
  if(form.elements.end_date.value)q.set('end_date',form.elements.end_date.value);
  if(btn)btn.disabled=true;
  if(resBox)resBox.innerHTML='<div class="loading" role="status">Loading ledger…</div>';
  try{
   const r=await api('/api/finance-ledger/general-ledger/'+entity+'/'+encodeURIComponent(accId)+(q.toString()?'?'+q.toString():''));
   if(resBox)resBox.innerHTML=uGeneralLedgerHtml(r);
  }catch(err){if(resBox)resBox.textContent=err.message;notify(err.message,true);}
  finally{if(btn&&btn.isConnected)btn.disabled=false;}
  return;
 }
 if(e.target.id==='uLedgerActionForm'){
  e.preventDefault();
  const form=e.target,btn=form.querySelector('button[type="submit"]');
  if(btn?.disabled)return;
  const action=form.dataset.ledgerAction,fd=Object.fromEntries(new FormData(form).entries());
  const kindMap={'finance-po':'finance_po','finance-bill':'finance_bill','finance-allocate-advance':'finance_allocate_advance',
   'finance-reverse-payment':'finance_reverse_payment','finance-reverse-advance-allocation':'finance_reverse_advance_allocation','finance-reverse-bill':'finance_reverse_bill','finance-close-period':'finance_close_period','finance-enable-advances':'finance_enable_advances'};
  const kind=kindMap[action];
  if(!kind)return;
  let data;
  try{
   data=uLedgerActionData(action,fd,form.dataset.key||formRequestKey());
  }catch(err){notify(err.message,true);return;}
  if(btn)btn.disabled=true;
  try{
   const response=await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({kind,data,evidence:'Human submitted '+kind+' form in Accounting Ledger'})});
   uNotice=`Change request #${response.ticket_id} sent for approval.`;
   const output=document.getElementById('uLedgerOutput');
   if(output)output.innerHTML=`<p class="notice">${esc(uNotice)}</p>`;
   notify(uNotice);
  }catch(err){notify(err.message,true);}
  finally{if(btn&&btn.isConnected)btn.disabled=false;}
  return;
 }
 if(e.target.id==='uSetupFinanceForm'){
  e.preventDefault();
  const form=e.target,btn=form.querySelector('button[type="submit"]');
  if(btn?.disabled)return;
  const v=Object.fromEntries(new FormData(form).entries());
  const data={entity_name:String(v.entity_name||'').trim(),expense_code:String(v.expense_code||'5000').trim(),ap_code:String(v.ap_code||'2100').trim(),bank_code:String(v.bank_code||'1000').trim(),bank_name:String(v.bank_name||'').trim(),bank_masked:'****'+String(v.bank_masked||'').trim()};
  if(v.state_code)data.state_code=String(v.state_code);
  if(btn)btn.disabled=true;
  try{
   const r=await api('/api/universal/proposals',{method:'POST',body:JSON.stringify({kind:'finance_setup',data,evidence:'Company and bank setup form'})});
   uNotice='Company setup sent for approval. Everything opens once it is approved.';
   notify(uNotice);await refresh();
   if(state.view==='ledger')uBooksHome();
  }catch(err){notify(err.message,true);}
  finally{if(btn)btn.disabled=false;}
  return;
 }
 if(e.target.id!=='uRecordForm')return;e.preventDefault();
 if(!uSelected)return;
 const form=new FormData(e.target),values={};
 try{
  for(const f of uSelected.ui_form.fields){
   const raw=String(form.get('u-'+f.key)??'').trim();
   if(!raw){if(f.required)throw new Error(`${f.label} is required`);continue;}
   if(f.primitive==='integer'){if(!/^-?\d+$/.test(raw))throw new Error('Whole number required');values[f.key]=Number(raw);if(!Number.isSafeInteger(values[f.key]))throw new Error('Integer is out of range');}
   else if(f.primitive==='boolean')values[f.key]=raw==='true';
   else if(f.primitive==='reference'){if(!/^\d+$/.test(raw))throw new Error(`${f.label}: type its number`);values[f.key]=Number(raw);}   // a linked person, supplier or record
   else if(f.primitive==='money')values[f.key]={amount:raw,currency:'INR'};
   else if(f.primitive==='quantity')values[f.key]={value:raw,unit:form.get('u-unit-'+f.key)};
   else if(f.primitive==='datetime')values[f.key]=new Date(raw).toISOString();
   else values[f.key]=raw;
  }
  const project=form.get('u-project');
  const kind=uEditing?'metadata_record_update':'metadata_record';
  const data={type_key:uSelected.key,project_id:project?Number(project):null,values};
  if(uEditing){data.record_id=uEditing.id;data.expected_version=uEditing.current_version;}
  const proposal={kind,data,evidence:'Human submitted typed record to existing approved business type '+uSelected.key};
  const result=await api('/api/universal/proposals',{method:'POST',body:JSON.stringify(proposal)});
  uEditing=null;uNotice=`Record is NOT saved yet. Review change request #${result.ticket_id}`;render();notify(uNotice);
 }catch(err){notify(err.message,true);}
});

// Preserve selected project while document preview/history causes a UI re-render.
document.addEventListener('change',e=>{if(e.target?.id==='uDocProject')uDocProjectId=Number(e.target.value)||0;});
