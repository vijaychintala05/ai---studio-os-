"""Decision cards (one waiting item at a time, used on Timesheets) and phone bottom sheets (the side panel and the create/edit
dialogs). Fictional data only. Browser behaviour is in check_screens_smoke.py::test_decision_cards_and_phone_sheets_in_the_browser."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
read = lambda name: (STATIC / name).read_text(encoding='utf-8')


def test_decision_cards_are_one_shared_piece_and_timesheets_uses_it():
    kit = read('gapkit.js')
    assert 'function gkDecisionCards(' in kit and 'function gkDecided(' in kit
    assert 'your decision</strong>' in kit and "event.key !== 'j' && event.key !== 'k'" in kit
    assert 'gkDecisionCards' in read('timework.js') and "gkDecided('tw:sheets', id)" in read('timework.js')
    assert '.gk-dcard' in read('uikit.css')


def test_a_decision_is_still_a_change_request_the_card_only_folds_away():
    work = read('timework.js')
    decide = work[work.index('async function twDecide('):work.index("gkScreen('timesheets'")]
    assert decide.index('await twPropose(kind, data)') < decide.index("gkDecided('tw:sheets', id)")   # folds away only after the request is sent


def test_the_side_panel_and_dialogs_become_bottom_sheets_on_phones():
    assert 'id="senseDrawerHandle"' in read('index.html')
    kit = read('uikit.js')
    for name in ('function uiSheetSet(', 'function uiSheetReset(', 'uiSheetGestures'):
        assert name in kit
    assert "uiSheetReset(kind === 'ask')" in read('sense_ux.js')
    css = read('sense.css') + read('uikit.css')
    assert '.sense-drawer.is-full' in css and 'translateY(100%)' in css and 'dialog.modal' in css and '@keyframes ui-sheet-up' in css
