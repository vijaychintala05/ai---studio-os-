# UI improvement plan (from the 17-library review)

Status: plan only. Nothing here changes app behaviour yet. Fictional data, no real secrets.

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
Each phase is its own branch and pull request, with tests and Light, Dark and Sunlight screenshots.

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

## Not doing
Sounds, animated backgrounds, showpiece effects, any React package, any library that needs a nonce.
