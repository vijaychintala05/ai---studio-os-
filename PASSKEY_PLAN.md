# Passkey (WebAuthn) passwordless sign-in: build plan

> **Progress (1 Dec):** build steps 1 and 2 are done on branch `claude/vibrant-fermi-8n35t7` (tables, schema v73, staff passkey sign-in, add/list/remove, My account screen, tests). Differences from the design below: challenges are stored as base64url text (single use, 5 minutes) and found by the challenge inside the browser's reply; the `users.password_login` column is not added yet (it belongs to the cutover step); adding a passkey asks for the current password (and 2FA code if on). **Step 3 is also done** (sign-in links made by the Admin, a recovery link for a lost device, the server command `python -m studioos.passkey_recover`, passkey-only accounts through the API, test copies delete passkey data). The add-person form still asks for a password; making that optional on screen belongs to the cutover step. **Step 5 is done too**: a fresh passkey answer (new challenge, single use, 5 minutes, fingerprint/face/PIN required) can replace password and code for creating AI connector keys, setting up or turning off 2FA, replacing recovery codes and adding a passkey. Money approvals never used a password, so they are unchanged. The Admin 2FA rule still wants an authenticator app until the cutover step. **Step 4 (clients) and step 6 (passwords off) are built** but nothing is switched on: clients get Admin-made links and sign in with a passkey that works only on their own project address (`client_passkey_routes.py`); `STUDIOOS_PASSWORDLESS` (staff) and `STUDIOOS_PORTAL_PASSWORDLESS` (clients) are two separate switches, both off by default, each refused at start-up until everyone has passkeys (`passkey_readiness.py`, `python -m studioos.passkey_preflight`). Differences from the design: two switches instead of one (Vijay chose staff first, clients later); no per-person `users.password_login` column (the switch is global per group); staff need 2 passkeys, clients 1. Going live still needs: the live staff address, the portal domain, the recovery drill and the real-device check in `RUNBOOK.md`. Step 7 (docs) is mostly in `RUNBOOK.md`.

**For the agent doing the work.** Read `AGENTS.md` first and follow it. This file is the plan Vijay approved (staff and clients, everyone switched at once, server-side recovery command accepted). Nothing in it has been built or run yet.

## Goal
Nobody types a password again. Staff and clients sign in with a **passkey** (fingerprint, face, PIN on a phone or laptop, or a security key). Passkeys are created through a one-time link the **Admin generates**. The final switch is done **for everyone in one release**, but only after everyone has a working passkey.

## Decisions already made by Vijay
| Question | Answer |
|---|---|
| Live domain | Vijay said OK. **The actual domain was not given. Do not guess it and do not hard-code one.** It comes from config (see Config). Ask Vijay for the exact live staff address and the portal address pattern before the cutover PR. |
| Client portal | Yes, clients get passkeys. The **Admin generates** their enrolment link. |
| Roll-out | **Everything at once** (one cutover, all staff and clients). |
| Admin recovery by server command | Yes. |

## What exists today (read these before changing them)
**Staff** (`studioos/auth_routes.py`, `security.py`, `totp.py`, `secret_box.py`, table `users`, `login_sessions`)
- `POST /api/auth/login`: username + password (+ TOTP or recovery code). Throttled through table `login_attempts` (`_recent_failures`, `_record_failure`). Unknown users still run a dummy hash so timing does not leak.
- `make_session` / `_session_cookies`: 12-hour session cookie `studioos_session` (HttpOnly, SameSite=strict) plus CSRF cookie. **Keep as is.**
- `POST/GET /api/auth/setup`: first-time owner creates username + password, gated by `STUDIOOS_SETUP_CODE`.
- `security.ensure_admin()`: creates the first admin from `STUDIOOS_ADMIN_PASSWORD`.
- `POST /api/users` (`UserIn.password` required, 12+ chars), `reset_user_password`, `change_own_password`, `forgot_password`, `reset_user_two_factor`, the `/api/auth/2fa/*` endpoints.
- `confirm_sensitive_action(db,user,request,password,code)`: used by `mcp_routes.py` (around line 99). It re-asks for password and code. **Search the whole repo for every caller and every UI form that sends a password before you start.**
- `users.password_hash` is `NOT NULL`.
- `safekeeping.py` (lines ~691-726) blanks passwords and 2FA in restored test copies.
- Front end: `studioos/static/app.js` (login form, "My account" page, Admin people list with "Reset password"), `index.html`. The strict CSP allows only `script-src 'self'; style-src 'self'`.

**Client portal** (`client_portal_routes.py`, `client_portal_models.py`, `client_portal_staff.py`, `client_portal_ui.py`; read the notes at the top of each file)
- Clients are rows in `client_contacts`, **not** in `users`. One portal web address per project; the project comes **only** from the host name.
- Sign-in today is a **6-digit one-time code** sent by email or SMS (`/portal-api/login/request` and `/portal-api/login/verify`, table `client_login_codes`), which makes a `client_sessions` row and cookie `studioos_portal` (8 hours).
- A test pins the only things a client may write. Do not widen that.

## Design

### 1. Tables (additive only, with a migration and an "upgraded equals fresh" test)
- `passkeys`: `id`, `subject_type` (`user` | `client_contact`), `subject_id`, `credential_id` (unique, bytes), `public_key`, `sign_count`, `transports`, `label`, `created_at`, `last_used_at`, `revoked_at` (nullable; never delete rows, revoke them).
- `passkey_challenges`: `id`, hashed random challenge, `purpose` (`register` | `login` | `confirm`), `subject_type/subject_id` (nullable for usernameless login), `host` (the address it was issued for), `expires_at` (5 minutes), `used_at`.
- `enrolment_links`: `id`, `token_hash` (only the hash is stored), `subject_type/subject_id`, `purpose` (`first_passkey` | `recovery` | `add_device`), `created_by`, `reason`, `expires_at` (24 hours), `used_at`.
- `users.password_login` (Boolean, default true) so the switch can be staged and tested. Keep `password_hash`; passwordless accounts store an unusable placeholder that can never verify. **Never drop or rename any password, TOTP or recovery column** (AGENTS.md).
- Every issue, use, revoke and failure writes an audit entry through `add_audit` (append-only, fingerprinted). Never edit or delete audit rows.

### 2. Library and config
- Add `webauthn` (py_webauthn) to `requirements.txt` and pin it in `constraints.txt`. Check the CI "secrets scan" and any licence or hash checks.
- New settings, documented in `env.live.example` and `env.test.example` **only** (never read or write a real `.env`):
  - `STUDIOOS_WEBAUTHN_RP_ID` and `STUDIOOS_WEBAUTHN_ORIGINS` for staff.
  - Client portal: **use the portal host itself as the relying-party id** (one per project address), not the parent domain. A passkey then only works on its own project address, so a client cannot carry it to another project. Derive it from the request host after `_portal_for_host` has validated it. Reject any host that is not a known portal address.
  - `STUDIOOS_PASSWORDLESS` (default `false`): the one switch for the cutover.
- Passkeys are bound to the domain. Changing it later orphans all of them. Say this clearly in `RUNBOOK.md`.

### 3. Staff sign-in
- `POST /api/auth/passkey/login/options` and `/login/verify`. Usernameless (discoverable credentials), `userVerification: required`.
- Verify: challenge exists, unused, unexpired, same host; origin and RP id match; signature valid; sign count did not go backwards (a clone warning is refused and audited); user is active.
- Reuse `LoginAttempt` throttling (per network address and per credential). Same error text for every failure; no hint about whether a person exists.
- On success call the existing `make_session`; set the same cookies. `admin_needs_2fa` stops applying once a passkey exists (a passkey with user verification is the second factor).

### 4. Client sign-in
- `POST /portal-api/passkey/login/options` and `/login/verify` beside the existing routes in `client_portal_routes.py`.
- The credential must belong to a `client_contact` whose `project_id` equals the project of the host the request arrived on, and the contact must be `active`. Then create the `client_sessions` row exactly as `verify_code` does today (same cookies, same 8-hour limit, same idle check).
- At cutover the one-time-code routes stop issuing codes (return the same neutral answer) and the "send code" path in `portal_sender.py` is no longer used for sign-in.

### 5. Getting the first passkey (no password to log in with)
- **Staff:** Admin adds a person with **no password** (`UserIn.password` becomes optional; the `check_new_password` rule applies only when one is given). StudioOS creates an enrolment link and shows it once to the Admin to hand over (or send through the existing sender if one is set up; if not, show it on screen only).
- **Clients:** in the portal staff screen (`client_portal_staff.py`), Admin presses "Create sign-in link" for a client contact. The link opens the project's portal address and registers a passkey for that contact.
- **First owner:** `/api/auth/setup` still needs `STUDIOOS_SETUP_CODE`, but registers a passkey instead of asking for a password. `ensure_admin()` stops needing `STUDIOOS_ADMIN_PASSWORD` once `STUDIOOS_PASSWORDLESS=true`; keep the old path working while it is false.
- Link rules: random 32+ bytes, only the hash stored, single use, expires in 24 hours, usable only from the right host, rate limited, and a new link cancels older unused ones for that person.
- Register endpoints: `/api/auth/passkey/register/options` + `/register/verify` (signed in or holding a valid link), plus list and revoke. Refuse to revoke someone's last passkey. Staff are asked to register **at least two** (a banner until they do).

### 6. Sensitive actions (money, AI connector changes, anything using `confirm_sensitive_action`)
- Replace password + code with a **fresh passkey check**: new challenge, `purpose=confirm`, user verification required, valid for 5 minutes, one use.
- Keep the same failure counters (`verify-usr` / `verify-ip`) and the same two-person money rule. Do **not** change any money, approval or access logic.
- Update `mcp_routes.py` and every front-end form that asks "Confirm your password".

### 7. Recovery (the main risk is locking the owner out)
- Admin can issue a recovery link to any staff member or client, **with a typed reason**, audited.
- **Admin's own recovery:** `python -m studioos.passkey_recover --user NAME` (needs shell access to the server; same style as `studioos/encrypt_2fa`). It prints a one-time enrolment link, writes an audit entry, and never prints or reads secrets. Document it in `RUNBOOK.md`.
- Recovery codes already stored may stay valid only as a way to obtain a recovery link, never as a sign-in on their own. Decide this with Vijay if it turns out to be awkward.
- The existing "forgot password" endpoint is retired at cutover (neutral answer, no action).

### 8. Safekeeping
- Restored test or recovery copies delete all `passkeys`, `passkey_challenges` and `enrolment_links` rows, like they already blank passwords. Add a test.
- Check backups and `safekeeping.py` column lists so new tables are included in backups and excluded from any "safe to share" export.

### 9. Front end
- New `studioos/static/passkey.js` (no inline script or style). Wraps `navigator.credentials.create/get` and handles base64url conversion and clear plain-English errors ("This device cannot use a passkey. Try your phone.").
- Update the login screen, "My account" page (list devices, add a device, remove one, rename), Admin people list ("Create sign-in link" instead of "Reset password"), the portal login page (`client_portal_ui.py`), and the owner setup screen.
- Wording is plain English; Vijay is a business owner, not a programmer.
- `node --check` every touched JS file.

## Build order (each item is its own branch `claude/<task>` and its own pull request)
1. **Foundation.** Tables, migration, config, library, challenge and passkey helpers, audit entries. No behaviour change.
2. **Staff passkey sign-in + register/list/revoke** (passwords still work).
3. **Enrolment links + `passkey_recover` command + Admin screens** (add person without a password).
4. **Client portal passkeys + Admin "Create sign-in link" for contacts.**
5. **Sensitive-action step-up with passkeys** (all callers and forms).
6. **Cutover pull request:**
   - `STUDIOOS_PASSWORDLESS` switch that turns off password and one-time-code sign-in for **everyone**, hides password forms, retires forgot-password and change-password.
   - **Pre-flight command** `python -m studioos.passkey_preflight` that lists every active staff member and client contact with fewer than two (staff) or one (client) passkeys, and the setting refuses to turn on while the list is not empty (the Admin must have at least two).
   - A written **recovery drill** in `RUNBOOK.md`: Vijay proves the server command works on a test copy before the real switch.
   - A rollback note: setting `STUDIOOS_PASSWORDLESS=false` restores password sign-in for anyone who still has a password hash that is valid.
7. **Docs.** `RUNBOOK.md`, `README.md`, `ROLE_MATRIX.md` (who can create links, who can revoke), a short plain-English note for staff and clients.

Steps 2 to 5 must be mergeable and safe on their own. Only step 6 changes how anyone signs in, and **only Vijay decides when it is released** (AGENTS.md: agents never tag, release or deploy).

## Tests every pull request needs (fictional people and projects only)
- Registration and sign-in with a software authenticator.
- Refused: wrong origin, wrong RP id, replayed challenge, expired challenge, challenge for another host, sign count going backwards, unknown credential, revoked credential, disabled user, inactive client contact.
- A client passkey does not work on another project's address, and cannot reach another project's data (existing access tests stay green).
- Throttling works; the failure answer is identical for known and unknown people; timing does not reveal either.
- Enrolment link: single use, expires, only the hash is in the database, wrong host refused, old link cancelled by a new one.
- Cannot revoke the last passkey. Every action writes an audit entry.
- Sensitive actions refuse a stale, reused or missing passkey check; money rules unchanged.
- Cutover switch refuses while anyone is missing a passkey; with it on, password and one-time-code sign-in are refused.
- Migration: an upgraded database matches a fresh one, on SQLite and PostgreSQL 16 (see the `test_v09*_upgrade_snapshot.py` pattern).
- Safekeeping: test copies contain no passkey data.
- CSP and security headers unchanged; page-script check and `node --check` green.

## Rules to keep (from AGENTS.md)
- Branch per task, pull request, all checks green, no skipped or weakened tests. Do not merge, tag, release or deploy.
- No real data, no `.env*` (except `*.example`), no NAS or live servers.
- The AI proposes and a person approves is untouched. No AI feature gets any new power from this work.
- Database changes are additive. No inline scripts or styles. Plain-English wording.
- Every pull request says what changed, why, what was tested and what was **not** tested (for example real phones, real security keys, Safari, Windows Hello).

## Answers from Vijay (so far)
- **Enrolment links:** shown on screen to the Admin, who passes them on. Nothing is sent by email or SMS, so no sending service is needed for this work.
- **Devices to support and test:** Android phones, Windows PCs, iPhones and iMacs (Mac, Safari/Chrome). Each of these supports passkeys. The real-device check before cutover must cover all four, including a passkey made on a phone used to sign in on a PC or iMac (the "use my phone" QR flow), and a second device or security key as the backup passkey.

## No domain yet (Vijay, 1 Dec)
Passkeys need a real host name; an IP address does not work. Vijay has no domain. Two parts:
- **Staff:** already reach StudioOS over Tailscale with HTTPS (`tailscale serve`, see `RUNBOOK.md`). That gives a free name like `studioos.<tailnet>.ts.net`. Use it as `STUDIOOS_WEBAUTHN_RP_ID` / `STUDIOOS_WEBAUTHN_ORIGINS`. **Warning:** passkeys made on it stop working if the Tailscale name or the machine name changes, so Vijay must treat that name as permanent (see the runbook warning).
- **Clients:** the portal faces the internet and uses per-project names (`<project>.portal.<domain>`, `STUDIOOS_PORTAL_DOMAIN`). A Tailscale name cannot do this, so **client passkeys need a domain Vijay buys** (a normal cheap domain from any registrar) plus the wildcard DNS and certificate steps already in `RUNBOOK.md`. The same domain is needed for the portal to work at all, with or without passkeys.
- **Build order effect:** steps 1 to 3 and 5 (staff) can be built and tested now with the Tailscale name. Step 4 (client portal) and step 6 (the cutover for everyone) wait until Vijay has a domain. Do not hard-code any name.
- **Decision (Vijay, 1 Dec): he will add a domain later.** So the roll-out is now **two cutovers**: staff first (Tailscale name), clients later once the domain and portal are set up. This replaces "everything at once". Staff cutover (step 6a) must not touch the client portal sign-in; client cutover (step 6b) is a later pull request. Client one-time-code sign-in keeps working until 6b.

## Still open (the agent must ask, not assume)
1. **The exact live staff address and the portal address pattern.** Not given yet. Steps 1 to 5 use config only, so they can proceed; step 6 (cutover) cannot be finished without it.
