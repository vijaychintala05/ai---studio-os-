/* The one-time sign-in link page: the person opens the link the Admin gave them and creates a passkey on this device.
   The secret part of the link is in the address after the # sign, so it is never sent to the server in the page request. */
(function(){
 const token=decodeURIComponent((location.hash||'').replace(/^#/,''));
 const byId=id=>document.getElementById(id);
 const inPortal=location.pathname.indexOf('/portal-api/')===0;   // a client's link page (their own project address)
 const say=(id,text)=>{byId(id).textContent=text;if(id==='enrolError')byId(id).hidden=!text;};   // no empty red box before anything is wrong
 async function post(step,body){
  // Each address is written out in full so tests/check_write_routes_have_ui.mjs can see it. A client's link page uses the portal routes.
  const url=step==='info'?(inPortal?'/portal-api/passkey/enrol/info':'/api/auth/enrol/info')
   :step==='options'?(inPortal?'/portal-api/passkey/enrol/options':'/api/auth/enrol/options')
   :(inPortal?'/portal-api/passkey/enrol/verify':'/api/auth/enrol/verify');
  const r=await fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await r.json().catch(()=>({}));
  if(!r.ok){const e=new Error(typeof data.detail==='string'?data.detail:'Something went wrong. Try again.');e.status=r.status;throw e;}
  return data;
 }
 async function start(){
  if(!token){say('enrolIntro','This page needs the sign-in link from your Admin. Open the whole link they gave you.');return;}
  if(!window.PublicKeyCredential||!navigator.credentials){say('enrolIntro','This browser cannot create a passkey. Try Chrome, Edge, Safari or Firefox on your phone or computer.');return;}
  try{
   const info=await post('info',{token});
   if(info.studio||info.project)say('enrolTitle',`Create your passkey for ${[info.studio,info.project].filter(Boolean).join(', ')}`);
   say('enrolIntro',`Hello ${info.display_name}. ${info.purpose==='recovery'?'Your old passkeys will stop working once you finish. ':''}Create a passkey on this device. You will sign in with your fingerprint, face or screen lock instead of a password.`);
   for(const id of ['enrolLabelText','enrolLabel','enrolGo'])byId(id).hidden=false;
  }catch(err){say('enrolIntro','');say('enrolError',err.message);}
 }
 byId('enrolGo').addEventListener('click',async()=>{
  const button=byId('enrolGo');if(button.disabled)return;
  say('enrolError','');button.disabled=true;
  try{
   const options=await post('options',{token});
   const credential=await navigator.credentials.create({publicKey:passkeyCreateOptions(options)});
   await post('verify',{token,credential:passkeyCreatedJson(credential),label:byId('enrolLabel').value});
   say('enrolTitle','Your passkey is ready');say('enrolIntro','Taking you in…');
   for(const id of ['enrolLabelText','enrolLabel','enrolGo'])byId(id).hidden=true;
   history.replaceState(null,'',location.pathname);
   setTimeout(()=>{location.href='/';},1200);
  }catch(err){say('enrolError',passkeyMessage(err));button.disabled=false;}
 });
 start();
})();
