"""Section F, defects 78, 80, 85: one word for a change request, the offline flag, the brief's My work button. Fictional data only."""
import glob
import os

STATIC = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')


def test_no_visible_ticket_wording_in_the_screens():
    offenders = []
    for path in glob.glob(os.path.join(STATIC, '*.js')):
        text = open(path, encoding='utf-8').read()
        if 'Ticket #' in text:
            offenders.append(os.path.basename(path))
    assert offenders == []                                                   # 78


def test_offline_flag_is_admin_only_and_relabelled():
    js = open(os.path.join(STATIC, 'app.js'), encoding='utf-8').read()
    assert "function flagForRole(f){return /offline interpreter/i.test(String(f))?'Read without AI':f}" in js
    assert 'isAdmin()||!/offline interpreter/i.test(f)' in js               # 80


def test_brief_card_has_open_my_work():
    assert 'Open My work' in open(os.path.join(STATIC, 'chat.js'), encoding='utf-8').read()   # 85
