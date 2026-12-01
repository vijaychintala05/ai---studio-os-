/* Passkey sign-in (WebAuthn). Loaded after app.js, which provides $, api, state, esc, notify, render and friends.
   No inline code: the page's strict Content Security Policy allows only files from this site. See PASSKEY_PLAN.md. */
const passkeyState={loading:false,available:false};

function passkeyB64ToBuffer(text){
 const padded=text.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-text.length%4)%4);
 const bin=atob(padded),bytes=new Uint8Array(bin.length);
 for(let i=0;i<bin.length;i++)bytes[i]=bin.charCodeAt(i);
 return bytes.buffer;
}
function passkeyBufferToB64(buffer){
 if(!buffer)return null;
 let bin='';for(const b of new Uint8Array(buffer))bin+=String.fromCharCode(b);
 return btoa(bin).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
}
function passkeyCreateOptions(o){
 return {...o,challenge:passkeyB64ToBuffer(o.challenge),user:{...o.user,id:passkeyB64ToBuffer(o.user.id)},
  excludeCredentials:(o.excludeCredentials||[]).map(c=>({...c,id:passkeyB64ToBuffer(c.id)}))};
}
function passkeyGetOptions(o){
 return {...o,challenge:passkeyB64ToBuffer(o.challenge),
  allowCredentials:(o.allowCredentials||[]).map(c=>({...c,id:passkeyB64ToBuffer(c.id)}))};
}
function passkeyCreatedJson(c){
 return {id:c.id,rawId:passkeyBufferToB64(c.rawId),type:c.type,clientExtensionResults:c.getClientExtensionResults(),
  response:{clientDataJSON:passkeyBufferToB64(c.response.clientDataJSON),attestationObject:passkeyBufferToB64(c.response.attestationObject),
   transports:c.response.getTransports?c.response.getTransports():[]}};
}
function passkeyAssertionJson(c){
 return {id:c.id,rawId:passkeyBufferToB64(c.rawId),type:c.type,clientExtensionResults:c.getClientExtensionResults(),
  response:{clientDataJSON:passkeyBufferToB64(c.response.clientDataJSON),authenticatorData:passkeyBufferToB64(c.response.authenticatorData),
   signature:passkeyBufferToB64(c.response.signature),userHandle:passkeyBufferToB64(c.response.userHandle)}};
}
function passkeyMessage(err){
 if(err&&err.name==='NotAllowedError')return 'The passkey step was cancelled or timed out. Try again.';
 if(err&&err.name==='InvalidStateError')return 'This device already has a passkey for your account.';
 if(err&&err.name==='NotSupportedError')return 'This device cannot use a passkey. Try your phone.';
 return err&&err.message?err.message:'The passkey could not be used.';
}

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
 try{passkeyState.available=(await api('/api/auth/passkey/status')).available===true;}catch(error){passkeyState.available=false;}
 const button=$('passkeyLogin');if(button)button.hidden=!passkeyState.available;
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
 const v=Object.fromEntries(new FormData(form).entries()),button=form.querySelector('[type="submit"]');
 if(button.disabled)return;button.disabled=true;
 try{
  const options=await api('/api/auth/passkeys/register/options',{method:'POST',body:JSON.stringify({password:v.password,code:v.code||''})});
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
