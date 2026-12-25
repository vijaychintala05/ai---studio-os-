import pytest
from playwright.sync_api import expect
from tests.check_screens_smoke import Screen,browser
from tests.test_sitework import site as fictional_site,home

@pytest.mark.parametrize('width',[360,390])
def test_browser_timeout_after_saved_report(fictional_site,browser,width):
    sup,pid=fictional_site['sup'],fictional_site['pid']
    note='Fictional report saved before browser times out'
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,sup,timeout=20000,wait_until='domcontentloaded');p=s.page
        s.open_view('sitework')
        p.locator('[data-sw="new-report"]').tap()
        expect(p.locator('#swSheet[open]')).to_be_visible()
        p.get_by_label('Work done',exact=True).fill(note);p.get_by_label('How many',exact=True).fill('3');p.get_by_label('Work planned',exact=True).fill('Fictional next step')
        p.evaluate("""() => {
          const real=window.fetch.bind(window);
          window.__f18Committed=false; window.__f18Aborted=false;
          window.fetch=async function(input,init) {
            const path=new URL(typeof input==='string'?input:input.url,location.href).pathname;
            if(path!='/api/site/save'||init?.method!=='POST'||window.__f18Committed) return real(input,init);
            const response=await real(input,init);
            if (!response.ok) return response;
            window.__f18Committed=true;
            await new Promise((resolve,reject)=>{
              const fail=()=>{window.__f18Aborted=true;reject(new DOMException('Aborted','AbortError'));};
              if(init.signal.aborted) fail(); else init.signal.addEventListener('abort',fail,{once:true});
            });
          };
        }""")
        p.get_by_role('button',name='Save report',exact=True).tap()
        p.wait_for_function('() => window.__f18Committed')
        before=home(sup,pid)['project']['reports']
        assert len(before)==1 and note in before[0]['note']
        p.wait_for_function('() => window.__f18Aborted',timeout=35000)
        expect(p.locator('#swSheet[open]')).to_have_count(0,timeout=20000)
        expect(p.get_by_text('Saved on phone · 1 waiting',exact=True).first).to_be_visible(timeout=20000)
        p.get_by_role('button',name='Send now',exact=True).first.tap()
        p.wait_for_function('async () => (await outboxFor(state.user.id)).length === 0',timeout=20000)
        p.wait_for_function('() => !outboxBusy',timeout=20000)
        p.wait_for_timeout(350)
        states=p.locator('#outboxChip').evaluate_all('(els)=>els.map(e=>({hidden:e.hidden,text:e.innerText}))')
        print(width,'outbox chip states',states,flush=True)
        after=home(sup,pid)['project']['reports']
        assert len(after)==1 and after[0]['id']==before[0]['id'] and note in after[0]['note']
        expect(p.get_by_role('button',name='Daily report Sent today')).to_be_visible()
        print(width,'native timeout queued on phone and replayed exactly one saved report',flush=True)
        assert not any(not c['hidden'] for c in states), 'Queue cleared but stale waiting notice remains visible'
