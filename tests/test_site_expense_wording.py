"""Finding 51 (owner decision: the owner may approve their own expense): the form must not say otherwise."""
from pathlib import Path

APP = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'app.js').read_text(encoding='utf-8')


def test_site_expense_form_wording_matches_the_approval_rule():
    assert "'<p class=\"muted\">Paid by '" not in APP                 # the company is not who paid when someone pays personally
    assert 'Company: ' in APP
    assert 'Someone else approves the expense before it is saved.' not in APP
    assert 'the owner can approve their own' in APP
