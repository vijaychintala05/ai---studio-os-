# UI improvement plan (from the 17-library review)

Status: built on branch `claude/ui-improvement-plan` (all six phases). Fictional data only.

## What was reviewed, and how deeply
Read from source (shallow clones of the public repos): affectUI, BoardUI, Beautiful UI, Bencho, Sonner, cmdk,
NumberFlow, Base UI, shadcn/ui, Refero skill, 21st (platform repo only).
Judged from licence and size only: Magic UI, React Bits, Animate UI.
Not read: Skiper UI (owner not verified), Aceternity UI.

## Findings that shape the plan
1. We already have a Ctrl+K sheet (`overlays.js`, `nav.js`), a bottom sheet with a drag handle, and `notify()` toasts.
   The work is to upgrade them, not to build them.
2. Almost all of these are React or Tailwind. We are vanilla JS. We take behaviour, numbers and rules, not code.
3. Our CSP is `style-src 'self'`. Libraries that inject a `<style>` tag (NumberFlow, affectUI) cannot be dropped in.
4. Licences: MIT for the ones we draw from. React Bits and Animate UI add a Commons Clause (no redistributing the
   components). Bencho's name and logo are excluded. Beautiful UI's sidebar needs a paid icon set. We copy none of it.

## Phases
Built together on one branch, with tests and Light, Dark and Sunlight screenshots. What was built is under "Built" below.

- **Phase 0, ground rules:** `UI_RULES.md`; a "research three references first" step in the `demo-to-app` skill.
- **Phase 1, Approvals as a decision inbox** (affectUI Decision Inbox and approval gates, Beautiful UI ApprovalCard):
  "N need your input" header (aria-live); each row shows what, why, before and after, who asked, what waits on it;
  Approve and Reject with a 1.1 s confirmation, then the row folds away and the next opens; a "review 1 of N" mode with
  Enter. A person still approves everything; no write path changes. Money approvals above a limit may add
  hold-to-confirm, only beside a normal button (Bencho slide-confirm, with an accessible name).
- **Phase 2, toasts** (Sonner): stack of 3, 4 s life, pause on hover and keep remaining time, swipe away at 45 px or a
  fast flick, 200 ms exit, optional action button. Errors still stay until closed.
- **Phase 3, command menu** (cmdk): fuzzy ranking for a "Go to" and "Do" list (continuous match 1, word start 0.9,
  skipped character 0.999, shorter name wins), groups, arrows, Enter, `aria-activedescendant`. Keep server search for records.
- **Phase 4, numbers and meters** (NumberFlow idea, Bencho): rolling digits using classes only (no inline style),
  stacked context meter, checklist tick animation.
- **Phase 5, phone sheets** (Base UI Drawer, BoardUI scroll fade): snap points, keyboard-aware sheets, fade under sticky headers.
- **Phase 6, empty and loading states** (shadcn component list as a checklist).

## Built
- **Shared kit:** `uikit.js` and `uikit.css` (rolling numbers, toast stack, scroll fade, loading rows). Loaded once, after `icons.js`.
- **Phase 1:** Approvals tab is a decision inbox (`sense_ux.js`, `sense.css`): "N need your decision" with a ready / sent back /
  waiting meter; rows show amount, note, flags and why a request waits; J and K, Previous and Next; after a decision the row says
  "Saved", folds away and the next request opens (`senseAfterDecision`, called from the existing save handlers in `app.js`).
  The existing 10-second hold-and-undo bar still runs before every save, so no extra hold-to-confirm was added.
- **Phase 2:** `notify()` hands messages to the stack: three shown, two more behind, pause while pointed at or the page is hidden,
  swipe away, optional action button ("Review" opens the change request). Errors stay until closed and never hide in the stack.
- **Phase 3:** `navFuzzy` in `nav.js` (cmdk-style scoring) lets shortened words find screens; "New" actions are searchable in the
  Ctrl+K sheet; keyboard hints on desktop.
- **Phase 4:** Home tiles, the Inbox badge and the Approvals count roll to new values (classes only, real text kept); My work
  ticks a task off (tick draws in, words strike out) while it saves.
- **Phase 5:** the search sheet has two heights (handle tap or drag), the viewport resizes with the phone keyboard, focused
  fields scroll into view; long lists fade at the top once scrolled; the top bar gets a soft edge when the page scrolls.
- **Phase 6:** every screen's shared `.loading` line gently pulses (same height as before, so nothing jumps when data arrives), and every `empty()` state has a clearer layout.
- **Tests:** `tests/test_ui_kit.py` (node and static), `tests/test_nav_menu.py` (fuzzy search, hidden screens stay hidden),
  `tests/check_screens_smoke.py::test_approvals_decision_inbox_toasts_search_and_sheet` (browser, runs in CI).

## Known limits
- Approvals still reads the newest 100 change requests and filters them in the page (as before); a firm with more than 100
  open requests would need the server's waiting filter on this tab.
- The rolling digits use equal-width figures, so a "1" sits centred in a digit-wide space.

## Not doing
Sounds, animated backgrounds, showpiece effects, any React package, any library that needs a nonce.
