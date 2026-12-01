/* Helpers shared by passkey.js (the app) and enrol.js (the one-time sign-in link page). No dependencies. */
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
