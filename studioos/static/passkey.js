/* Passkey sign-in (WebAuthn). Loaded after app.js (which provides $, api, state, esc, notify, render and friends) and
   passkey_codec.js (the base64 and option helpers, shared with the one-time sign-in link page).
   No inline code: the page's strict Content Security Policy allows only files from this site. See PASSKEY_PLAN.md. */
const passkeyState={loading:false,available:false};

/* ---- sign-in screen ---- */
async function passkeySignIn(){
 const button=$('passkeyLogin'),error=$('loginError');error.textContent='';
 if(button.disabled)return;
 const label=button.textContent;button.disabled=true;button.setAttribute('aria-busy','true');button.textContent='Waiting for your passkey…';
 try{
  const options=await api('/api/auth/passkey/login/options',{method:'POST'});
  const credential=await navigator.credentials.get({publicKey:passkeyGetOptions(options)});
  const r=await api('/api/auth/passkey/login/verify',{method:'POST',body:JSON.stringify({credential:passkeyAssertionJson(credential)})});
  $('loginPassword').value='';state.view=homeViewFor(r.user&&r.user.role);signedIn(r);await refresh();switchView(state.view);
 }catch(err){error.textContent=passkeyMessage(err);}
 finally{button.disabled=false;button.removeAttribute('aria-busy');button.textContent=label;}
}
async function passkeyOfferSignIn(){
 if(!window.PublicKeyCredential||!navigator.credentials)return;
 try{const st=await api('/api/auth/passkey/status');passkeyState.available=st.available===true;passkeyState.passwordless=st.passwordless===true;}
 catch(error){passkeyState.available=false;passkeyState.passwordless=false;}
 const button=$('passkeyLogin');if(button)button.hidden=!passkeyState.available;
 if(button&&passkeyState.available){button.classList.replace('btn-secondary','btn-primary');const other=$('loginForm').querySelector('.auth-submit');other.classList.replace('btn-primary','btn-secondary');}   // passkey is the main way in
 if(passkeyState.passwordless)passkeyHidePasswords();
}
/* Passwords switched off (STUDIOOS_PASSWORDLESS=true): the sign-in screen offers only the passkey button. */
function passkeyHidePasswords(){
 for(const el of $('loginForm').children){if(el.id!=='passkeyLogin'&&el.id!=='loginError')el.hidden=true;}
 $('authIntro').textContent='Sign in with your fingerprint, face or screen lock. No password is needed.';
 for(const id of ['setupPassword','setupRepeat']){const input=$(id);if(!input)continue;input.disabled=true;input.hidden=true;const label=document.querySelector(`label[for="${id}"]`);if(label)label.hidden=true;}
}
$('passkeyLogin').addEventListener('click',passkeySignIn);
passkeyOfferSignIn();

/* ---- My account page ---- */
function passkeyPanel(){
 if(!window.PublicKeyCredential||!navigator.credentials)return '';
 if(state.passkeys===undefined){
  if(!passkeyState.loading){
   passkeyState.loading=true;
   api('/api/auth/passkeys').then(list=>{state.passkeys=list;}).catch(()=>{state.passkeys=[];}).finally(()=>{passkeyState.loading=false;render();});
  }
  return '<section class="panel section-gap"><div class="panel-body muted">Loading your passkeys…</div></section>';
 }
 const rows=state.passkeys.map(p=>`<div class="safety-row"><div><strong>${esc(p.label)}</strong><div class="muted">Added ${esc((p.created_at||'').slice(0,10))}${p.last_used_at?` · last used ${esc(p.last_used_at.slice(0,10))}`:' · not used yet'}</div></div><button class="btn btn-secondary btn-sm" type="button" data-passkey-remove="${Number(p.id)}">Remove</button></div>`).join('');
 return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Passkeys</div><div class="panel-sub">Sign in with your fingerprint, face or screen lock instead of typing a password. Add one on each phone or computer you use, and keep a spare.</div></div></div><div class="panel-body">${rows||'<p class="muted">You have no passkeys yet.</p>'}
 <form id="passkeyAddForm" class="form-grid">${accountField('pk','Confirm your password','password','password','current-password')}${state.twoFactor?.enabled?codeField('pk'):''}${accountField('pk','Name for this device (for example: My phone)','label','text','off','maxlength="80"')}<button class="btn btn-primary" type="submit">Add a passkey on this device</button></form></div></section>`;
}
async function passkeyAdd(form){
 const v=Object.fromEntries(new FormData(form).entries()),button=form.querySelector('[type="submit"]'),answer=passkeyFromForm(form);
 if(button.disabled)return;button.disabled=true;
 try{
  const options=await api('/api/auth/passkeys/register/options',{method:'POST',body:JSON.stringify({password:v.password||'',code:v.code||'',passkey:answer})});
  const credential=await navigator.credentials.create({publicKey:passkeyCreateOptions(options)});
  await api('/api/auth/passkeys/register/verify',{method:'POST',body:JSON.stringify({credential:passkeyCreatedJson(credential),label:v.label||''})});
  state.passkeys=undefined;notify('Passkey added. You can now sign in with it.');render();
 }catch(err){notify(passkeyMessage(err),true);}
 finally{if(button.isConnected)button.disabled=false;}
}
async function passkeyRemove(id){
 if(!await askConfirm('Remove this passkey? You will not be able to sign in with it any more.','Remove'))return;
 try{await api(`/api/auth/passkeys/${encodeURIComponent(id)}`,{method:'DELETE'});state.passkeys=undefined;notify('Passkey removed.');render();}
 catch(err){notify(err.message,true);}
}
document.addEventListener('submit',e=>{if(e.target.id==='passkeyAddForm'){e.preventDefault();passkeyAdd(e.target);}});
document.addEventListener('click',e=>{const b=e.target.closest&&e.target.closest('[data-passkey-remove]');if(b)passkeyRemove(b.dataset.passkeyRemove);});

/* ---- Admin: one-time sign-in link for a person (Team screen) ---- */
function passkeyLinkDialog(name,link,expires,recovery){
 let d=$('passkeyLinkDialog');
 if(!d){d=document.createElement('dialog');d.id='passkeyLinkDialog';d.className='panel';document.body.appendChild(d);}
 d.innerHTML=`<div class="panel-body"><div class="panel-title">Sign-in link for ${esc(name)}</div>
  <p class="muted">Give this link to ${esc(name)} in person or by phone, not in a group chat. It works once and stops working on ${esc(time(expires||''))}. ${recovery?'When they use it, their old passkeys stop working and they are signed out everywhere.':'They open it on their own phone or computer and create a passkey.'}</p>
  <input id="passkeyLinkText" class="form-input" readonly value="${esc(link)}" aria-label="Sign-in link">
  <div class="row-actions"><button type="button" class="btn btn-primary btn-sm" id="passkeyLinkCopy">Copy link</button><button type="button" class="btn btn-secondary btn-sm" id="passkeyLinkClose">Close</button></div></div>`;
 $('passkeyLinkCopy').addEventListener('click',async()=>{const box=$('passkeyLinkText');box.select();try{await navigator.clipboard.writeText(link);notify('Link copied.');}catch(error){notify('Select the link and copy it.',true);}});
 $('passkeyLinkClose').addEventListener('click',()=>{d.close();d.innerHTML='';});
 d.showModal();
}
async function passkeyMakeLink(id,recovery){
 const person=(state.users||[]).find(x=>x.id===Number(id));if(!person)return;
 const question=recovery
  ?`${person.display_name} lost a device? This replaces ALL their passkeys when they use the link, and signs them out everywhere. Continue?`
  :`Create a one-time sign-in link for ${person.display_name}? Any older unused link stops working.`;
 if(!await askConfirm(question,recovery?'Create recovery link':'Create link'))return;
 try{
  const r=await api(`/api/users/${Number(id)}/enrolment-link`,{method:'POST',body:JSON.stringify({reason:recovery?'Lost device: recovery link from the Team screen':'First passkey: link from the Team screen',purpose:recovery?'recovery':'first_passkey'})});
  passkeyLinkDialog(person.display_name,r.link,r.expires_at,recovery);
 }catch(err){notify(err.message,true);}
}
document.addEventListener('click',e=>{const t=e.target.closest&&e.target.closest('[data-passkey-link],[data-passkey-recover]');if(!t)return;passkeyMakeLink(t.dataset.passkeyLink||t.dataset.passkeyRecover,t.hasAttribute('data-passkey-recover'));});

/* ---- Confirming a sensitive action with a passkey instead of password and code ---- */
async function passkeyConfirm(){
 const options=await api('/api/auth/passkey/confirm/options',{method:'POST'});
 const credential=await navigator.credentials.get({publicKey:passkeyGetOptions(options)});
 return passkeyAssertionJson(credential);
}
function passkeyFromForm(form){   // the passkey answer stored on the form by the button below; used once
 const text=form.dataset.passkeyAnswer;delete form.dataset.passkeyAnswer;
 return text?JSON.parse(text):undefined;
}
const PASSKEY_CONFIRM_FORMS=['twoFactorSetupForm','twoFactorCodesForm','twoFactorDisableForm','passkeyAddForm','connectorForm'];
onAfterRender(()=>{
 if(passkeyState.passwordless){   // no password to type: hide the password boxes, and the change-password panel
  const change=$('changePasswordForm');if(change&&change.closest('.panel'))change.closest('.panel').hidden=true;
  for(const id of PASSKEY_CONFIRM_FORMS){const form=$(id);if(!form)continue;
   for(const input of form.querySelectorAll('input[name="password"],input[name="code"]')){input.required=false;(input.closest('.field')||input).hidden=true;}
   for(const submit of form.querySelectorAll('[type="submit"]'))submit.hidden=true;}
 }
 if(!window.PublicKeyCredential||!state.passkeys||!state.passkeys.length)return;
 for(const id of PASSKEY_CONFIRM_FORMS){
  const form=$(id);if(!form||form.querySelector('[data-passkey-confirm]'))continue;
  const button=document.createElement('button');button.type='button';button.className='btn btn-secondary';
  button.dataset.passkeyConfirm='1';button.textContent=passkeyState.passwordless?'Confirm with my passkey':'Confirm with my passkey instead';form.appendChild(button);
 }
});
document.addEventListener('click',async e=>{
 const button=e.target.closest&&e.target.closest('[data-passkey-confirm]');if(!button||button.disabled)return;
 const form=button.closest('form');button.disabled=true;
 try{
  form.dataset.passkeyAnswer=JSON.stringify(await passkeyConfirm());
  for(const input of form.querySelectorAll('input[name="password"],input[name="code"]'))input.required=false;
  form.requestSubmit();
 }catch(err){notify(passkeyMessage(err),true);}
 finally{button.disabled=false;}
});
