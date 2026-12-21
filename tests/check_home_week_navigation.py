"""Home dates are a labelled chart, with a separate Tasks navigation button."""
from pathlib import Path

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import browser  # noqa: F401

HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><link rel=stylesheet href=home.css>
<div id=sidebar></div><main id=fixture></main><pre id=result>WAIT</pre>
<script>
const state={view:'home',tasks:[
{status:'active',due_date:'2026-12-28'},{status:'active',due_date:'2026-12-29'},{status:'active',due_date:'2027-01-01'},
{status:'active',due_date:'2027-01-05'},{status:'active',due_date:null},{status:'done',due_date:'2026-12-29'}]};
const VIEW_DATA={}, paiseText=String, $=id=>document.getElementById(id), esc=x=>String(x), navCanOpen=()=>true, closedTaskStatuses=()=>['done'];
function render(){} function icon(){return ''}
%%SWITCH_VIEW%%
%%DELEGATED_CLICK%%
</script><script src=home.js></script><script>
const p=$('result');const ck=(v,m)=>{if(!v)throw Error(m)};
try{
state.home.data={date:'2026-12-29'};const w=homeTaskWeek();
ck(w.overdue===1&&w.week[0]===1&&w.days[3]==='2027-01-01'&&w.week[3]===1&&w.later===2&&w.total===5,'incorrect rollover counts');
$('fixture').innerHTML=homeWeekRuler(w);
const dates=[...document.querySelectorAll('.hm-day')];
ck(dates.length===8&&dates.every(d=>d.getAttribute('role')==='img'&&!d.matches('button,a,[tabindex],[data-view]')),'dated columns still imply navigation');
ck(dates[0].getAttribute('aria-label')==='1 overdue tasks'&&dates[4].getAttribute('aria-label').includes('Fri 1: 1'), 'missing date accessibility label');
dates[0].click();dates[4].click();ck(state.view==='home','chart unexpectedly navigated');
const buttons=$('fixture').querySelectorAll('button[data-view="tasks"]');
ck(buttons.length===1&&buttons[0].textContent.includes('Tasks'),'missing distinct Tasks button');
buttons[0].click();ck(state.view==='tasks','Tasks button stopped navigating');
p.textContent='PASS '+screen.width;
}catch(e){p.textContent='FAIL '+e.message}
</script>"""


@pytest.mark.parametrize('width', [360, 390])
def test_home_week_has_clear_navigation(browser, width):
    static = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
    app = (static / 'app.js').read_text()
    switch_start = app.index('function switchView(v)')
    switch_end = app.index('\nfunction optionsHtml()', switch_start)
    listener = next(line for line in app.splitlines()
                    if "let b=e.target.closest('[data-view],[data-action],[data-prompt]')" in line)
    nav = listener.split('if(b.dataset.prompt)', 1)[0] + '});'
    source = (HTML.replace('%%SWITCH_VIEW%%', app[switch_start:switch_end])
              .replace('%%DELEGATED_CLICK%%', nav)
              .replace('<script src=home.js></script>', '<script>' + (static / 'home.js').read_text() + '</script>')
              .replace('<link rel=stylesheet href=home.css>', '<style>' + (static / 'home.css').read_text() + '</style>'))
    with browser.new_context(viewport={'width': width, 'height': 820}, has_touch=True, is_mobile=True) as ctx:
        page = ctx.new_page()
        page.set_content(source)
        expect(page.locator('#result')).to_have_text(f'PASS {width}')
