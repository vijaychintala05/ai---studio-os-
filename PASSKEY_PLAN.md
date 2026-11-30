# Passkey (WebAuthn) sign-in: plan

Status: **proposal, nothing built yet.** Needs Vijay's approval before any code.
Goal: people sign in with a passkey (fingerprint, face, phone or security key) and have **no password at all**.

## Where passwords are used today
| Place | File | What happens now |
|---|---|---|
| Sign-in | `auth_routes.py` `login` | username + password, then a 6-digit code if 2FA is on |
| First owner setup | `auth_routes.py` `owner_setup` | owner chooses a password |
| Adding a person | `auth_routes.py` `add_user`, `UserIn` | Admin types a 12+ character password for them |
| Admin reset | `reset_user_password`, `reset_user_two_factor` | Admin sets a new password / clears 2FA |
| Change own password | `change_own_password` | needs the old password |
| "Forgot password" | `forgot_password` | recovery code + phone |
| Sensitive actions (money, AI connector changes) | `confirm_sensitive_action`, used by `mcp_routes.py` | re-type password + code |
| Database | `db.py` `User.password_hash` (NOT NULL) | one hash per person |
| Test-copy tool | `safekeeping.py` | overwrites `password_hash` in restored copies |

## Design
1. **New table `passkeys`** (additive): user id, credential id (unique), public key, sign counter, transports, label ("Vijay's phone"), created, last used.
   **New table `passkey_challenges`**: one-time random challenge, purpose (register / sign-in / confirm), user id if known, expiry (about 5 minutes), used flag.
2. **Keep `users.password_hash`.** It is NOT NULL and the rules forbid dropping columns that hold data. Passwordless people get an unusable placeholder value (never a valid hash). Add a nullable-or-defaulted column `users.password_login` (true = password still allowed) so we can switch people over one at a time.
3. **Sign-in:** discoverable ("usernameless") passkeys with user verification required. Endpoints: `POST /api/auth/passkey/login/options` and `/login/verify`. Verify checks the challenge, origin, relying-party id, signature and that the counter went up, then calls the existing `make_session`. Cookies, CSRF and the 12-hour session stay as they are.
4. **Registration:** `POST /api/auth/passkey/register/options` and `/register/verify` for a signed-in person. List and remove endpoints too. A person can never remove their last passkey.
5. **Getting the first passkey (no password to log in with):**
   - Admin adds a person with **no password**. StudioOS makes a one-time **enrolment link** (random token, only its hash is stored, expires in 24 hours, single use).
   - The new person opens it and registers a passkey. Same mechanism for first owner setup and for recovery.
6. **Sensitive actions:** replace "password + code" with a **fresh passkey check** (a new challenge, user verification required, done within the last 5 minutes). Same rate limits as now.
7. **Recovery (the big risk is locking the owner out):**
   - Everyone is asked to register **at least two** passkeys (phone plus a second device or security key).
   - Admin can issue a new enrolment link for anyone, with a reason, written to the audit log.
   - The **Admin's own** way back is a command on the server (`python -m studioos.passkey_recover --user NAME`) that prints a one-time enrolment link. This needs shell access, so it does not weaken the web login. The existing recovery codes can stay as a backup.
8. **Config:** `STUDIOOS_WEBAUTHN_RP_ID` and `STUDIOOS_WEBAUTHN_ORIGIN`, added to `env.live.example` (example file only). **Passkeys are tied to the domain.** Changing the domain later orphans every passkey, so Vijay must confirm the final live address first.
9. **Library:** `webauthn` (py_webauthn), pinned in `requirements.txt` and `constraints.txt`.
10. **Front end:** one new static file (`passkey.js`) calling `navigator.credentials.create/get`. No inline scripts or styles, so the strict CSP stays.
11. **Safekeeping:** test and recovery copies must delete all `passkeys` rows and enrolment links, just as they already blank passwords.

## Rollout in steps (each is its own pull request)
1. **Add passkeys next to passwords.** Tables, endpoints, front end. Nobody is forced. Fully tested.
2. **Enrolment links and recovery command.** Admin can add people with no password.
3. **Step-up checks use passkeys.** Anyone with a passkey confirms money actions with it.
4. **Turn passwords off** per person (`password_login = false`), then optionally for everyone. This step needs Vijay's explicit go-ahead and a tested recovery drill.

## Tests (fictional people only)
- Registration and sign-in with a software authenticator (library test vectors).
- Wrong origin, wrong RP id, replayed challenge, expired challenge, counter going backwards, unknown credential: all refused.
- Rate limits and timing: unknown users cannot be told apart.
- Cannot remove the last passkey. Disabled users cannot sign in with a passkey.
- Enrolment link: single use, expires, hash only in the database.
- Sensitive actions refuse a stale or missing passkey check.
- Migration: an upgraded database matches a fresh one (SQLite and PostgreSQL 16).
- Access rules and audit entries unchanged. Page-script and CSP checks stay green.

## Decisions needed from Vijay
1. **The live domain** (passkeys are locked to it).
2. **Client portal:** should clients also get passkeys? I have not read `client_portal_*.py` yet, so its sign-in is not covered here.
3. **Everyone passwordless, or Admin choice per person** during the move?
4. **Is the server-side recovery command acceptable** as the Admin's last resort?

## Not verified yet
Nothing has been run or built. Browser support for passkeys on the devices the firm actually uses is untested.
