"""More places for the shared UI pieces (second pass on UI_IMPROVEMENT_PLAN.md): figure tiles roll their digits, loading states are
placeholder rows that still count as "loading", long pickers can be narrowed by typing, and every message naming a change request
gets a Review button. Fictional data only. Browser behaviour is in check_screens_smoke.py::test_more_ui_pieces_in_the_browser."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
read = lambda name: (STATIC / name).read_text(encoding='utf-8')


def test_figure_tiles_roll_through_one_shared_step_not_per_screen_edits():
    kit = read('uikit.js')
    step = kit[kit.index('function uiNumberize('):kit.index('// ----', kit.index('function uiNumberize('))]
    assert ".v-tile-value,.stat-value" in step and 'uiDigits(text' in step
    assert 'onAfterRender(() => uiNumberize())' in kit
    assert 'el.children.length' in step                    # only plain text figures are touched, never a tile with markup inside


def test_loading_states_are_placeholder_rows_that_still_carry_the_loading_class():
    kit = read('uikit.js')
    assert "function uiLoading(" in kit and "uiSkeleton(rows, label, 'loading')" in kit
    assert 'uiLoading' in read('gapkit.js') and 'uiLoading' in read('reports.js')
    assert '.ui-skel.loading{animation:none' in read('uikit.css')     # no second pulse on top of the shimmer


def test_long_pickers_are_narrowed_by_typing_and_only_where_asked():
    kit = read('uikit.js')
    assert "select[data-find]:not([data-find-on])" in kit and 'options.length < 13' in kit
    assert 'label.parentNode.insertBefore(input, label)' in kit   # outside the label, so the field keeps its own name
    for name, marker in (('reports.js', 'name="account_id" class="form-input" data-find'), ('reports.js', 'name="copy_from_id" class="form-input" data-find'),
                         ('bankfeed.js', 'name="suggested_account_id" class="form-input" data-find')):
        assert marker in read(name), (name, marker)


def test_a_message_that_names_a_change_request_gets_a_review_button():
    app = read('app.js')
    note = app[app.index('function notify('):app.index('async function openTicketReview')]
    assert "navCanOpen('tickets')" in note and "label:'Review'" in note and 'openTicketReview(id)' in note
    assert "document.querySelector('dialog[open]')" in note and 'SENSE_DRAWER.open' in note    # no button over a panel or dialog in use
    assert 'if(!action&&!error&&!pendingTicket)' in note    # an explicit button, a failure or a pending ticket is never overridden
