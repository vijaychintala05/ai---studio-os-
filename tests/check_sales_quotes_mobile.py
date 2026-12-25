"""Quotes stay readable as cards on narrow screens and as a table on desktop."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401


@pytest.mark.parametrize('width', [360, 390, 1280])
def test_sales_quote_layout_with_long_synthetic_values(admin, browser, width, tmp_path):  # noqa: F811
    # Render through the actual Sales entry point, substituting only response values
    # in this browser context so no business records are created or read.
    with browser.new_context(viewport={'width': width, 'height': 900}, has_touch=width < 500,
                             is_mobile=width < 500, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        original_fetch = page.evaluate("""() => {
          const original = window.fetch.bind(window);
          window.fetch = async (input, init) => {
            const url = String(input);
            if (url.includes('/api/sales/options')) return new Response(JSON.stringify({
              today: '2026-12-09', companies: [{id: 1, name: 'Fictional Studio'}],
              clients: [{id: 2, name: 'FictionalClientWithAnExtremelyLongUnbrokenNameThatMustWrapAtNarrowWidths0123456789'}],
              projects: [{id: 3, name: 'FictionalResidentialRedevelopmentProjectWithAnExtremelyLongUnbrokenTitle0123456789'}]
            }), {headers: {'content-type': 'application/json'}});
            if (url.includes('/api/sales/quotes')) return new Response(JSON.stringify({quotes: [
              {id: 11, quote_number: 'FICT-QUOTE-2026-VERY-LONG-REFERENCE-000042', client_id: 2, project_id: 3,
               version: 12, valid_until: '2026-12-31', total_paise: 650000000, accepted: false,
               invoice_id: 21, invoice_number: 'FICT-INVOICE-2026-LONG-LINKED-REFERENCE-000987'},
              {id: 12, quote_number: 'FICTDRAFT2026WITHANEXTREMELYLONGUNBROKENREFERENCE000043', client_id: 2, project_id: 3,
               version: 2, valid_until: '2026-12-30', total_paise: 650000000, accepted: false}
            ]}), {headers: {'content-type': 'application/json'}});
            if (url.includes('/api/sales/invoices')) return new Response(JSON.stringify({invoices: []}), {headers: {'content-type': 'application/json'}});
            if (url.includes('/api/sales/summary')) return new Response(JSON.stringify({credit_notes: [], pending_drafts: [],
              open_quotes_paise: 0, unpaid_paise: 0, collected_paise: 0, collected_month_paise: 0, unallocated_advance_paise: 0}),
              {headers: {'content-type': 'application/json'}});
            return original(input, init);
          };
          return true;
        }""")
        assert original_fetch
        screen.open_view('sales')
        expect(page.locator('.sales-quote-row')).to_have_count(2)
        if width < 500:
            expect(page.locator('.sales-quote-row').first).to_have_css('display', 'grid')
            page.get_by_role('button', name='Expired').click()
            expect(page.get_by_text('No quotes match your search or filter.')).to_be_visible()
            page.get_by_role('button', name='All').click()
            page.get_by_role('button', name='Open', exact=True).click()
            expect(page.locator('.sales-quote-row')).to_have_count(1)
            page.get_by_role('button', name='All').click()
            results = page.evaluate("""() => ({width: innerWidth, docWidth: document.documentElement.scrollWidth,
              filters: [...document.querySelectorAll('[data-sales-filter]')].map(b => ({text:b.textContent.trim(),
                left:b.getBoundingClientRect().left, right:b.getBoundingClientRect().right})),
              rowText: [...document.querySelectorAll('.sales-quote-row')].map(r => r.innerText),
              amount: (() => { const el=document.querySelector('.sales-quote-row .sales-quote-total');
                const range=document.createRange(); range.selectNodeContents(el);
                return {text:el.textContent, lines:new Set([...range.getClientRects()].filter(r=>r.width>0).map(r=>Math.round(r.top))).size,
                  top:el.getBoundingClientRect().top, left:el.getBoundingClientRect().left, right:el.getBoundingClientRect().right}; })(),
              statusTag: document.querySelector('.sales-quote-status-mobile .tag')?.textContent,
              invoiceRef: document.querySelector('.sales-quote-invoice-ref')?.textContent,
              desktopStatusVisible: getComputedStyle(document.querySelector('.sales-quote-status-desktop')).display !== 'none',
              invoiceButton: document.querySelector('[data-dp-open][data-dp-id="21"]')?.getAttribute('data-dp-title')})""")
            assert results['docWidth'] <= width, results
            assert all(f['left'] >= 0 and f['right'] <= width for f in results['filters']), results
            assert 'FICT-QUOTE-2026-VERY-LONG-REFERENCE-000042' in results['rowText'][0]
            assert results['invoiceButton'] == 'FICT-INVOICE-2026-LONG-LINKED-REFERENCE-000987'
            assert results['amount']['text'] == '₹65,00,000', results
            assert results['amount']['lines'] == 1, results
            assert '\u200b' not in results['amount']['text']
            assert results['statusTag'] == 'Invoiced', results
            assert results['invoiceRef'] == 'FICT-INVOICE-2026-LONG-LINKED-REFERENCE-000987', results
            assert '\u200b' not in results['invoiceRef'] and '\u200b' not in results['statusTag']
            assert results['desktopStatusVisible'] is False
            assert results['amount']['top'] < page.locator('.sales-quote-invoice-ref').bounding_box()['y']
            assert page.locator('.sales-quote-status-mobile .tag').bounding_box()['y'] < page.locator('.sales-quote-invoice-ref').bounding_box()['y']
            assert 'Invoiced' in results['rowText'][0] and results['amount']['text'] in results['rowText'][0]
            assert 'Open' in results['rowText'][1]
            assert 'FICTDRAFT2026WITHANEXTREMELYLONGUNBROKENREFERENCE000043' in results['rowText'][1]
            assert 'FictionalClientWithAnExtremelyLongUnbrokenName' in results['rowText'][0]
            page.evaluate("document.documentElement.style.fontSize='20px'")
            larger = page.evaluate("""() => ({width:innerWidth, docWidth:document.documentElement.scrollWidth,
              amountText:document.querySelector('.sales-quote-total').textContent,
              lines:(()=>{const el=document.querySelector('.sales-quote-total'),r=document.createRange();r.selectNodeContents(el);
                return new Set([...r.getClientRects()].filter(x=>x.width>0).map(x=>Math.round(x.top))).size;})(),
              longTexts:['.sales-quote-number','.sales-quote-client','[data-label="Project"]','.sales-quote-invoice-ref']
                .map(selector=>{const el=document.querySelector(selector),r=document.createRange();r.selectNodeContents(el);
                  const rects=[...r.getClientRects()].filter(x=>x.width>0);return {text:el.textContent,rects:rects.map(x=>({left:x.left,right:x.right}))};})})""")
            assert larger['docWidth'] <= width and larger['amountText'] == '₹65,00,000' and larger['lines'] == 1, larger
            assert all(item['rects'] and all(r['left'] >= 0 and r['right'] <= width for r in item['rects']) for item in larger['longTexts']), larger
            assert all('\u200b' not in item['text'] for item in larger['longTexts']), larger
            page.evaluate("document.documentElement.style.fontSize=''")
            page.locator('.sales-quote-row').first.get_by_text('More', exact=True).click()
            expect(page.get_by_role('link', name='Open PDF').first).to_have_attribute('href', '/api/sales/quotes/11/pdf')
            if width == 360:
                page.screenshot(path=tmp_path / 'quote-mobile-360.png', full_page=True)
                page.get_by_role('button', name='View invoice').click()
                expect(page.locator('.dp-sheet')).to_be_visible()
        else:
            expect(page.locator('.sales-quote-table table thead')).to_be_visible()
            expect(page.locator('.sales-quote-row')).to_have_count(2)
            assert page.evaluate('document.documentElement.scrollWidth') <= width
            expect(page.locator('.sales-quote-status-desktop .tag').first).to_have_text('Invoiced · FICT-INVOICE-2026-LONG-LINKED-REFERENCE-000987')
            expect(page.locator('.sales-quote-status-mobile')).to_be_hidden()
            page.screenshot(path=tmp_path / 'quote-desktop-1280.png', full_page=True)
        assert not screen.errors, sorted(screen.errors)
