# Where StudioOS would still fall short of Zoho Books (after the chart of accounts plan)

> **Status:** research only. No code, schema or data has been changed. Written 13 Dec 2026 against `main` at
> `27b5cc9` (VERSION 0.32.0).
>
> **How it was checked:**
> - Zoho side: Zoho Books' own India help pages, read in full as Markdown from `zoho.com/in/books/help/*.md`.
> - StudioOS side: read from the code. Nothing was run.
> - Assumption: everything in `CHART_OF_ACCOUNTS_PLAN.md` is built first. This report is only about what is **still** missing after that.

Each item is marked:
- **Gap:** Zoho has it, StudioOS does not.
- **Partly:** StudioOS has a smaller version.
- **By design:** StudioOS is deliberately different because of its approval and history rules. Not a bug, but users coming from Zoho will feel it.

**Fit** says how much it matters for an interior design and turnkey firm in India:
- ★★★ = used weekly
- ★★ = used monthly or at year end
- ★ = rarely

---

## 1. The biggest gaps, in one list

| # | Gap | Area | Fit |
|---|---|---|---|
| 1 | One bank line can only match **one** journal, and the reverse (database unique on both sides). A single bank payment that settles three bills, or three receipts banked together, cannot be matched. | Banking | ★★★ |
| 2 | A bank import is already one ticket (one item per line), but every match and every categorisation still needs a separate draft and approval; there is no "approve all suggested". Zoho clears a month of recognised lines in one step. *(Corrected: an earlier version said each line needed its own ticket.)* | Banking (by design, but too heavy) | ★★★ |
| 3 | Bank statement import is **CSV only**. Zoho also reads PDF, XLS, OFX, QIF and CAMT.053, plus auto-forwarded bank emails and live bank feeds. | Banking | ★★★ |
| 4 | No period reconciliation ("closing balance per bank = cleared amount, difference zero, Reconcile"). StudioOS has a Bank Reconciliation Statement report and line-by-line matching, but no reconciled period to close. | Banking | ★★★ |
| 5 | No report comparisons (this period vs last, project vs project), no cash basis, no saved custom reports, no scheduled emailed reports, no PDF of financial reports. | Reports | ★★★ |
| 6 | No **reporting tags** (extra dimensions such as site, studio branch, designer or work type). Only `project_id` is a dimension on ledger lines. | Reports and recording | ★★ |
| 7 | No **fixed assets register** with depreciation. Today it is only a chart type, and the chart report itself says depreciation is "not covered". | Accountant | ★★ |
| 8 | No GSTR-2B import and reconciliation. ITC eligibility takes a manual `gstr2b_matched` flag (`tax_engine.py:61`). | Tax | ★★★ |
| 9 | No reverse charge on expenses or bills (GST under RCM: legal fees, GTA transport, unregistered purchases above limits). | Expense recording and tax | ★★ |
| 10 | Missing expense reports: by category, by employee, by project or client, billable expense details, expense details. | Reports | ★★★ |

---

## 2. Reports

**What StudioOS has** (`books_routes.py:1163–1548`, `static/reports.js`):
- Profit & Loss, Balance Sheet, Cash Flow, Trial Balance;
- Project Profit;
- Clients owe and You owe (ageing);
- Sales by client, Purchases by supplier;
- GSTR-1, GSTR-3B, TDS Register, Budget vs Actual;
- CSV export;
- per-account ledger, journal list, client and supplier statements (PDF).

P&L and Cash Flow can be filtered by project.

| Zoho feature (help page) | StudioOS after the plan | Mark | Fit |
|---|---|---|---|
| **Compare** with previous period or year, with projects or with reporting tags (P&L, Balance Sheet, Cash Flow) | One period, one project at a time | Gap | ★★★ |
| **Report basis: cash or accrual** (P&L, Balance Sheet). Journals can be "cash only" or "accrual only" | Accrual only | Gap | ★★ |
| Month-to-date, quarter-to-date and year-to-date presets; financial-year aware | Free dates | Partly | ★★ |
| **Show or hide columns, filter accounts, save as custom report** | Fixed layouts | Gap | ★★ |
| **Custom reports:** account groups, text rows, **formula rows**, layout, sharing per user | None | Gap | ★ |
| **Schedule reports** by email; weekly summary email | None for reports. The daily rhythm summaries exist, but not money reports | Gap | ★★ |
| **PDF and print layouts** for reports (organisation details, generated date, table design) | CSV only for reports; PDFs only for documents and statements | Gap | ★★ |
| **Report access per role and per report**; share a report with a user | Role-wide (`BOOKS_ROLES`) | Partly | ★ |
| **Chart view** of reports | Dashboards exist (`insights`), not tied to these reports | Partly | ★ |
| **Click any account in a report to open its details** | Ledger per account exists. Drill-down from each report line is not wired everywhere | Partly | ★★★ |
| **Business Performance Ratios** (current, acid test, gross and net profit, debt, debt-to-equity, receivable turnover, operating cost) with dashboards | None | Gap | ★ |
| **Cash Flow Forecasting** from recurring invoices, bills, journals and expenses, with assumptions | None. Recurring templates exist (`FinanceRecurringEntry`) and could feed it | Gap | ★★ |
| **Movement of Equity** | None | Gap | ★ |
| **Horizontal (T-format) P&L and Balance Sheet** (Indian CAs often ask for this) | None | Gap | ★★ |
| **13th-month adjustment journals** and 13th-month Trial Balance (year-end adjustments kept apart from March) | None | Gap | ★ |
| **Detailed General Ledger** (all accounts, opening and closing, every line), Day Book, Journal Report, Account Type Summary | Per-account ledger and journal list only | Partly | ★★ |
| **Activity Logs and Audit Trail** report (who changed what; versions of each record; Personally Identifiable Information changes) | The append-only audit chain exists (`chain.py`). No report screen for it | Partly | ★★ |
| **Expenses by category, employee, project or customer; billable expense details** | None (expenses can be listed, not summarised) | Gap | ★★★ |
| **Customer and vendor balance summary; invoice, bill and quote details; payments received; time to get paid; refund history; credit note details** | Ageing, statements and sales summary only | Partly | ★★ |
| **TDS receivables summary** (TDS deducted by clients) | TDS register (payable side) | Partly | ★★ |
| **Budgets:** monthly, quarterly or half-yearly periods; pre-fill from last year's actuals; auto-fill by fixed amount or percentage; balance sheet and cash flow budgets; clone | Account budgets and budget vs actual exist (`FinanceAccountBudget`) | Partly | ★★ |

---

## 3. Recording expenses

**What StudioOS has** (`FinanceExpense`, `expense_lines.py`, `expense_billing.py`, `staff_reimbursements.py`, `site_expense.py`):
- itemised lines with GST (`tax_mode`, `tax_paise`, place of supply);
- billable to a client with mark-up;
- supplier invoice number;
- project, receipt document and expense categories;
- staff reimbursements, petty cash;
- recurring templates;
- chat and receipt reading (AI).

These are strong for a design firm, and in places ahead of Zoho: the chat can take a sentence, and the AI reads receipts.

| Zoho feature | StudioOS | Mark | Fit |
|---|---|---|---|
| **Reverse charge** tick on an expense or bill, with the RCM liability and ITC posted | None | Gap | ★★ |
| **GST treatment per vendor on the expense** (registered, composition, unregistered, overseas) | Tax profile per party exists (`party_tax_profiles`); not applied per expense | Partly | ★★ |
| **Mileage expenses:** distance or odometer, rate by date, vehicles, default mileage account | None. Site travel is common in this business | Gap | ★★ |
| **Employee on an expense** (not only for reimbursement) and the "Expenses by Employee" report | Submitter is recorded; reimbursement is separate | Partly | ★★ |
| **Expense statuses:** non-billable, unbilled, invoiced, reimbursed, with filters | Billable flag and invoicing exist. No status view | Partly | ★★ |
| **Convert an expense into an invoice** | Unbilled expenses can be added to an invoice | Has it | — |
| **Import expenses** from CSV or XLS (25 MB), with saved mapping | None (only legacy migration) | Gap | ★ |
| **Clone expense; bulk actions; custom views; rearrange columns; export current view** | Views engine exists; clone and bulk are not on expenses | Partly | ★ |
| **Reporting tags on expenses** | None (section 5) | Gap | ★★ |
| **Expense split across several projects or clients** (one expense, many projects) | An expense has one project for all its lines (`expense_lines.journal_lines`, at most 10 lines). Direct bills can split by project per line, so the workaround is to enter it as a bill | Partly | ★★ |
| **Documents inbox with Autoscan:** email or upload, the fields are read, bill and image side by side, suggested matches to bank lines | AI receipt reading and intake exist (`intake_*`, `ai_reader.py`). No inbox that suggests matches to bank lines | Partly | ★★ |

---

## 4. Banking

**What StudioOS has** (`bank_feed.py`, `FinanceBankStatementLine`, `FinanceBankReconciliation`, `FinanceBankRule`):
- CSV import with column guessing;
- statement lines approved by ticket: one ticket per import, one item per line, lines waiting in other pending imports skipped;
- matches can be drafted in one batch ticket;
- one-to-one matching with suggestions;
- unreconcile with a reason;
- suggest-only rules (text, direction, account, party, project) that can be stopped;
- Bank Reconciliation Statement report;
- transfers;
- credit card as a paying account kind.

| Zoho feature | StudioOS | Mark | Fit |
|---|---|---|---|
| **Match one bank line to several transactions** (and several to one); **add an adjustment while matching** (bank charges, gateway fee, TDS short-payment) | One to one only (`finance_bank_reconciliations`: unique on `statement_line_id` **and** `journal_id`) | Gap | ★★★ |
| **Match a deposit with withdrawals** (netting a customer who is also a supplier) | None | Gap | ★ |
| **Categorise from the bank line:** create the expense, deposit, transfer, owner's drawing or contribution, interest, refund, loan and so on straight from an unmatched line | Partly through drafts; not one click per line | Partly | ★★★ |
| **Import formats:** PDF (through Perfios), XLS, TSV, OFX, QIF, CAMT.053; three amount layouts (two columns, type column, negative values) | CSV only; amount layout guessed | Partly | ★★★ |
| **Auto-forward bank statement emails** into the bank | None | Gap | ★★ |
| **Live bank feeds** (Yodlee or Token; last 90 days; daily) | None. Not possible without a provider contract, so low priority | Gap | ★ |
| **Undo last import**; **exclude** a line; **bulk** exclude, categorise, unmatch, restore | Unreconcile exists. No exclude, no bulk | Gap | ★★ |
| **Duplicate detection** on import (auto-exclude, or choose to review) | Unique on (bank, reference) only. Lines without a reference, or with the same UTR on two days, are not handled | Partly | ★★ |
| **Rules:** all or any of several criteria; payee, description or reference with is, contains, starts with or is empty; amount with =, >, >=, <, <=; deposit or withdrawal; "record as" type; auto-categorise or only recognise; advanced search | One text match + direction; suggest only | Partly | ★★★ |
| **Reconcile a period:** start and end date, bank closing balance, tick cleared items, difference must be zero, save and finish later, attach the bank statement, **undo** (latest first), delete | Report + per-line matches; no reconciled period record | Gap | ★★★ |
| **Opening balance locked once reconciled** | No reconciled period, so no such lock | Gap | ★★ |
| **Bank dashboard:** auto-categorised, recognised, best matches, uncategorised and duplicates counts; last import and last reconciliation dates | Bank feed screen with unmatched lines | Partly | ★★ |
| **Per-bank-account user access** ("Users" on the bank account) and locations | Role-wide only | Gap | ★★ |
| **Deposit slips** (cash to bank, several receipts in one deposit) | Transfers exist; no grouped deposit | Gap | ★★ |
| **Credit card accounts** with statements and payments | Credit card is a paying account kind; no card statement and payment flow | Partly | ★ |
| **Foreign-currency bank accounts** | None (INR only) | Gap | ★ |

---

## 5. Structure and accountant tools (beyond the chart plan)

| Zoho feature | StudioOS | Mark | Fit |
|---|---|---|---|
| **Reporting tags:** up to 10 tags × 500 options, on lines of invoices, bills, expenses and journals, and on contacts and items; filters and comparisons in reports | Only project (and the project's `cost_centre` text) | Gap | ★★ |
| **Fixed assets:** asset types; straight-line and declining-balance methods (pro rata or not); create from a bill line; draft, active, written-off, sold and cancelled states; depreciation schedule, history and forecast; import and export | None | Gap | ★★ |
| **Journal templates** (by type or by amount) | Recurring templates only | Partly | ★ |
| **Reverse journals scheduled on a date** (accruals that undo next month) | Manual reversal only | Gap | ★★ |
| **Draft journals** that do not touch reports until published; import and export of journals; clone; bulk print | Drafts live as tickets (by design); no import, clone or print of journals | Partly | ★ |
| **Journal credits** (a journal used as a customer or vendor credit, applied to invoices or bills) | None | Gap | ★ |
| **Netting** (offset a contact who is both customer and vendor; up to 20 documents) | None | Gap | ★ |
| **Base currency adjustment** and exchange gain or loss | None (INR only) | Gap | ★ |
| **Approval types:** simple, **multi-level (up to 10 levels)**, custom rules by field, auto-approve or auto-reject | One approval step; manager money limit | Partly | ★★ |
| **Workflow rules:** email alerts, field updates, in-app notices, webhooks, custom functions, schedules, logs | Notify-only rules in the universal engine | Partly | ★ |
| **Branches or locations** (separate GSTINs under one organisation; per-location reports and locks) | One company = one GSTIN; several companies supported | Partly | ★ |
| **Custom fields and validation rules** on deposits, journals and expenses | Custom fields on tasks, projects and people (`form_fields`), not on money records | Partly | ★ |

---

## 6. India tax beyond GSTR-1 and 3B

| Zoho feature | StudioOS | Mark | Fit |
|---|---|---|---|
| **GSTR-2B fetch and reconcile** (matched, partially matched, missing in books, missing in GSTN; accept; regenerate; quarterly (QRMP) rules) | Manual flag | Gap | ★★★ |
| **Invoice Management System** (accept, reject or keep pending suppliers' invoices) | None | Gap | ★★ |
| **Online GST filing** (GSTR-1, 3B, 9; filing approval) | Reports only | Gap | ★ |
| **e-Invoicing (IRN) and e-Way bills** | None. e-Invoicing is required above ₹5 crore turnover | Gap | ★ (★★★ above the limit) |
| **DRC-01B and DRC-01C** (liability and ITC mismatch replies) | None | Gap | ★ |
| **TDS receivables summary** | Payable register only | Partly | ★★ |

---

## 7. Where StudioOS is slower by design

These come from StudioOS's own rules (every change is approved, history is never edited). They are not bugs, but people used to Zoho will feel them. The fix is to make approval *lighter*, not to drop it.

| Zoho does | StudioOS does | Suggested softening (keeps the rules) |
|---|---|---|
| Imports a month of bank lines in one click | Already one ticket per import (one item per line), approved once | Keep. The slowness is in matching and categorising, handled by the next row. |
| Rule auto-categorises bank lines | Rules only suggest | "Approve all suggested" in one ticket, limited to approved rules and small amounts (owner-set limit, like the manager money limit). |
| Edit or delete a posted expense | Reverse and enter again | A one-step "Correct" that drafts both the reversal and the new entry in one ticket (`finance_correct_expense` already exists for expenses; extend the pattern). |
| Undo a reconciliation | Unreconcile with a reason, per line | Undo a whole reconciled period, with one reason. |
| Delete a journal or rule | Stop or reverse | Same, but say it on screen in the Zoho words people expect. |

---

## 8. Suggested order, after the chart plan

1. **Banking that matches real life:**
   - many-to-one and one-to-many matching, with adjustment lines;
   - XLS and PDF statement import;
   - multi-criteria rules with "approve all suggested";
   - period reconciliation with a closing balance and undo.
   (Gaps 1–4. Needs a new link table instead of the one-to-one unique pair: additive, a migration.)
2. **Expense reports and comparisons:**
   - expenses by category, employee, project or client; billable details;
   - compare periods and projects in P&L and Balance Sheet;
   - report PDFs;
   - drill-down from every report line.
3. **India tax:** reverse charge on expenses and bills; GSTR-2B import (the JSON downloaded from the GST portal) and reconciliation.
4. **Reporting tags** as governed taxonomy lists, on ledger lines, with report filters. Fits the existing taxonomy plan.
5. **Fixed assets and depreciation;** scheduled reversing journals; 13th-month adjustments.
6. **Later or only if needed:** cash basis, ratios, cash flow forecast, scheduled report emails, custom report builder, multi-level approvals, mileage, e-invoicing (above the turnover limit), multi-currency, bank feeds.

Each item will need its own plan with the same parts as `CHART_OF_ACCOUNTS_PLAN.md`: server, screens and flows, chat, ontology, taxonomy, tests and traps.

---

## 9. Sources (Zoho Books help, India edition)

- [Reports index](https://www.zoho.com/in/books/help/reports/)
- [Business Overview reports](https://www.zoho.com/in/books/help/reports/business-overview.html)
- [Custom reports](https://www.zoho.com/in/books/help/reports/custom-reports.html)
- [Manage reports](https://www.zoho.com/in/books/help/reports/manage-reports.html)
- [Receivables reports](https://www.zoho.com/in/books/help/reports/receivables.html)
- [Activity logs](https://www.zoho.com/in/books/help/reports/activity.html)
- [Expenses](https://www.zoho.com/in/books/help/expense/basic-functions.html)
- [Mileage](https://www.zoho.com/in/books/help/expense/mileage-expenses.html)
- [Expense preferences](https://www.zoho.com/in/books/help/expense/preferences.html)
- [Manage expenses](https://www.zoho.com/in/books/help/expense/manage-expenses.html)
- [Banking: add transactions](https://www.zoho.com/in/books/help/banking/add-transactions.html)
- [Match & categorise](https://www.zoho.com/in/books/help/banking/matching-transactions.html)
- [Reconciliation](https://www.zoho.com/in/books/help/banking/reconciliation.html)
- [Transaction rules](https://www.zoho.com/in/books/help/banking/transaction-rule.html)
- [Bank dashboard](https://www.zoho.com/in/books/help/banking/dashboard.html)
- [Add accounts](https://www.zoho.com/in/books/help/banking/add-accounts.html)
- [Reporting tags](https://www.zoho.com/in/books/help/settings/reporting-tags.html)
- [Budgets](https://www.zoho.com/in/books/help/accountant/budgets.html)
- [Fixed assets](https://www.zoho.com/in/books/help/accountant/fixed-assets.html)
- [Manual journals](https://www.zoho.com/in/books/help/accountant/manual-journal.html)
- [Reverse journals](https://www.zoho.com/in/books/help/accountant/reverse-journals.html)
- [13th-month adjustments](https://www.zoho.com/in/books/help/accountant/adjustment-journal.html)
- [Netting](https://www.zoho.com/in/books/help/accountant/netting.html)
- [GSTR-2B reconciliation](https://www.zoho.com/in/books/help/gst/gstr2b-reconcile.html)
- [Documents and Autoscan](https://www.zoho.com/in/books/help/documents/documents.html)
- [Detailed General Ledger (FAQ)](https://www.zoho.com/us/books/kb/reports/detailed-general-ledger.html)
- [What's new in Zoho Books](https://www.zoho.com/sa/books/whats-new.html)
