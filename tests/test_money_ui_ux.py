"""Verify Money tab UI/UX improvements, button usability, accessibility, and strict CSP."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
MONEY_JS = (
    'books.js',
    'sales.js',
    'bankfeed.js',
    'reports.js',
    'monthend.js',
    'attachments.js',
    'period.js',
    'findetail.js',
    'taxrules.js',
    'chart.js',
    'universal.js',
)


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding='utf-8')


def test_money_stylesheet_wired_and_accessible():
    html = _read('index.html')
    assert '/static/money.css' in html
    css = _read('money.css')
    assert ':focus-visible' in css
    assert 'prefers-reduced-motion' in css
    assert 'min-height:44px' in css
    assert 'tabular-nums' in css
    assert '.money-action-bar' in css
    assert '.money-row-actions' in css


def test_money_scripts_keep_strict_csp():
    for name in MONEY_JS:
        js = _read(name)
        assert 'style="' not in js, f'inline style found in {name}'
        assert 'onclick=' not in js, f'inline onclick found in {name}'
        assert 'onchange=' not in js, f'inline onchange found in {name}'


def test_books_sales_banking_reports_ledger_usability_hooks():
    books = _read('books.js')
    assert 'data-bk="close-panel"' in books
    assert 'class="money-action-bar"' in books
    assert 'aria-pressed="${ap === \'bill\'}"' in books
    assert 'class="money-split-grid"' in books
    assert 'class="money-meta-grid"' in books

    sales = _read('sales.js')
    assert 'class="money-toolbar"' in sales
    assert 'class="sbar"' in sales                 # search and status share the app's one filter row
    assert 'class="money-row-actions"' in sales
    assert 'class="money-total-bar"' in sales

    bankfeed = _read('bankfeed.js')
    assert 'money-amt-in' in bankfeed and 'money-amt-out' in bankfeed
    assert 'aria-pressed="${Boolean(state.bf.importOpen)}"' in bankfeed
    assert 'class="bf-line-head"' in bankfeed

    reports = _read('reports.js')
    assert 'class="money-utility-actions"' in reports
    assert 'class="money-result-box"' in reports
    assert '<th class="num">Income</th>' in reports

    universal = _read('universal.js')
    # The ledger's actions stay grouped. Since the 25-button wall was trimmed, the groups are "Pay" and "See the books",
    # and the rarer reports and the books check sit under "More reports".
    assert '>Pay</div>' in universal
    assert '>See the books</div>' in universal
    assert 'More reports</summary>' in universal and 'data-u="integrity"' in universal

    attachments = _read('attachments.js')
    assert "gkButton('close', 'Close')" in attachments

    findetail = _read('findetail.js')
    assert 'class="money-subcard"' in findetail
    assert "'close-bill'" in findetail

    chart = _read('chart.js')
    assert '<th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th>' in chart
