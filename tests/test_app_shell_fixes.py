"""Section H, screen fixes 1, 2 and 11: new project stays on Projects; amber button text; light muted contrast. Fictional data only."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')


def _read(name):
    return open(os.path.join(ROOT, name), encoding='utf-8').read()


def test_new_project_without_a_company_stays_on_projects():
    js = _read('projectpanel.js')
    assert "A project needs a company. Set up your company first?" in js
    block = js[js.index('if (!companies.length)'):js.index('if (!companies.length)') + 500]
    assert "switchView('ledger')" in block and "askConfirm(" in block
    assert block.index("askConfirm(") < block.index("switchView('ledger')")


def test_amber_button_uses_dark_text():
    assert re.search(r'\.btn-accent\{[^}]*color:#1B1C1E', _read('sense.css'))


def test_light_secondary_text_meets_contrast():
    tokens = _read('tokens.css')
    assert '--muted:#5C5950' in tokens and '--text-secondary:#5C5950' in tokens
