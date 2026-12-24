"""The Accountant pages: Accounting and setup, Chart of accounts and Activity log.

Fictional data only. Runs the real app in-process through the Screen harness."""
import re

import pytest
from playwright.sync_api import expect

from .check_compact_forms import _fits, _shot
from .check_screens_smoke import browser  # noqa: F401 (fixture)
from .check_compact_site_forms import _screen
from .test_books_party import books as posted_books
from .test_v0914_chart_of_accounts import books

SIZES = pytest.mark.parametrize('width,height,theme', [(1280, 900, 'light'), (1280, 900, 'dark'), (390, 844, 'light'), (320, 640, 'sunlight')])


def _open(browser, admin, view, width, height, theme='light'):  # noqa: F811
    screen, page = _screen(browser, admin, width, height, view)
    page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
    return screen, page


def _checks(screen, page):
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert page.locator('#mainContent [style]:not([style=""])').count() == 0
    assert not screen.errors, sorted(screen.errors)


@SIZES
def test_the_books_open_on_the_page_and_reports_open_beside_the_list(admin, browser, width, height, theme):  # noqa: F811
    posted_books(admin)
    screen, page = _open(browser, admin, 'ledger', width, height, theme)
    expect(page.get_by_role('heading', name='Accounting and setup', exact=True)).to_be_visible()
    pane = page.locator('#uLedgerOutput')
    expect(pane.get_by_role('heading', name='Trial balance')).to_be_visible()          # no button has to be pressed first
    expect(page.locator('#uBooksSum .ui-sum')).to_be_visible()
    company = page.locator('.acb-company').bounding_box()
    assert company['width'] > company['height']                                      # the name reads across, not down
    expect(pane.locator('.acb-total')).to_contain_text('₹50,000.00')
    _shot(page, f'acc-ledger-{width}-{theme}')
    page.locator('[data-u="journals"]').click()
    expect(pane.get_by_role('heading', name='Journal register')).to_be_visible()
    expect(page.locator('.acb-index [aria-current]')).to_have_text('Journal register')
    page.wait_for_timeout(400)
    assert pane.evaluate('(e) => e.getBoundingClientRect().top < window.innerHeight * 0.6')   # what was opened is on screen, also on a phone
    _shot(page, f'acc-journals-{width}-{theme}')
    page.locator('[data-u="general-ledger"]').click()
    form = page.locator('#uGeneralLedgerForm')
    expect(form).to_be_visible()
    values = form.locator('[name=account_id] option').evaluate_all('(o) => o.map(x => x.value)')
    assert values and all(re.fullmatch(r'[1-9][0-9]*', v) for v in values)              # these were "NaN", so no ledger ever opened
    form.get_by_role('button', name='Show ledger').click()
    expect(pane.get_by_text('Closing balance')).to_be_visible()
    _shot(page, f'acc-general-{width}-{theme}')
    form.get_by_role('button', name='Cancel').click()
    expect(pane.get_by_role('heading', name='Trial balance')).to_be_visible()          # closing a page goes back to the books
    _checks(screen, page)
    page.context.close()


def test_a_form_being_filled_is_not_wiped_when_the_books_refresh(admin, browser):  # noqa: F811
    _, entity = books(admin)
    screen, page = _open(browser, admin, 'ledger', 1280, 900)
    page.locator('.acb-index summary', has_text='One-time company setup').click()
    page.locator('[data-u="setup-finance"]').click()
    page.locator('#uSetupFinanceForm [name=entity_name]').fill('Fictional Second Studio')
    page.evaluate('(id) => uBooksLoad(id)', entity)
    expect(page.locator('#uSetupFinanceForm [name=entity_name]')).to_have_value('Fictional Second Studio')
    _shot(page, 'acc-setup-1280')
    page.locator('[data-u="staff-claims"]').click()
    expect(page.get_by_text('Nobody is waiting to be paid back.')).to_be_visible()
    page.locator('[data-u="finance-pay-vendor"]').click()
    expect(page.locator('#uLedgerOutput .loading')).to_have_count(0)
    _shot(page, 'acc-pay-1280')
    _checks(screen, page)
    page.context.close()


def test_books_that_do_not_balance_say_by_how_much(admin, browser):  # noqa: F811
    _, entity = books(admin)
    screen, page = _open(browser, admin, 'ledger', 1280, 900)
    expect(page.locator('#uBooksSum .ui-sum')).to_be_visible()
    text = page.evaluate("""() => { uBooks.report = {...uBooks.report, balanced: false, total_debit_paise: 1000000, total_credit_paise: 900000};
        document.getElementById('uBooksSum').innerHTML = uBooksSumHtml(); return document.getElementById('uBooksSum').textContent; }""")
    assert 'Out by ₹1,000.00' in text and 'The books balance' not in text
    expect(page.locator('#uBooksSum .ui-sum.is-open')).to_have_count(1)
    _shot(page, 'acc-unbalanced')
    page.context.close()


def test_a_new_studio_is_told_to_set_up_its_company(admin, browser):  # noqa: F811
    screen, page = _open(browser, admin, 'ledger', 1280, 900)
    expect(page.get_by_role('heading', name='Set up your company first')).to_be_visible()
    _shot(page, 'acc-empty')
    page.get_by_role('button', name='Set up company and bank').click()
    expect(page.locator('#uSetupFinanceForm')).to_be_visible()
    _checks(screen, page)
    page.context.close()


@SIZES
def test_the_chart_shows_accounts_by_name_with_the_tools_in_one_menu(admin, browser, width, height, theme):  # noqa: F811
    books(admin)
    screen, page = _open(browser, admin, 'chart', width, height, theme)
    expect(page.locator('#coaTableBody')).to_be_visible()
    page.locator('#coaShowUnused').check()
    first = page.locator('#coaTableBody tr').first
    expect(first).to_be_visible()
    assert 'CURRENT_ASSETS' not in page.locator('#coaTableBody').inner_text()
    _shot(page, f'acc-chart-{width}-{theme}')
    expect(page.locator('[data-action="cat-tool"]').first).to_be_hidden()
    page.get_by_text('Account tools', exact=True).click()
    expect(page.locator('[data-action="cat-tool"]')).to_have_count(8)
    _shot(page, f'acc-chart-tools-{width}-{theme}')
    page.locator('[data-tool="merge"]').click()
    expect(page.locator('#catMergeForm')).to_be_visible()
    page.locator('#coaSearch').fill('no such account')
    expect(page.get_by_text('No accounts to show here.')).to_be_visible()
    _checks(screen, page)
    page.context.close()


@SIZES
def test_the_activity_log_reads_as_a_day_book(admin, browser, width, height, theme):  # noqa: F811
    books(admin)
    screen, page = _open(browser, admin, 'activity', width, height, theme)
    expect(page.locator('.ac-day h2').first).to_have_text(re.compile('^Today, '))
    words = page.locator('.ac-what').evaluate_all('(all) => all.map(x => x.firstChild.textContent).join("|")')
    assert 'proposal; untrusted' not in words and 'Asked for approval' in words
    _shot(page, f'acc-activity-{width}-{theme}')
    page.locator('.ac-find [name=q]').fill('nothing like this')
    page.locator('.ac-find [name=q]').press('Tab')
    expect(page.get_by_text('Nothing matches these filters.')).to_be_visible()
    page.get_by_role('button', name='Clear filters').click()
    expect(page.locator('.ac-row').first).to_be_visible()
    _checks(screen, page)
    page.context.close()
