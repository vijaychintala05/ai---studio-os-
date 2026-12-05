"""Section G, defect 95 and the drawer: search goes to the server, the drawer opens on All, and results say what they show. Fictional data only."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')


def _read(name):
    return open(os.path.join(ROOT, name), encoding='utf-8').read()


def test_drawer_asks_the_server_and_opens_on_all():
    js = _read('chat.js')
    assert 'async function cxLoadHistory' in js
    assert "api('/api/chat/sessions?' + params.toString())" in js
    assert "state.historyFilter = 'all'; state.historyQuery = '';" in js       # defect 95
    assert 'state.historyReads' in js


def test_search_box_is_debounced_and_filters_reload():
    js = _read('chat.js')
    assert 'setTimeout(() => cxLoadHistory(), 220)' in js
    assert "a === 'cx-hfilter') { state.historyFilter = b.dataset.filter || 'all'; render(); await cxLoadHistory(); return; }" in js


def test_results_show_the_plain_sentence():
    assert '.cx-hreads{' in _read('styles.css')
