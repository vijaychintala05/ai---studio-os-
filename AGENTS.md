# Rules for AI coding agents working on StudioOS

These rules apply to every AI agent working in this repository (Codex, Claude, or any other) and to people too. StudioOS holds a design firm's real business records. Breaking these rules can lose or leak that data.

## How work gets in
1. **Never commit to `main` directly.** Work on a branch named after you and the task: `codex/<task>` or `claude/<task>`. Open a pull request.
2. **One task per branch, one agent per task.** Do not work on another agent's branch. If two pull requests touch the same files, the second one must be updated after the first is merged.
   - When porting or recreating a commit, stage additions explicitly and never use `git commit -a`. Run `bash ops/compare-recreated.sh ORIGINAL RECREATED` and include its output in the pull request, explaining each intentional omission.
3. **Every pull request must pass all checks** (`.github/workflows/ci.yml`): secrets scan, the full test suite on SQLite *and* PostgreSQL 16, the 37-case benchmark, and the page-script check. Do not weaken, skip or delete a test to make a check pass. If a test is wrong, explain why in the pull request and change it there, where it can be seen.
4. **Vijay approves every release, and every merge outside the standing rule below.** Agents never tag, release or deploy. An agent may merge a pull request when Vijay explicitly asks it to in that session and says which pull requests; approval for one set of pull requests does not cover others.
   - **Standing rule for routine fixes:** an agent may merge its *own* pull request without asking first when Vijay has given it the work in that session (a bug-fix or improvement cycle, for example), every check is green, it merges cleanly, and the pull request changes none of these: `AGENTS.md`, `CLAUDE.md`, anything under `.github/`, `studioos/db.py`, `studioos/access.py`, `studioos/chain.py`, `studioos/data_workspace.py`, a database migration or table/column definition, or how sign-in, roles or secrets work. A pull request that touches any of them still waits for Vijay's yes.
   - After merging under the standing rule, the agent watches the checks on `main`. If `main` turns red because of the merge, it opens a revert pull request at once and tells Vijay.
   - The agent reports to Vijay what it merged under the standing rule, at least once per cycle.
   When an agent merges:
   - Every check on the pull request must be green, or the merged code must be identical to code whose checks are green. Stop at the first red check and report it.
   - Merge stacked pull requests with normal merge commits (not squash), so the pull requests above do not get conflicts.
   - Never rewrite history (rebase or force-push) on another agent's branch. Fix a conflict with an added merge commit, and only with Vijay's permission.
   - Report what was merged, in what order, and what was not checked.

## What agents must never touch
- No real data, ever. Use fictional names, amounts and projects only. Never ask for, read or write `.env*` files (except `*.example`), passwords, API keys, backups, databases or anything from the NAS.
- No access to the NAS, the live or test servers, the live database, or deployment.
- Do not commit generated data, databases, dumps, uploads, ZIP files or logs (see `.gitignore`).

## Rules the code must keep
- **The AI proposes, a person approves.** Nothing is written to a business table except by committing an approved ticket item. Keep and extend the database guards in `studioos/db.py`; never bypass them.
- **Money:** integer paise only; corrections and reversals are new rows, never overwrites; the two-person rule (the creator of a money entry cannot approve it, except the Admin).
- **Access:** every query and every AI prompt sees only the projects the person may see (`studioos/access.py`).
- **History:** chat messages and audit entries are append-only and fingerprinted (`studioos/chain.py`); never edit or delete them.
- **Database changes are additive** (new tables or new nullable or defaulted columns), with a migration and a test that an upgraded database matches a fresh one. Never drop or rename a column that holds data. (Moving to Alembic is planned.)
- **The AI never writes to the database and never queries the live database.** It may run read-only queries on a temporary copy that holds only the rows and fields the asking person may see (`studioos/data_workspace.py`). Every change still goes through an approval ticket. The AI never gets a tool that changes data directly.
- **Security headers and the strict Content Security Policy stay:** no inline scripts or styles in the page.

## One source of truth (a test fails if you add a second copy)
Define each fact once and import it. Never retype it in another file, the chat, or the browser.
- **Which task statuses are finished:** `CLOSED_TASK_STATUSES` in `studioos/work_rules_core.py`. Never compare `Task.status` to a literal.
- **Who may do what:** `studioos/roles.py` (role lists and `INTENT_RULES` for proposals). Never write a role tuple in another module.
- **Which fields a task, project or person form saves:** `studioos/form_field_defs.py`. The forms, screens, APIs, the chat's data catalog and the AI prompt all read it.
- **Extra fields a firm adds:** read them only through `form_fields.custom_values`.
- **AI providers, key names, default and suggested models:** `PROVIDERS` in `studioos/providers.py`.
- **Rupee text:** `studioos/money_format.py`.
- A chat answer or card must be built from the same reader the screen uses, so it cannot show different data.
See `tests/test_single_source.py`.

## Every change needs
- Tests for the change, using fictional data. Bug fixes start with a test that fails before the fix.
- A short entry in the pull request: what changed, why, what was tested, and what was **not** tested. Be honest about what you could not run.
- Plain-English wording in anything a user sees (Vijay is a business owner, not a programmer).

## Useful commands
```
pip install -r requirements.txt
python -m pytest -q --durations=20                 # everything (SQLite)
STUDIOOS_TEST_DATABASE_URL=postgresql+psycopg://...   # same tests on a DISPOSABLE PostgreSQL
python -m tests.run_benchmark_v2 --provider demo   # exits with an error if any case fails
node --check studioos/static/chat.js
```

## Where to look
`README.md` (what StudioOS is), `studioos/client_portal_*.py` and `studioos/portal_*.py` (the client portal: read the notes at the top of each file before changing it; a test pins the only things a client may write), `RUNBOOK.md` (operations), `WEB_ADDRESS_SETUP_RECORD.md` (how the NAS, the Cloudflare tunnel, `app.sensestudios.in` and the website were set up, and every mistake made on the way: read it before touching Compose, the tunnel or DNS), `V09*_REPORT.md` (recent changes), `studioos/main.py` (web endpoints), `studioos/tickets.py` (approval tickets), `studioos/db.py` (models and guards), `studioos/safekeeping.py` (backups).
