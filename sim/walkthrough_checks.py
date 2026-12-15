"""Browser regressions used by check_inbox_browser.py with its disposable server."""

# A populated row for each narrow table seen during the walkthrough. Use the actual
# shared table styles, without depending on a posted invoice or accounting period.
TABLES = {
    "All bills": "Bill date|Supplier and bill|Status|Amount|Still owed|Details",
    "Contacts": "Name|Type|GSTIN / State|Supplier statement PDF",
    "Invoices": "Invoice|Client|Date|Due date|Total|Still owed|Status|Actions",
    "Receipts": "Date|Client|For|Reference|Amount|PDF",
    "Chart": "Account|Type|Debit|Credit|Balance",
    "Plan": "Task|Status|Due|Slipped|Blocked by",
    "Trial Balance": "Account|Open Dr|Open Cr|Period Dr|Period Cr|Closing Dr|Closing Cr",
    "Project Profit": "Project|Income|COGS|Gross profit|Expenses|Net profit",
    "Supplier ageing": "Supplier|Not due yet|1–30 days|31–60 days|61–90 days|Over 90 days|Total",
    "Sales by client": "Client|Sales|Credits|Net sales|Tax|Total|Received|Still owed",
    "Purchases by supplier": "Supplier|Bills|Credits|Net purchases|Paid|Still owed",
    "GSTR-1": "Number|Date|Client|GSTIN|Taxable|Total",
    "HSN": "HSN / SAC|Rate|Quantity|Taxable|CGST|SGST|IGST",
    "Client invoices": "Invoice|Date|Due date|Total|Still owed|Status|Actions",
    "Client payments": "Reference|Date|Invoice|Amount|TDS",
    "Supplier activity": "Date|Item|Details|Billed|Paid or credited|Balance",
    "Supplier invoices": "Invoice|Bill|Paid|Owed|Due|Actions",
}


def narrow_tables(page):
    page.set_viewport_size({"width": 360, "height": 844})
    failures = []
    for name, headers in TABLES.items():
        cells = headers.split("|")
        values = ["998391" if name == "HSN" else "Orchard Trading", "15 Dec 2026"]
        values += ["₹17,700.00"] * (len(cells) - 2)
        head = "".join(f"<th>{h}</th>" for h in cells)
        row = "".join(f'<td class="{"num" if i >= 2 else ""}">{v}</td>'
                      for i, v in enumerate(values))
        page.evaluate("""html => openSenseDrawer('Review', '', html)""",
                      f'<div class="w-table-wrap"><table class="w-table"><thead><tr>{head}</tr>'
                      f'</thead><tbody><tr>{row}</tr></tbody></table></div>')
        table = page.locator("#senseDrawerBody table")
        if table.evaluate("""t => {
            for (const cell of t.querySelectorAll('th,td')) {
                for (const m of cell.textContent.matchAll(/[a-z0-9]{4,}/ig)) {
                    const range = new Range()
                    range.setStart(cell.firstChild, m.index)
                    range.setEnd(cell.firstChild, m.index + m[0].length)
                    if (range.getClientRects().length > 1) return true
                }
            }
            return t.parentNode.scrollWidth > t.parentNode.clientWidth &&
                   getComputedStyle(t.parentNode).overflowX !== 'auto'
        }"""):
            failures.append(name)
    page.evaluate("() => openSenseDrawer('Contacts', '', senseContactsBodyHtml())")
    if not page.locator("#senseContactSearch").evaluate("e => e.labels.length > 0"):
        failures.append("Contacts search label")
    page.evaluate("closeSenseDrawer()")
    return failures


def review_checks(page):
    return page.evaluate("""() => {
        const failures = [];
        const check = (name, ok) => { if (!ok) failures.push(name); };
        const text = html => {
            const root = document.createElement('div');
            root.innerHTML = html;
            return root.textContent;
        };
        const date = '2026-12-15';
        const pretty = '15 Dec 2026';
        const quotes = salesRegisterTableHtml({tab:'quotes', options:{today:date, clients:[], projects:[]},
            quotes:[{id:1,quote_number:'Q1',version:1,valid_until:date,total_paise:100}]});
        check('Quote validity', text(quotes).includes(pretty));
        const original = state.gk;
        try {
            const month = peMonthNow();
            state.gk = {ui:{peLeaveSection:'requests'},data:{
                'pe:requests':{value:{mine:[{kind:'leave',from_date:date,to_date:date}]}},
                ['pe:team:'+month]:{value:null},['pe:leave:'+state.user.id+':'+month]:{value:null}
            }};
            check('Leave dates', text(peLeaveView()).split(pretty).length === 3);
        } finally { state.gk = original; }
        check('Attendance', text(peAttendance({days:[{date,weekday:'Tue'}]})).includes(pretty));
        const review = (item_type,data,display_values={}) => {
            const root = document.createElement('div');
            root.innerHTML = proposedValues({item_type,display_values},data);
            return [...root.querySelectorAll('dt,dd')].map(el=>el.textContent);
        };
        const task = review('update_task',{title:'Check',description:'Lobby',status:'open',
            visibility:'project',review_requirement:'none',estimated_minutes:150,task_type:'general'});
        const project = review('create_project',{client:'',client_id:1,contract_status:'not_decided',
            budget_status:'not_decided',start_date:date},{client_id:'Sample'});
        check('Review date', project.includes(pretty));
        check('Project client', project.filter(x=>x==='Client').length===1 && project.includes('Sample'));
        check('Task title', task.includes('Task title') && task.includes('Description'));
        check('Task status', task.includes('Not started'));
        check('Visibility', task.includes('Project team'));
        check('Review requirement', task.includes('No review required'));
        check('Contract and budget', project.filter(x=>x==='Not decided').length===2);
        check('Chart',review('finance_install_chart',{standard:'india_interiors'}).includes('Indian interiors and turnkey projects'));
        check('Account type',review('finance_open_account',{account_type:'accounts_receivable'}).includes('Accounts receivable'));
        const bill = review('finance_direct_bill',{supply_type:'intra',tds_paise:1200,rcm_kind:'',tds_section:'',po_id:null});
        check('Supply',bill.includes('Intra-state (CGST + SGST)'));
        check('TDS amount',bill.includes('TDS (₹)') && bill.includes('₹12'));
        const invoice = review('sales_invoice',{ar_account_id:1,cgst_account_id:2,quote_id:3},
            {ar_account_id:'Mango',cgst_account_id:'Output CGST',quote_id:'QT1'});
        check('Account labels',invoice.includes('Accounts receivable') && invoice.includes('CGST account'));
        check('Document numbers',invoice.includes('Quote number') && review('sales_receipt',
            {invoice_id:1},{invoice_id:'INV1'}).includes('Invoice number'));
        const supplier = review('create_vendor',{gst_treatment:'unregistered',bank_ifsc:'',bank_masked_number:''});
        check('GST treatment',supplier.includes('Unregistered Business') && review('create_client',
            {gst_treatment:'unregistered'}).includes('Unregistered / Individual'));
        check('Bank fields',supplier.includes('Bank IFSC') && supplier.includes('Bank account (last digits only)'));
        check('Bill labels',bill.includes('Reverse charge') && bill.includes('TDS section') && bill.includes('Purchase order'));
        check('Estimated effort',task.includes('2 h 30 min'));
        check('Empty field',review('create_client',{phone:''}).includes('—'));
        check('Task type',task.includes('General'));
        return failures;
    }""")


def contact_format_checks(page):
    """Check all six form renderers in Chromium, including lower-case and optional values."""
    return page.evaluate("""() => {
        const failures = [];
        const cases = {
            gstin: ['29abcde1234f1z5', '29ABCDE1234F1X5'],
            pan: ['abcde1234f', 'ABCDE12345'],
            phone: ['9876543210', '1234567890'],
            state_code: ['09', 'AA'],
            bank_ifsc: ['hdfc0001234', 'HDFC1001234'],
            bank_masked_number: ['XXXX1234', '12345']
        };
        for (const kind of ['client', 'vendor']) {
            const after = {name: 'Fictional', gst_treatment:'unregistered'};
            for (const key in cases) if (kind==='vendor' || !key.startsWith('bank_')) after[key]='';
            const plan = withContactFields({item_type:'create_'+kind}, itemFieldPlan(after));
            const forms = {
                create: kind==='client' ? senseClientFormHtml() : bkVendorFormHtml(),
                edit: bkPartyEditForm({id:1,kind,...after}),
                inbox: itemEditorMarkup(plan)
            };
            for (const [screen,html] of Object.entries(forms)) {
                const root = document.createElement('div');
                root.innerHTML = html;
                for (const [key,[good,bad]] of Object.entries(cases)) {
                    if (!(key in after)) continue;
                    const control = root.querySelector('[name='+key+']');
                    if (!control || !['',good,bad].every(value => {
                        control.value = value;
                        return control.checkValidity() === (value !== bad);
                    })) failures.push([kind,screen,key].join(' '));
                }
            }
        }
        return failures;
    }""")
