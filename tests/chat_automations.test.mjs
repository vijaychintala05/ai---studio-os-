import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../studioos/static/app.js', import.meta.url),'utf8');
const markup = source.slice(source.indexOf('const brief=data.briefing;'),source.indexOf('const briefing=brief?'));
const actions = source.slice(source.indexOf("if(a==='ask-auto-pause'"),source.indexOf("if(a==='retry-ask-studio-brief'"));
const flow = {job:'ask_auto_leave',scope:'Fictional leave',server_enabled:true,paused:false,ready:true,
  schedule:'Every 15 minutes',recipient:'<fictional>',can_retry:true,runs:[{on:'2027-01-14',outcome:'failed'}]};

test('automation panel shows retry only to the reviewer and escapes the recipient',()=>{
  const render = row => runInNewContext(markup+'\nautomationPanel',{
    data:{briefing:{automations:[row]}},esc:v=>String(v).replaceAll('<','&lt;')
  });
  assert.match(render(flow),/Retry/);
  assert.match(render(flow),/&lt;fictional>/);
  assert.doesNotMatch(render({...flow,can_retry:false}),/ask-auto-run/);
  assert.doesNotMatch(render({...flow,can_retry:false,server_enabled:false}),/ask-auto-pause/);
});

test('pause and retry use only the selected settings and scheduler paths',async()=>{
  const calls=[];
  const state={aiExperience:{briefing:{automations:[flow]}}};
  async function click(a,job,paused){
    await runInNewContext('(async()=>{'+actions+'})()',{
      state,a,b:{dataset:{job,paused}},withBusyButton:(_,msg,fn)=>fn(),render(){},notify(){},
      api:async(path,options)=>{if(!options)return state.aiExperience;calls.push([path,options.method,options.body]);return {outcome:'clear'};}
    });
  }
  await click('ask-auto-pause',flow.job,'false');
  await click('ask-auto-pause',flow.job,'true');
  await click('ask-auto-run',flow.job);
  await click('ask-auto-run','other_job');
  assert.deepEqual(calls,[
    ['/api/settings/all/chat_auto_leave_paused','PUT','{"value":true}'],
    ['/api/settings/all/chat_auto_leave_paused','PUT','{"value":false}'],
    ['/api/rhythm/run/ask_auto_leave','POST',undefined]
  ]);
});
