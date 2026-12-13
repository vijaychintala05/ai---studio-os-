# Chart of accounts: build report (steps 0 to 13)

Branch `claude/peaceful-hopper-r99cdq`. Nothing is merged, tagged, released or deployed. The pull request touches `db.py` and a migration, so it waits for the owner's yes.

## Built
Step 0 shared rules and guards. 1 schema v91. 2 standard chart v2. 3 locked accounts and name rules. 4 sub-accounts and aliases. 5 account page, watchlist, files. 6 move entries and merge. 7 bulk change, import, export. 8 codes and default accounts. 9 opening balances v2 and the Accounts lock area. 10 one trial balance, parent roll-up, Moved entries report. 11 screens (`chart_tools.js`). 12 chat reads (account page, watched accounts). 13 docs.

## Tested here
SQLite, six parallel shards of the full suite (about 3,600 tests) green after steps 3 to 11; targeted tests for step 12 pass. Node checks: page-script check and a render test for the new screen.

## Not tested here (CI or a person must)
PostgreSQL 16, the 37-case chat benchmark, a real browser and the mobile layout, and a live-model chat run.

## Differences from the plan
Move correcting journals are per line (the ledger refuses one account on both sides of a journal). Merge is one ticket item. Default accounts cover the four purposes the posting paths read, and legacy policy values are the fallback. Chat only reads chart data; changes are made on screens. `CHART_EDIT_ROLES` still equals the money-write roles (plan decision D6 is the owner's).

## Next
Part B, steps 14 to 25 (banking, reports, tax, expenses, assets).
