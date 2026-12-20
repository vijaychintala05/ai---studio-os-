---
name: demo-to-app
description: Port a designer's UI demo (HTML prototype, claude.ai artifact, screenshots or Figma export) into a real StudioOS screen without breaking its data, role rules, strict CSP, themes or tests. Use when the user hands over a redesign demo for Home or any other StudioOS page and asks to build it into the app.
---

# Demo to app (StudioOS)

A demo shows how a screen should **look**. StudioOS already knows what the screen **does**. Port the look and keep the behaviour. Follow `AGENTS.md` throughout. It overrides anything below.

## Ground rules (never break)
- Work on a branch named `claude/<task>`. Never commit to `main`, never merge, tag or deploy. Open a pull request only if the user asks.
- Fictional data only. Never read `.env*`, backups or databases.
- **Strict CSP:** no inline `style=`, no inline `<script>`, no `onclick=`. Everything is a CSS class in `studioos/static/*.css`, and behaviour is `addEventListener` in the page's `.js` file.
- Colours come from tokens (`--page --card --subtle --ink --muted --line --edge --info --ok --warn --bad --brand` and their `-bg` pairs) in `tokens.css`. The result must work in **Light, Dark and Sunlight** (`data-theme`). A hard-coded hex is a bug.
- Home is read-only. The AI proposes and a person approves. A screen must not write to a business table except through the existing approval-ticket flow.
- Wording is plain English for a business owner. Money text comes from `paiseText` / `inr` (never retype rupee formats). Task status lists come from `CLOSED_TASK_STATUSES` and role lists from `roles.py`. Do not copy those facts into the UI.
- Do not edit the protected files (`AGENTS.md`, `CLAUDE.md`, `.github/`, `db.py`, `access.py`, `chain.py`, `data_workspace.py`, migrations, or sign-in, role and secrets code) as part of a UI port. If the demo seems to need one, stop and ask.

## Workflow

### 0. Look at three references first
- Before porting or designing a new screen, name three real reference screens or products and say what you take from each (one dominant direction; do not average them). Keep token meanings fixed. Do not bulk-copy any catalogue. See `UI_RULES.md` and `UI_IMPROVEMENT_PLAN.md`.

### 1. Intake the demo
- Read it fully: an HTML file, a claude.ai artifact (`read_artifact`), or images. If it is only screenshots, say so, because exact spacing and behaviour are then inferred.
- Identify the target screen, the roles the demo depicts, the viewport(s) it covers, and any theme.
- Open the demo in the browser (Playwright is pre-installed) and take reference screenshots at desktop (about 1440px) and phone (about 390px).

### 2. Map the target
Read the target page's current code: for Home, `studioos/static/home.js`, `home.css`, `studioos/home_routes.py`, plus `tokens.css`, `theme.css`, `nav.css` and `styles.css` (shell, `.panel`, `.btn`, `.tag`). List every datum, control and action it has today. Prior art for Home is the "Page inventory" brief, if the user has it.

### 3. Build the gap table (stop here if anything is unresolved)
Compare demo against app in three buckets and show it to the user before coding:
- **Matches:** the demo element maps to existing data and actions. Port it.
- **Demo-only:** the demo shows data or controls the app has no source for (an invented KPI, chart, avatar, trend arrow). Do not fake it. Ask: drop it, keep it as a visually-present placeholder that is clearly not live, or approve a backend change (which needs its own tests, and a pull request noting the change).
- **App-only:** the app has things the demo omits (a role's widgets, empty and error states, the Jump-to menu, pins, the camera upload, access gating). Keep them and restyle them in the demo's language. Never silently remove a feature.
Also list demo choices that conflict with rules: low contrast, targets under 44px, colours outside the tokens, fonts we do not self-host.

### 4. Translate, don't paste
- Rewrite markup inside the existing render functions (e.g. `homeView()` and its helpers). Keep the data wiring (`state.home`, `navCanOpen`, `api(...)`, `data-view`, `data-action`, `data-home-project`, `data-pin`) intact so existing handlers still work. Keep `esc()` on every interpolated value.
- Reuse shared classes and helpers (`panel`, `btn`, `pill`/`tag`, `icon()`, `homeOpen`). Add new icons to `icons.js` in its Lucide-style (24px, 2px stroke, `currentColor`). Add new CSS to the page's own stylesheet, scoped to the page root (e.g. `.studio-home`), and delete the rules the redesign makes dead rather than layering overrides.
- Fonts: use the existing stack (`--font`). Do not add a web font without the user's approval (it must be self-hosted, with licence text).
- Responsiveness: Home uses container queries on `.studio-home`. Cover the demo's desktop and phone layouts, and check the 600px bottom-tab-bar shell.
- Keep accessibility: 44px touch targets, visible focus, keyboard support for the popover menus, `aria-*` labels, and an icon never carries meaning alone.
- Every role must still render a balanced page: `admin`, `manager`, `architect`, `site_engineer`, `accounts`, `viewer` (widget lists live in `WIDGETS` in `home_routes.py`).

### 5. Verify (run, don't assume)
First-time setup in a fresh container (Python packages and the page-script tool are not preinstalled):
```
pip install -r requirements.txt -c constraints.txt
npm ci --prefix tests/page-script-tools --ignore-scripts
```
Then:
```
node --check studioos/static/<changed>.js
python -m pytest -q tests/test_role_home.py tests/test_v024_role_homes.py tests/test_static_inventory.py
python -m pytest -q                          # full suite before finishing
node tests/check_page_scripts_defined.mjs    # prints nothing when it passes
```
- Add or update tests with fictional data for anything structural (new element hooks, role visibility, no inline styles). Never weaken, skip or delete a test to get green. If a test is wrong because the design changed, change it visibly and explain why.
- **Seeing the page as each role.** `python -m studioos.seed` only creates two fictional projects and **no users**, so it cannot give you six role logins. Instead, run the app against a throwaway database (never a real one, never a path from `.env*`) with `uvicorn studioos.main:app`, and create one fictional user per role with the same helpers the tests use (`admin` fixture in `tests/conftest.py`, `staff()` in `tests/test_v018_time_app.py`, `books()` in `tests/test_books_party.py`). Look at how `tests/check_v0150_selfcheck_mobile.py` and the `sim/` checks drive a browser before writing your own script. If you cannot get a role logged in, say so in the report instead of guessing how that role's page looks.
- Use Playwright (already installed) to screenshot each role at desktop and phone width, in Light, Dark and Sunlight (set `data-theme` on `<html>`).
- Check `#mainContent [style]:not([style=""])` is empty (no inline styles) and check contrast of text and status colours in all three themes.
- Compare the screenshots with the demo references side by side and list differences.

### 6. Report
Give the user: what changed (files), the gap table decisions, before/after/demo screenshots, test results, and **what was not tested** (browsers, real data, PostgreSQL run, anything that failed or was skipped). Say plainly if a check could not run. Offer to open a pull request. Do not open one unprompted. If asked, mirror the repo's PR template, include the "what changed, why, tested, not tested" entry, and note that a person approves the merge.

## When to stop and ask
- The demo needs data the app does not hold.
- The demo conflicts with a rule above (inline styles, hard-coded colours, writes from a read-only page).
- Two interpretations of the demo would produce visibly different results.
- The change would touch a protected file.
