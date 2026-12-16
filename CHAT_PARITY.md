# Chat parity: can everything a screen does be done by chat?

Goal (owner, 15 Dec 2026): every workflow on every tab can be done end to end by chat. The chat drafts, a person confirms,
and deletes, money moves and approvals always need that confirm.

This file is the working list. It is built from the code, plus the live-AI runs named in the last column. **"Works" means the
chat has a tool for it with the same fields and role gate as the screen. It does not mean every phrasing was tested.**

How the list was made: `tests/api_surface.py` (every route), `studioos/chat_coverage.py` (the route labels),
`studioos/chat_structured_drafts.py` `OPERATIONS` (what the agent can draft) and `agent_drafts.tools_for(user)` for each role.
The route labels in `chat_coverage.py` are **not a reliable parity measure**: sales quotes, invoices, credit notes, advances,
transfers and journals are labelled `unsupported` there although the agent can draft them. Treat the table below as the truth.

Draft tools each role is offered today (admin / manager / accounts / architect / site engineer / viewer): 18 / 15 / 12 / 4 / 3 / 0.

## Status by tab

| Tab | Screen action | Status | Notes |
| --- | --- | --- | --- |
| Work | Create / change project, client, supplier | Works | Admin and manager only (see "Role differences") |
| Work | Create / change task, task comment, project note, move a task's status | Works | `timer_and_work_propose` |
| Work | Log, edit, submit time; start / stop timer | Works | `time_and_status_propose` |
| Work | Assign / remove a project member | Works | `project_members_admin` |
| Work | Stages, dependencies, templates, budget, workflows | Works | `project_and_work_manage` |
| Work | **Ask for leave, cancel leave, fix attendance** | **Drafts through People validation** | V2 uses `request_own_leave` for own leave. `people_leave_draft` covers cancellation and attendance, and retains the legacy leave request when V2 is off. Previous live runs do not verify the reconciled commit. |
| Work | BOQ, drawings, RFIs, milestones: create and change | **Missing** | Chat can read them and open the screen only |
| Work | Approve or reject someone's leave | **Missing** | Chat lists what waits; deciding is on screen |
| Money | Supplier bill, bill payment, expense, site expense, petty cash | Works | |
| Money | Quote, accept quote, invoice, credit notes, advances, client receipt | Works | |
| Money | Transfer, manual journal, account budget, recurring entry | Works | |
| Money | Reverse or correct an expense | Works | `cost_payment_review` |
| Money | **Approve / reject a cost; approve / reject / reverse a payment** | **Missing** | |
| Money | Match a bank line | Partly | Categorise, exclude, restore, unreconcile and bulk are screen only |
| Books | Period lock, tax settings, party tax profile | Works | admin, accounts |
| Books | Create / change / merge accounts, bulk import, allocate bills, yearly account budgets | **Missing** | |
| Books | Reports (P&L, trial balance, balance sheet, GST, ledgers, bank book) | Works | Reads |
| Dashboard | Saved views, reports, dashboards | Works | `viewspecs_and_dashboards` |
| Inbox | List what waits for approval | Works | Reads |
| Inbox | **Approve / reject / return a ticket or item** | **Missing** | By design today: "the AI proposes, a person approves". Needs an owner decision on the confirm card |
| People | A person's job, pay and profile changes | **Missing** | Link only (sensitive) |
| Settings | Users, roles, approval limits, approval policy, AI keys, connectors, passwords, two-factor, PDF look, all settings | **Missing, on purpose** | Owner rule: sensitive screens are link-only. Changing it is a roles and permissions change: separate PR for the owner |
| Portal | Staff conversations and deliverables | Works | |
| Portal | Portal contacts and setup | **Missing** | |
| Intake | Import, draft, reject intake items | **Missing** | File handling; attach in chat exists for bills and photos |
| Payroll | Payroll preparation | **No such screen** | The app has salary records but no payroll run to mirror |

## Role differences (chat refuses what the screen allows)

- A supplier or client can be drafted on the Books screen by `FINANCE_WRITE` roles, but chat only offers it to admin and manager
  (`roles.INTENT_RULES`, `create_vendor` / `create_client`). An accounts person is refused in chat for something the screen lets them do.
  This is a permissions change, so it is **not** in this PR. Owner decision needed.

## Live-AI runs so far (Groq `openai/gpt-oss-120b`; Haiku could not be reached from here)

About 65 model calls were used (the Groq free tier allows about 100 requests a day and 8,000 tokens a minute). See the report in the
pull request for what each run showed.
