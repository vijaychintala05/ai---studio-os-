# Books and Projects: where they disagree (audit, 12 Dec 2026; second, deeper pass added sections E to I)

StudioOS should have one source of truth: a project or client created or changed in one place must look the same everywhere. This audit lists every place where Books and Projects currently show different answers about the same thing.

"Confirmed" means a throwaway test was run against the real app, using fictional data, and showed the problem. "From the code" means the problem was found by reading the code but not run.

## A. A project's client

| # | Gap | Evidence |
|---|-----|----------|
| A1 | **Invoicing a client from Books does not set the project's client.** A sales invoice, quote, advance or credit note for client X on a project with no client leaves the project with no client. Books' page for client X lists the project, but Projects shows it with no client. | Confirmed: `client_id` on the project was `None` before and after the invoice. The party page listed the project. |
| A2 | **A project with no client can be billed to several different clients.** `project_client()` only enforces a client when the project already has one, so invoices to X and then to Y on the same project are both accepted. | Confirmed: the second client's invoice was allowed. |
| A3 | **The client's name is stored twice: typed text (`Project.client`) and a link (`Project.client_id`).** Renaming the client in contacts updates only the link. `/api/projects` shows the new name, but these places still show or search the old name: `/api/budgets` (the Budget screen and `project_dict`), search, the MCP connector, the task panel's client reviewers, the AI's lists of known clients (`ai_wiring`, `chat_lookups`, `ticket_intelligence`) and the check for duplicate clients in `main._draft_new_client_first`. | Confirmed: after the rename, `/api/projects` said "Renamed", `/api/budgets` showed the old name, and searching for the new name found no project. |
| A4 | **`update_project` with a typed `client` and no `client_id` changes the text but makes no link.** `create_project` turns a typed client into a linked contact; `update_project` doesn't. | From the code (`tickets.py`, `update_project` branch). |
| A5 | **A typed client name that is similar but not identical to an existing client creates a second contact.** No client draft is made for a similar name, so that a person can confirm the match. But when the project is approved, `matching_clients` looks only for the exact name, so a new contact is created anyway. | From the code. Not run. |
| A6 | **The project page's People section does not show the project's own client.** Contacts come only from `ProjectParty` (vendor, consultant, contractor, co-client), never from `client_id` or from invoices. | From the code (`project_page.py`). |
| A7 | **Clients cannot be edited from the screens.** Books has "New client" and "New supplier" but no edit form. `update_client` and `update_vendor` can only be used through chat or the raw proposals API. | From the code: `update_client` appears in none of the scripts in `static/`. |
| A8 | **Different screens count different contact types as a client.** `CLIENT_KINDS` = client, customer and both. But `ai_wiring`, `expense_entry` (billable expenses), `intake_wiring` and `accounting_kernel` check `kind == 'client'`, and `chat_query` adds 'supplier' for suppliers. This is harmless today, because only 'client' and 'vendor' are ever created, but it is a second copy of the rule. | From the code. |

## B. Budget and contract value

| # | Gap | Evidence |
|---|-----|----------|
| B1 | **The project page's "Edit location or contract value" form changes the wrong field.** It is labelled *Contract value*, but it is pre-filled with the **budget** and saves `amount_paise`. On approval, that writes only `Project.budget_paise`. Neither `contract_value_paise` nor `approved_budget_paise` changes. | Confirmed with the same `update_project` call: the Budget screen and the project page kept the old budget (₹5,00,000), while Books home showed the new one (₹9,00,000). |
| B2 | **The budget is stored in two columns, and screens read different ones.** The project page, the Budget screen and the alerts use `effective_budget_paise()` (`approved_budget_paise`). Books home (`books_routes.books_home`) and the Home total (`/api/summary` `total_budget_paise`) read the raw `budget_paise`. | Confirmed: the Home total added up the raw column. |
| B3 | **`update_project` bypasses the budget revision path.** `project_budget.py` (the revision ticket) keeps both columns in step and records history. `update_project` changes `budget_paise` with no revision row. | From the code. |
| B4 | **"Profit" has two meanings.** The project page shows *expected profit* = contract value − costs. Books' project profitability report shows revenue (invoiced) − costs. Nothing labels or reconciles the two. | From the code. |
| B5 | **The project page shows no figures for invoiced, received or still owed.** Books has them for each project (sales invoices, receipts, AR), but the project's Money section shows only budget, costs and contract value. | Confirmed: the list of Money fields contains nothing about sales. |

## C. Whether a project shows up at all

| # | Gap | Evidence |
|---|-----|----------|
| C1 | **Books' project pickers hide projects that have no company.** The bill lines, journals and sales forms all filter on `p.company_id`. A project created before the first company was set up, or one whose company was never chosen, appears in Projects but not in any Books form. It shows up only in Books home's "Projects waiting for a company" list. | From the code (`books.js` lines 238, 322 and 412; `sales.js` line 358). |
| C2 | **Books home lists every project to every Books role, ignoring project access.** `/api/books/home` doesn't apply `visible_project_ids`, whereas `/api/projects`, `/sales/options` and `/bill-options` do. That is fine for admin and accounts, who see everything anyway. It is a gap if Books is ever opened to a role that sees only some projects. | From the code. |
| C3 | **There is a second way to create a project with different rules.** `main.create_project()` (used by `seed.py`) writes straight to the table with stage "Planning", no company, no client link and no ticket. "Planning" is not one of the `PROJECT_STAGES`, and `Project.stage` also defaults to "Planning" in `db.py`. | From the code. |

## D. Stages and counts

| # | Gap | Evidence |
|---|-----|----------|
| D1 | **The Home count of active projects never drops.** `/api/summary` leaves out stages named `completed`, `closed` or `cancelled`, but the real final stage is "Handover and closure". | Confirmed: after moving a project to "Handover and closure", Home still counted 2 of 2 as active. |
| D2 | **The list of finished stages is typed out in that one spot.** It should come from `project_budget.PROJECT_STAGES`, in the same way `CLOSED_TASK_STATUSES` does for tasks. | From the code. |

## E. Supplier costs and purchase orders

| # | Gap | Evidence |
|---|-----|----------|
| E1 | **A purchase order billed through the current bill form is counted twice in the project's costs.** `operating_totals._outstanding_orders` (used by the project page, the Budget screen, Books home and the chat) subtracts only old-style PO bills (`FinanceSupplierBill`). It ignores direct bills that carry a `po_id`, and the New supplier bill form makes direct bills. So the bill is counted once as a cost, and the full PO is still counted as committed. Books' own project accounting view (`po_billed_paise`) counts both kinds of bill and says nothing is left on the PO. | Confirmed: ₹10,000 PO, then a ₹10,000 bill against it. Project page: cost ₹10,000, committed ₹10,000, known costs ₹20,000. `/api/books/projects/{id}/accounting`: PO remaining ₹0. |
| E2 | **The project page's People section leaves out suppliers that have POs or bills on the project.** Books' supplier page lists the project for them (`contact_projects`), but the project page shows only suppliers added by hand as contacts. | From the code (`project_page.py`, `project_parties.contact_projects`). |
| E3 | **Staff time cost never reaches Books.** Approved time entries carry `cost_paise`, and the Work budgets treat it as actual cost. No time module ever posts a journal, so Books' profit and loss, project profitability, the project page and the Budget screen all leave labour out. | From the code: no `time_*.py` file writes a `GLJournal`. |

## F. Undoing a client, supplier or project

| # | Gap | Evidence |
|---|-----|----------|
| F1 | **A client or supplier can be undone after Books entries have used them.** `ticket_reversal.plan` blocks undoing a contact only while it is linked to a project as a contact (`ProjectParty`). It doesn't check invoices, bills, expenses, ledger lines or `Project.client_id`. Once undone, Books can't open their page and they disappear from the sales forms, so no payment can be recorded against what they owe. The receivables report still lists the amount they owe. | Confirmed: undo of a client with an unpaid invoice was approved. Their page now returns 404, they are missing from the sales form options, and the receivables report still lists them. |
| F2 | **Undoing a project checks only some linked records.** It is blocked by tasks, site reports, flexible records, ledger lines, POs, quotes and project contacts. Nothing stops it when the project has documents, Work budgets, milestones, bill-of-quantity items, RFIs, drawing revisions, a client portal and portal contacts, team members, project chat, or Books drafts still waiting for approval. Those are hidden along with the project. | From the code (`ticket_reversal.py`). |

## G. Other places that read money a different way

| # | Gap | Evidence |
|---|-----|----------|
| G1 | **There are two "project budgets".** `Project.approved_budget_paise` is used by Projects, the Budget screen and Books. A separate `WorkBudget` with scope project is used by the Work budgets, their health checks and breach alerts. Nothing keeps them equal, and the check that stage and task budgets add up uses only the `WorkBudget` figure. | From the code (`budget_models.py`, `budget_rules.py`). |
| G2 | **"Actual cost" has two meanings.** The Work budgets add approved time cost (`budget_rules.actuals`). The project page, the Budget screen, Books and the chat don't. A project can show *Overrun* in Work and *within budget* on its project page. | From the code. |
| G3 | **"Over budget" has two meanings.** The Budget screen and Home alerts use known costs (posted plus still on order) above the approved budget. The chat alert (`chat_alerts._finance_alerts`) uses posted cost only, against the raw `budget_paise`. | From the code. |
| G4 | **More places read the raw `budget_paise` rather than the approved budget.** These are the chat budget totals (`chat_figures._budgets`), the chat over-budget alert, the AI's "more than the budget" warning on an expense (`agent_runtime`), the MCP connector (labelled `approved_budget`), Books' project accounting view (`project_accounting_summary`) and the data export (`/api/export`). This adds to B2. | From the code. |
| G5 | **Books' project accounting view has a different "budget remaining" from the project page.** Books subtracts posted cost only. The project page and Budget screen subtract posted cost plus open orders. | From the code. |
| G6 | **The data export (`/api/export`) leaves out the project links.** Projects are exported with the typed client text and the raw budget only. There is no `client_id`, `company_id`, approved budget, contract value or project code, so a restore from it can't rebuild which client and company a project belongs to. | From the code. |
| G7 | **The Work money view mislabels the budget as contract value.** `budget_routes.money_view` returned the budget under the contract-value name, and returned invoiced and received as empty. | Found while fixing (`budget_routes.py`). |

## H. A project's client contact details

| # | Gap | Evidence |
|---|-----|----------|
| H1 | **The client's phone is stored twice: `Project.client_phone` and `Party.phone`.** Changing either leaves the other unchanged. The task panel's client reviewer takes the project's copy, while Books takes the contact's. | From the code (`task_panel.py` around line 771). |
| H2 | **Client portal contacts are a third, separate list.** `ClientContact.party_id` exists but is never filled in (`staff_add_contact`). The people who can sign in to the portal are never matched to the project's client in Books, and their phone or email is never checked against that client's details. | From the code (`client_portal_routes.py`). |

## I. Billable expenses

| # | Gap | Evidence |
|---|-----|----------|
| I1 | **A billable expense on project P can be marked to bill client Y even when P belongs to client X.** `expense_entry` checks only that the customer is an active client. It doesn't use `project_client()`, which invoices, quotes and advances use. | From the code (`expense_entry.py` lines 190 to 194). |
| I2 | **Billable expenses accept only contacts of type `client`.** They don't use `CLIENT_KINDS`. This is the same issue as A8. | From the code. |

## Status after the fixes (branch `claude/cool-gates-19qz9m`)

Every fixed gap has a test in `tests/test_books_projects_one_truth.py` that creates the record in one area and reads it in the other.

| # | Status | What changed |
|---|--------|--------------|
| A1, A2, I1 | Fixed | The first invoice, quote, advance, credit note or billable expense on a project with no client links that client to the project (`project_links.adopt_client`). A second, different client is refused. |
| A3, A4, H1 | Fixed | Picking a client copies its name and phone onto the project. A typed client name is linked to a contact, using an exact match or a new contact. Renaming a client updates its projects. |
| A5 | Fixed | A near-match name is flagged in plain words: "Approving adds a new client. If it is the same one, choose them from contacts instead." |
| A6, E2 | Fixed | People shows the project's client and every supplier with a PO, bill, expense or journal line on the project, marked "In Books". **Correction:** bills already added their supplier as a contact, so E2 only affected POs, expenses and journals. |
| A7 | Fixed | Clients and suppliers have "Edit details" in Books. The change goes through an approval ticket. |
| A8, I2 | Fixed | One list of client kinds and one list of supplier kinds (`project_links.CLIENT_KINDS` / `VENDOR_KINDS`), imported everywhere. |
| B1, B3 | Fixed | The project form has separate "Approved budget" and "Client contract value" fields. A budget change sets the approved budget and its status, and writes a `budget_change` audit row. Revision history lives in the audit log and the ticket: `project_budget_revisions` needs a source invoice, so manual revisions can't go there without a schema change. |
| B2, G3, G4, G5 | Fixed | One budget reader (`effective_budget_paise`) and one over-budget/remaining rule (`project_budget.budget_position`), based on posted cost plus open orders. A test stops new direct reads of `budget_paise`. |
| B4 | Fixed | The KPI is now labelled "Net profit in Books (invoiced less costs)". |
| B5 | **Not a gap** | The project page already shows invoiced and collected (from Books' project accounting) for finance roles. The first audit missed this. |
| C1 | Fixed | Books pickers show company-less projects, disabled, under "Choose a company on the project first". |
| C2 | Fixed | Books home lists only the projects the user may see. |
| C3 | Fixed | The seed path uses the same default stage, approved budget and linked client as the ticket path. |
| D1, D2 | Fixed | One list of finished stages (`project_budget.CLOSED_PROJECT_STAGES`). The Home count of active projects leaves out "Handover and closure". |
| E1 | Fixed | Open orders subtract every bill against the PO (`po_billed_paise`). Partly billed POs can't also be billed in full or receipted again. |
| F1, F2 | Fixed | Undo is refused for a client, supplier or project that a saved record still points at. A draft still waiting for approval does not block the undo: it is checked again when approved, and one that names the hidden project or contact is refused then. |
| G6 | Fixed | The export includes the client and company links, the approved budget, contract fields, code, cost centre, location, phone and deleted date. |
| G7 (new) | Fixed | The Work money view labelled the budget as contract value and showed no invoiced or received figures. It now shows all four from their real sources. |
| E3, G2 | Fixed (owner decision: staff time is a project cost) | Approved staff time is counted by one reader (`operating_totals.staff_time_totals`) and is part of "costs so far" on the project page, the Budget screen, the Work budgets, the chat, the AI tools, Books' project accounting and the project P&L (as a "Staff time (approved hours)" line). The Project profitability report has a Staff time column. Office / Overhead gives the same amount back, so the company total still equals the ledger. Staff time is not posted as journals, because salaries are already booked when they are paid. |
| G1 | Fixed (owner decision: one project budget) | The Work budget for the whole project is the approved budget. Changing either one changes both (`project_budget.set_approved_budget` and `sync_work_budget`), and retiring the Work project budget leaves the approved budget not decided. |
| New: salary | Built (owner decision) | The owner sets a monthly salary on each person (Team screen → "Set salary"). Once approved, it adds the hourly cost rate: salary ÷ hours worked in a month (a setting, default 26 days × 8 hours = 208). Only the owner sees salaries. Salary drafts are hidden from managers, and everyone else sees only the hourly cost. Salaries are kept in a new `staff_salaries` table (an additive schema change). |

## Third pass (23 Dec 2026): supplier bills shared between projects

One reader, `studioos/project_split.py`, works out each project's part from the bill's own lines. Posted entries are not
changed, so bills and payments saved before the fix read correctly too. Tests: `tests/test_project_split_bills.py`.

| # | Status | What changed |
|---|--------|--------------|
| J1 | Fixed | A bill that put two projects on the same account posted one ledger line with no project, so the cost went to Office / Overhead. Each project now carries its part on every screen and report. |
| J2 | Fixed | A payment of a supplier bill is posted without a project, so the project's "Paid out" and "Cash position" left it out. Each project now shows its share. |
| J3 | Fixed | "Owed to suppliers" ignored shared bills, and ignored advances and credits applied to a bill. It now matches "Supplier bills: Owed", and the connector counts shares too. |
| J4 | Fixed | The chat's project accounting summary gave posted costs only. It now gives the project page's figures. |
| J5 | Fixed | A supplier bill (or its reversal) or a purchase order that takes a project over budget logs the budget alert when it is approved, and undoing it closes the alert. Before, only entries whose result named a journal did. |
| J6 | Fixed | Plain questions about one project's money ("What is the profit of X?", "How much has the client paid on X?", cash position, supplier dues, invoiced, paid out) are answered from the project page's reader without the AI (`studioos/project_question.py`). A question about a period still goes to the rest of chat. |

## Suggested order of fixes (updated)

1. **E1.** Make `_outstanding_orders` subtract direct bills with a `po_id`, by reusing `po_billed_paise` so there is one reader. This doubles costs on every PO billed through the current form.
2. **F1 and F2.** Block undoing a contact that has any Books entry or project link, and block undoing a project that has any linked record. Undo should not hide money that is still owed.
3. **B1 and B3.** Make the project page form edit `contract_value_paise`. Send budget changes only through the budget revision ticket.
4. **B2, G3, G4 and G5.** Use one budget reader (`effective_budget_paise`) and one definition of over budget and remaining. Add a single-source test so nothing reads `Project.budget_paise` directly.
5. **A1, A2 and I1.** When a project with no client is first billed (invoice, quote, advance or billable expense), link that client to it. Use `project_client()` everywhere a client and a project are chosen together.
6. **A3, A4 and H1.** Make the linked contact the one source for the client's name and phone. Keep the old columns only as a fallback for old rows, because the database rule forbids dropping columns.
7. **G1 and G2.** Decide whether the Work project budget *is* the approved budget, and keep them equal or drop one from the screens. Decide whether time cost counts as actual cost, and say so on every screen that shows a cost.
8. **D1 and D2.** One list of finished project stages.
9. **C1.** Show company-less projects in the Books pickers, with "choose a company first" next to them.
10. **B5, A6, E2, A7 and H2.** Add invoiced, received and owed to the project page. Show the client and active suppliers under People. Add an edit form for clients and suppliers. Link portal contacts to the client.
11. **E3, G6, A5, A8, I2, C2, C3 and B4.** Labour in Books (an owner decision), the export, and clean-up and labelling.

Each fix needs a test that fails before it: create the record in one area, read it in the other, and check that both agree.

## Next: where Projects and Cash should work together better

Status after the Projects and Cash pass (one reader: `studioos/project_cash.py`):

| # | Status | What was built, or why not |
|---|---|---|
| 1 | Built | Project page "Cash on this project": received, paid out, cash position, from the posted bank and cash lines tagged to the project (the same figures as the Cash Flow report filtered to the project). |
| 2 | Built | `cash_flow_statement(..., project_id=)`, the Reports Cash Flow tab project filter, and its CSV export. |
| 3 | Built | A bank rule can name a project (new nullable column `finance_bank_rules.suggested_project_id`, schema v90, additive). The bank feed shows it, and "Record expense" from that line opens with the project filled in. It only suggests, like the rest of the rule. A project from another company is refused; a finished one is flagged. Month-end also lists "Bank and cash spending with no project" for review. |
| 4 | Built, shown not counted | "Advanced to suppliers, not yet set against a bill" shows under Cash on the project page. It is not added to known costs, because the order it pays for is already counted there and adding both would count it twice. |
| 5 | Partly | Each project shows petty cash spent and staff claims still unpaid. The Cash-page breakdown of each person's petty cash by project is not built. |
| 6 | Built (warning) | A new cost, bill, expense or payment on a project in a finished stage gets a review flag on the ticket. It can still be approved, because late bills on finished work are normal. |
| 7 | Built | "Client advance not yet used on an invoice" shows on the project. An advance from a different client is already refused (A2). |
| 8 | Built | "Owed to suppliers" shows next to "owed by the client". |
| 9 | Not changed, on purpose | The large-cash warning follows the per-supplier, per-day cash rule across all projects. Counting per project would let a split across projects slip under the limit, so all payments keep counting together. |
| 10 | Built | Month-end "Loose cash on projects" lists each project with unsettled supplier advances, unpaid staff claims or unused client advances. Unmatched bank lines have no project; they are covered by the list in 3. |

The original suggestions:

1. **Project cash position.** The project page shows invoiced, collected and costs, but not what has actually been *paid out* to suppliers, staff and site cash. Add "Paid out" and "Cash position (collected less paid)" from the posted bank and cash lines tagged to the project, so a project can be in profit on paper but short of cash, and the screen says so.
2. **Cash Flow report by project.** `cash_flow_statement` works only for a whole company. Add a project filter, so the owner can see where cash went for one project.
3. **Bank lines with no project.** Bank statement lines and bank rules have no project. When a bank line is matched to a bill or invoice the project follows, but an unmatched charge (for example a site transfer) is never tied to a project. Let the bank rule suggest a project, and list "Bank and cash spending with no project" on Books home for review.
4. **Site cash advances still open.** A supplier cash advance carries a project, but the project page doesn't show advances that haven't been settled yet. Show "Cash advanced, not yet settled" under Money, and count it in the known costs the same way open orders are counted.
5. **Petty cash and staff claims per project.** Petty cash top-ups go to a person, not a project, so the site team's cash on hand can't be seen per project. Show, on each project, the petty cash spent and the staff claims still unpaid. On Cash, show which projects each person's petty cash went to.
6. **Spending on finished projects.** Expenses, bills and cash payments can still be made against a project in "Handover and closure", "Completed", "Closed" or "Cancelled". Use the one finished-stages list (`CLOSED_PROJECT_STAGES`) to warn, or ask for a reason, on any new cost on a finished project.
7. **Client advances against the project.** Client advances carry a project, but the project page shows only invoices collected. Show "Advance received, not yet used on an invoice". Also warn when an advance comes in from a client other than the project's client, using the same rule as A2.
8. **Supplier payable per project.** Supplier payments follow the bill, so a project's "owed to suppliers" can be worked out but isn't shown. Add it next to "owed by the client" so both sides of the project's cash are on one screen.
9. **Cash warnings use the project.** `paid_through.cash_warnings` already takes a project. Only site expenses pass it today. Supplier bill payments (`accounting_kernel`) and old payables (`legacy_payables`) don't. Pass it everywhere, so the warning about large or repeated cash payments counts per project as well as per supplier.
10. **Month-end check per project.** Before a month is closed, list projects with unmatched bank lines, unsettled cash advances or unpaid staff claims, so no project's month closes with loose cash.
