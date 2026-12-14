# Part B release report (steps 14 to 25)

Branch `claude/bank-formats-179715999213022`. Schema v94 to v100, all additive. Nothing has been tagged or deployed.

## Built and tested (SQLite test suite, 6 shards)
- Bank matching v2, set-aside and put-back lines, undo an import, categorise a line, rules v2, approve all suggested.
- Bank file formats: OFX, QIF, camt.053, CSV and Excel, with a preview that flags duplicates.
- Bank period reconciliation (with a lock), card accounts, bank dashboard, bank visibility routes, deposits (code written; see below).
- One report runner, presets, compare columns, drill-down filters; 14 new reports; saved and scheduled reports; one PDF renderer.
- GSTR-2B reconciliation and the TDS receivable report.
- Expense split across projects, copy, add many.
- Reporting tags and profit and loss by tag.
- Fixed assets and monthly depreciation.
- Screens for the new reports, saving, PDF, bank reconciliation, tags, fixed assets and the GSTR-2B check (`books_more.js`), checked in node with stand-ins, not in a browser.

- Deposits (tested), bank visibility enforced on the feed, ledger, statement, matching and chat bank reads, and screens for set aside, put back, categorise, approve all, deposits, bank access, schedules and the expense tools.
- Expense filters by person and billing, CSV import with a preview, and inbox suggestions (suggestions only).
- Journal tools: templates, copy of a posted journal, CSV import (up to 50 journals, one ticket), print as PDF, a reversing journal planned for a later date (the daily job drafts it for approval; nothing posts by itself), and a Year-end adjustments report (journals entered after their financial year ended; closed-period controls are not relaxed). Schema v99.
- Yearly budgets: set a whole April-to-March year for one account in one ticket, or copy a year to the next with a rise (integer basis points, rounded half up). A multi-month Budget vs actual report. Comparing up to 6 projects side by side on profit and loss and cash flow (comparing by tag was already there: profit and loss by tag has a column for each option).
- Ageing (payables and receivables), GSTR-1, GSTR-3B and the TDS register now run through the one report runner, so they get presets and PDF; the old routes give the same figures plus the runner's `report` and `drill` keys.

- Round 3 (schema v100): reverse charge on supplier bills (kind chosen on the bill; the app posts equal Input and Output GST so the supplier is owed nothing more), GST treatment read from the supplier's tax profile by bill date (composition suppliers cannot charge GST; unregistered and overseas suppliers point to reverse charge), a bank's CSV column mapping saved on the server and offered for the next file, filters by account and by contact in the runner, choosing and ordering report columns (screen, PDF and saved reports), budgets for one project, and `register_kind` so a new data source joins the runner with one call.

## Not built
- Mileage, by the owner's decision.
- Budgets by quarter or with a project split inside one account row; removing a project budget (set it again instead).
- Filtering the statement reports (profit and loss, balance sheet and similar) by account or contact: they refuse the filter with a plain message.

## Not verified
- PostgreSQL and CI on this branch; a real browser or phone (screens are checked in node with stand-ins); the live-model chat; the 37-case benchmark.
- The AI data copy (`data_workspace.py`) has no bank tables, so visibility was not needed there.

## Owner decisions
The branch changes `db.py` and the migrations, so it waits for the owner's yes before merging.
