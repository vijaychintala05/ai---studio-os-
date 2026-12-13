# Part B release report (steps 14 to 25)

Branch `claude/bank-formats-179715999213022`. Schema v94 to v98, all additive. Nothing has been tagged or deployed.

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

## Not built
- Budgets v2; comparing reports by project or tag; column show/hide; moving ageing, GST and budget reports onto the runner.
- Reverse-charge fields on bills and taking GST treatment from the supplier profile (RCM calculation already existed).
- Mileage with a rate by date; expense employee/status filters and file import; inbox matching.
- Journal templates, import, clone, print, reversing journals on a date; year-end adjustments.
- Screens for: set aside / put back / categorise / approve-all bank lines, deposits, bank access, schedules, expense split/copy/bulk.
- A saved per-bank import column mapping; the `report_engine` skeleton for new data sources.

## Not verified
- Deposits: the posting code has no test (needs a receipt held in Undeposited Funds).
- Bank visibility is enforced only on the new routes, not yet on the feed, ledger, rules, chat reads or the AI data copy.
- PostgreSQL and CI on this branch; a real browser or phone; the live-model chat; the 37-case benchmark.

## Owner decisions
The branch changes `db.py` and the migrations, so it waits for the owner's yes before merging.
