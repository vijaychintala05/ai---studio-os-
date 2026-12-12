# Books and Projects: where they disagree (audit, 12 Dec 2026)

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

## Suggested order of fixes

1. **B1 and B3.** Make the project page form edit `contract_value_paise`, and send budget changes through the budget revision ticket. Make `update_project` refuse `amount_paise`, or have it keep both columns and history in step.
2. **B2.** Have Books home and `/api/summary` read `effective_budget_paise()`. Add a single-source test so nothing else reads `budget_paise` directly.
3. **A1 and A2.** When a project with no client is first invoiced or quoted, propose linking that client in the same ticket. Once the project has a client, the existing rule in `project_client()` applies.
4. **A3 and A4.** Treat `client_id` as the one source. Every reader takes the name through `project_link_values()`, including search (join `Party`), budgets, MCP, the task panel and AI context. Typed client names in `update_project` get the same contact-matching path as `create_project`. Never rename the `client` column (the database rule); keep it as a fallback for old rows.
5. **D1 and D2.** Add `CLOSED_PROJECT_STAGES` next to `PROJECT_STAGES` and import it everywhere it's needed.
6. **C1.** Show company-less projects in the Books pickers, with "choose a company first" next to them, instead of hiding them.
7. **B5, A6 and A7.** Add invoiced, received and owed to the project's Money section, using the same reader Books uses. Show the client in People. Add an edit form for clients and suppliers in Books.
8. **A5, A8, C2, C3 and B4.** Clean-up and labelling.

Each fix needs a test that fails before it: create the record in one area, read it in the other, and check that both agree.
