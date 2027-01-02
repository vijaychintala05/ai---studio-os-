# StudioOS runbook

> DRAFT for the owner to confirm. Assembled from `compose.yaml`, the scripts in `ops/` and the env examples. It was
> not tried on the real server. Anything marked **Confirm** needs the person who runs the server to check it.

## Two copies, kept apart
There is a **live** copy and a **test** copy (separate database, containers and backups). Always try a change on the
test copy first. Use the scripts in `ops/`; add `--test` to work on the test copy.

| Task | Command |
| --- | --- |
| Start or restart | `ops/start.sh` |
| See containers, newest backups and safety status | `ops/status.sh` |
| Verified backup now (then a test restore) | `ops/backup-now.sh [label]` |
| Upgrade to the version in `VERSION` (test copy first) | `ops/upgrade.sh --test`, then `ops/upgrade.sh` |
| Update to the newest approved release (one click; see below) | `ops/update.sh` |
| Go back to an earlier version | `ops/rollback.sh --to <version>` |
| Refresh the test copy from the newest live backup (personal details masked) | `ops/make-test-copy.sh` |

Upgrades take a labelled backup first and switch back automatically if the health check fails. Database changes are
additive only, so switching back keeps all data.

## Settings > All settings (Admin)
Every setting StudioOS has is listed on **Settings > All settings**, grouped (AI, Chat, Money and documents, Work and
records, Notices and email, Connections, Backups, Sign-in and security, Server). Each row says the value in use now and
where it comes from: **Saved here**, **Server file** (the env file) or **Default**.
- About 30 settings can be changed on the screen: AI and chat limits and switches, the sign-in time limits (staff and
  client portal sign-out times, how long a portal sign-in lasts, wrong-password pauses per person and per address, each
  within a lowest and highest value), the invoice, quote and credit note number
  prefixes, the staff address used in emails, the daily jobs hour, connector and website enquiry limits, how many snapshots
  to keep, the restore window and the no-supplier expense limit. A value saved here wins over the env file. **Use server
  value** removes it again. Each change and reset is in the history at the bottom of the screen, with who did it.
- The daily AI spending limit can only be **lowered** on the screen. `STUDIOOS_DAILY_USD_CAP` stays required, and if the env
  file is lower, the env file wins. `STUDIOOS_ALLOW_LIVE_AI` stays an env-only master switch.
- Budget breach mode and approval of personal views keep their change requests: the screen drafts one.
- Passwords, keys, Admin two-factor, passkey-only sign-in and server paths are shown only, never changed here. Passwords
  and keys show only whether they are set. `STUDIOOS_REQUIRE_ADMIN_2FA` stays required for real data.
- Each person's own quiet hours, email notices and calendar link are in the bell's **Email, calendar and quiet hours**.

## Settings that matter (env file)
- `STUDIOOS_TRUSTED_PROXIES`: the addresses or ranges of any proxy in front of StudioOS (for example `10.0.0.1,192.0.2.0/24`).
  The forwarded caller address is believed only when the request came from one of these. Leave empty if nothing sits in front.
  **Confirm on the NAS test copy.** Find the address the StudioOS container actually sees for Tailscale. Docker can show a different address from the NAS. List only the proxy address you verified. With a listed proxy, two phones using different Tailscale addresses should have separate failed sign-in limits. Try one wrong sign-in on each phone using two fictional usernames with `STUDIOOS_LOGIN_MAX_PER_IP=1` on the test copy. Restart the test copy after changing these settings. Both phones should get “The email, username or password is not right.” Once the 15-minute window has passed, repeat with the list empty. If both phones now arrive through the same Docker address, the second phone should get “Too many failed sign-ins.” Restore the original test settings afterward.
- `STUDIOOS_2FA_KEY_FILE`: production requires the key file that encrypts two-factor secrets. Keep it **outside** the database and the backups.
  - The owner chose a NAS folder outside `BACKUP_PATH` and `OFFSITE_PATH`. Set `TWOFA_KEY_DIR` to that folder and `STUDIOOS_2FA_KEY_FILE=/secrets/twofa.key` in the env file; compose.yaml mounts the folder read-only at `/secrets`.
  - Create once, with the app stopped: `python -m studioos.encrypt_2fa --create-key /secrets/twofa.key` (run it in a one-off container with the folder mounted writable, or create the file on the NAS and set it to mode 600).
  - Encrypt secrets already stored: `python -m studioos.encrypt_2fa`.
  - The owner holds the **separate recovery copy** (USB drive or password manager, away from the NAS). Without it encrypted secrets cannot be read, and each person sets up two-factor again
    (the owner can reset it from the server). **Confirm** the folder path on the NAS.

## Test the public connector address

- On the test copy, enable the optional Docker connector service with `COMPOSE_PROFILES=connector ops/start.sh --test`. The service listens on the NAS itself. The examples use port 8002 for the live copy and 8003 for the test copy. Set `STUDIOOS_CONNECTOR_PORT` to a free port for your copy. Use the same `COMPOSE_PROFILES=connector` setting when upgrading a copy that runs the connector.
- Point the public connector address to that dedicated port. Keep the normal StudioOS address private. If you already use a public WhatsApp webhook, keep its routing separate from the connector.
- **Confirm on the NAS test copy.** Use the connector’s existing sign-in key to check that `/mcp` works through the public address. Open the root address and `/api/auth/login` through the same public route. Both should say “Not found.” From the NAS itself, repeat those checks against the dedicated port with the public name without its port and with another name in the request’s Host header. Both names should give the same result.
- Each Docker service keeps up to three log files of 10 MB each. After a backup attempt fails, check **Data safety** and `ops/status.sh --test` for “Latest backup failed.” A verified backup clears the warning.

## Client portal (draft; nothing here was run on the NAS)
Clients get a page of their own per project, for example `sharma.portal.yourstudio.com`. They see only what staff share with them (files,
what was agreed, messages). **Staff keep using StudioOS over Tailscale; only the portal listener faces the internet.**

**What you set up (once)**
1. **A name.** Pick a portal domain you own, for example `portal.yourstudio.com`. In your DNS add one wildcard record `*.portal.yourstudio.com` that points to the machine that runs the reverse proxy (step 3).
2. **A certificate** for `*.portal.yourstudio.com` (a wildcard certificate). Most DNS hosts and tools like Caddy or Let's Encrypt can renew it automatically using a DNS-provider key.
3. **A reverse proxy** (Caddy, Nginx or Cloudflare Tunnel) that accepts `*.portal.yourstudio.com` over HTTPS and sends it, keeping the original Host name, to the portal listener on the NAS: `127.0.0.1:${STUDIOOS_PORTAL_PORT}` (default 8004). Do not point any other name at this listener.
4. **Settings in the env file:** `STUDIOOS_PORTAL_DOMAIN=portal.yourstudio.com`, `STUDIOOS_PORTAL_PEPPER` (32+ random characters; the portal refuses to run live without it), `STUDIOOS_SECURE_COOKIE=true`, and `STUDIOOS_TRUSTED_PROXIES` set to your reverse proxy's address so sign-in limits count the real client, not the proxy.
5. **Start the listener:** `COMPOSE_PROFILES=portal ops/start.sh --test` on the test copy first. The normal StudioOS address stays private.
6. **Sign-in codes.** Choose how codes reach clients (`STUDIOOS_PORTAL_SENDER`):
   - `smtp`: email through any mail service you already use. Set `STUDIOOS_PORTAL_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM`.
   - `webhook`: SMS or WhatsApp through your provider. StudioOS sends one signed HTTPS request per code to `STUDIOOS_PORTAL_WEBHOOK_URL` with `STUDIOOS_PORTAL_WEBHOOK_TOKEN` as a Bearer token, and your provider (or a small automation) turns it into a message. The body is `{"to": "<phone or email>", "via": "phone|email", "text": "..."}`.
   - Keep passwords and tokens in the env file only. Never put them in chat, email or the repository.

**Confirm on the NAS test copy (not done by the agent)**
- Open `https://<project>.portal.yourstudio.com/` from a phone off your Wi-Fi: you should see the "Welcome" sign-in page and nothing about the project.
- Open `https://portal.yourstudio.com/`, `https://<project>.portal.yourstudio.com/api/auth/login` and `/docs`: all must say "Not found".
- Ask for a code and check it arrives; try a wrong code five times and check the code stops working.
- Sign in as a client of project A; then open project B's address in the same browser: you must be asked to sign in again.
- After a staff member switches a contact off, that client's open page must stop working on the next tap.
- Check `ops/status.sh --test` still shows healthy backups; the portal tables are included automatically (they are ordinary tables).

**Setting up a project's portal (staff, in StudioOS)**: open **Projects**, open the project, and scroll to its **Client portal** section (or tap the Client portal chip at the top of the page). As the owner, open the Setup tab and set the address name (for example `sharma`), add the client's phone or email, then share files and write up conversations. Everything a client sees is something a person chose to share.

## Linking the website and the app (Cloudflare, your own domain)
Names used here: website `sensestudios.in` (ChatGPT Sites), staff app `app.sensestudios.in`, enquiry form `forms.sensestudios.in`.
Replace them with your own.

**1. A staff sign-in link on the website.** Add a footer link "Team sign-in" to `https://app.sensestudios.in`. Nothing else connects them.

**2. The client portal with Cloudflare's free plan: a catch.** Each project gets its own address, `<name>.portal.sensestudios.in`.
Cloudflare's free certificate covers the main name and first-level names only (`app.sensestudios.in`), **not** `*.portal.sensestudios.in`,
so those addresses would show a certificate error. Pick one before you start:
- **Advanced Certificate Manager** in Cloudflare (a paid add-on, about USD 10 a month), which covers `*.portal.sensestudios.in`; or
- **a second, cheap domain for clients only** (for example `sensestudios-clients.in`) added to Cloudflare. Set
  `STUDIOOS_PORTAL_DOMAIN` to that domain: each project then gets `<name>.sensestudios-clients.in`, which the free certificate covers.
Then follow "Client portal" above. Add a wildcard `*` record (or `*.portal`) in Cloudflare and a tunnel public hostname with the
wildcard, pointing to the portal listener (`portal:8004` when the portal profile is running). Sign-in codes need email or a
WhatsApp/SMS provider; set up `STUDIOOS_PORTAL_SENDER` first, and make sure the mail domain has working email records.

## Website enquiry form
A visitor's enquiry becomes a **quarantined** inbox item, exactly like a message from an unknown WhatsApp number. Nothing is
created, saved or approved until the owner releases it and a person drafts and approves it. It runs as its own small listener
(`enquiry` in `compose.yaml`) that has one route, `POST /enquiry`; every other address says "Not found". It does nothing until you
switch it on.
1. **Settings (env file):** `STUDIOOS_ENQUIRY_ENABLED=true`, `STUDIOOS_ENQUIRY_ORIGINS=https://sensestudios.in,https://www.sensestudios.in`
   (the form is refused from anywhere else), `STUDIOOS_ENQUIRY_PEPPER` (32 or more random characters; the form refuses to run live
   without it), optional `STUDIOOS_ENQUIRY_THANKS_URL=https://sensestudios.in/thanks`, and `STUDIOOS_TRUSTED_PROXIES` as for the tunnel.
   Redeploy.
2. **Tunnel:** in Cloudflare (Zero Trust, Networks, Tunnels, your tunnel, Public hostnames) add `forms.sensestudios.in`, type HTTP,
   URL `enquiry:8005`. Do not add the staff app to this hostname.
3. **The form on the website** (paste as an HTML block if your site builder allows it; otherwise ask the builder for an "HTML embed"):
   ```html
   <form method="post" action="https://forms.sensestudios.in/enquiry">
     <input name="name" placeholder="Your name" required maxlength="120">
     <input name="phone" placeholder="Phone" maxlength="30">
     <input name="email" type="email" placeholder="Email" maxlength="200">
     <select name="project_type">
       <option value="">Project type</option><option>Residential</option><option>Commercial</option><option>Interior</option>
       <option>Hospitality</option><option>Institutional</option><option>Landscape</option><option>Other</option>
     </select>
     <input name="location" placeholder="Location" maxlength="150">
     <input name="budget" placeholder="Budget (approx.)" maxlength="60">
     <textarea name="message" placeholder="Tell us about your project" maxlength="2000"></textarea>
     <label><input type="checkbox" name="consent" value="on" required> You may contact me about this enquiry</label>
     <input name="company_website" tabindex="-1" autocomplete="off" style="position:absolute;left:-9999px" aria-hidden="true">
     <button type="submit">Send enquiry</button>
   </form>
   ```
   The hidden `company_website` box catches robots; a real visitor never sees or fills it. Phone or email is needed, not both.
4. **Try it:** send a test enquiry. It appears in **Inbox** as quarantined (source: website). The owner opens it, chooses **Release**, then
   drafts it as a client or project as usual. Rejecting it deletes nothing else.
5. **Limits and extra protection:** 5 enquiries per address per hour and 200 a day (`STUDIOOS_ENQUIRY_PER_IP_HOUR`, `_PER_DAY`);
   the same message twice is stored once. Optional: add a Cloudflare rate-limit rule on `forms.sensestudios.in`, or Cloudflare Turnstile
   (a free robot check) and set `STUDIOOS_ENQUIRY_TURNSTILE_SECRET`; the page then needs Turnstile's widget, which your site builder
   must allow.
6. **Switch it off** at any time with `STUDIOOS_ENQUIRY_ENABLED=false`; the form then answers "Not found".

## Running as a non-root user
The app image now runs as user id 10001, not root. Folders the app writes to (`BACKUP_PATH`, `FILES_PATH`, and the offsite
folder for the backup service) must be writable by that id, for example `chown -R 10001:10001 <folder>` on the NAS.
The owner will set the owner of these folders to 10001 (`chown -R 10001:10001`). Do it on the test copy first; a folder that is not writable shows up as a failed start or a failed backup.
Build with other ids if the NAS needs them: `--build-arg STUDIOOS_UID=<id> --build-arg STUDIOOS_GID=<id>`.

## Pinned packages
`constraints.txt` fixes the exact version of every direct requirement. Update it on purpose, in a pull request, and run the
full tests and the test-copy upgrade before a release.

## First account and forgotten passwords
- **Create the owner on screen:** leave `STUDIOOS_ADMIN_PASSWORD` empty, set `STUDIOOS_SETUP_CODE` (12+ random characters)
  and start. The first screen asks for the code, your name, username and password. It works once, while there are no accounts.
- **Forgot password:** on the sign-in screen. It needs the current code from the phone **and** one saved recovery code,
  so it only works if two-factor login was already on. Staff without it ask the owner for a reset. An owner without it
  (or without recovery codes) cannot reset on screen.

## Recovery
- Database back to a backup: `ops/rollback.sh --restore-db <file>`. The current database is renamed and kept, never deleted.
- Forgot the owner's two-factor device: run the server-side recovery command (`python -m studioos.recover_admin --disable-2fa`), which is audited.
- Attached files come back from the backup folder; the app only reads the NAS project folders and never changes them.

## Updating on the MinisCloud NAS (the way StudioOS runs there today)
The NAS is managed from its web screens: **Docker → Local Images** and **Compose → studioostest**. There is no Git folder or terminal
involved, so this is the update to use. (The next section, "Update with one click", is only for a NAS where you can open a terminal.)

**Releasing (Vijay, not an agent):** merge a pull request that raises `VERSION`, then on GitHub create a release with tag `v` + that
version (for example `v0.29.0`). GitHub checks that the tag matches `VERSION` and that the tests passed, builds the image, and
attaches **`studioos-app-0.29.0.tar`** and a `.sha256` file to the release. Nothing is built on your PC any more.

**Updating:**
1. **Back up first.** Copy the `backups` folder off the NAS. The new version may also update the database.
2. **Download** `studioos-app-<version>.tar` from the GitHub release, to your PC. Copy it to the NAS folder `application sense os`.
   Optional check: the `.sha256` file's code should match (Windows: `certutil -hashfile studioos-app-<version>.tar SHA256`).
3. On the NAS: **Docker → Local Images → Import Image**, pick the file, and check that `studioos-app:<version>` appears.
   **Keep the old image** until the new version has run well for a few days; it is your way back.
4. **Change the version in your Compose file, without hand-editing it.** On your PC, with your saved copy of the Compose file:
   `python ops/set-compose-version.py "D:\app\ai - workmanager\compose.minisforum-test.yaml" <version>`
   It writes a new file next to it with only the image lines changed (app **and** backup), and prints no passwords or keys.
   Open the new file, copy everything, and paste it over **Compose → studioostest**.
   (Or just edit the two `image:` lines by hand.)
5. **Save and redeploy.** If the log shows "Connection refused" once and then "Application startup complete", that is fine.
6. **Check:** sign in, your earlier entries are there, **Settings → AI providers** works, and a new `.dump` file appears in `backups`
   after about 10 minutes.

**Going back:** paste the old Compose file (keep a copy) or set the image lines back to the old version, then **Save and redeploy**.
`python ops/set-compose-version.py <file> <old version>` does this too.

**Downloading from the image store instead of importing a file.** Checked on the real NAS (1 Dec): **Local Images → Pull the specified
image** asks only for the image name; it has no username or password field. So it can download a **public** image but, as far as that
screen shows, not a **private** one. The file from the GitHub release (**Import Image**) always works and is the safe default.

**Decision (Vijay, 1 Dec): make the image public for about a month while the app settles, then make it private again.**
What "public" means: anyone who finds the package name can download the image and read the application's code (Python files and the
role-prompt text files). It contains **no passwords, keys or business data**: the build only takes `studioos/`, `agents/`, `VERSION` and
the two requirements files (`.dockerignore` hides everything else), and your settings live in your Compose file, not in the image.
Copies already downloaded cannot be taken back.
1. After the first release builds (GitHub: your profile, **Packages**, `studioos-app`), open **Package settings → Danger Zone →
   Change visibility → Public**. (The package starts Private; there is no way to set this from the workflow.)
2. On the NAS: **Local Images → Pull the specified image**, type `ghcr.io/<your-github-name-in-lower-case>/studioos-app:<version>`, OK.
3. On your PC: `python ops/set-compose-version.py <your compose file> <version> --registry ghcr.io/<your-github-name>/studioos-app`,
   paste the new file over **Compose → studioostest**, **Save and redeploy**.
4. **In about a month, set the package back to Private** (same screen, **Change visibility → Private**). Put the date in your calendar.
   After that the NAS can no longer pull new versions, so go back to the file import steps above. Versions already on the NAS keep running.
Not tried on MinisCloud.

**Passkeys need HTTPS.** Browsers only allow passkeys on an `https://` address with a real name. `http://100.x.x.x:8001` or
`http://192.168.1.9:8001` will not work for passkeys. See "Passkey sign-in" below; Tailscale can give the NAS an HTTPS name.

## Update with one click (only for a NAS where you can open a terminal)
This downloads the newest **approved** release from the private image store, tries it on the **test copy**, and only then (after you
type YES) updates the **live** copy. It takes the verified backup first and switches back by itself if the new version does not start.
Nothing updates by itself; no `latest` image; only a release that Vijay created is ever used.

**How a release gets approved (Vijay, not an agent):**
1. A pull request raises the number in the `VERSION` file. All checks must be green. Vijay merges it.
2. Vijay creates the tag on `main`: GitHub, **Releases, Draft a new release**, tag `v` + the version (for example `v0.29.0`), Publish.
3. GitHub builds the image from exactly that commit and publishes it as a **private** package (`.github/workflows/release-image.yml`).
   It refuses if the tag does not match `VERSION`, if the checks had not passed, or if that version was already published.
   Open the run's summary: it shows the **image fingerprint** and the commit. Also check the package is **Private**
   (GitHub, your profile, Packages, `studioos-app`, Package settings).

**One-time setup on the NAS** (Vijay; none of this has been tried on the real NAS):
1. The StudioOS folder on the NAS must be a Git checkout that can read the private repository: add a **read-only deploy key**
   (repository Settings, Deploy keys, leave "Allow write access" off) and set `origin` to the SSH address.
2. Let the NAS download the private image: create a GitHub token that can **only read packages** (a classic token with `read:packages`),
   then on the NAS run once `docker login ghcr.io -u <your-github-name>` and paste the token when asked. It is kept in Docker's own
   credential store, never in a StudioOS file.
3. In the live env file set `STUDIOOS_REGISTRY_IMAGE=ghcr.io/<your-github-name-in-lower-case>/studioos-app`
   (and keep `BACKUP_PATH` and `FILES_PATH` set; the update refuses to run without them).
4. The test copy (`.env.test`) must already exist (`ops/make-test-copy.sh`).

**To update:** on the NAS, in the StudioOS folder, run `ops/update.sh`.
- `ops/update.sh --check` only says whether a newer release exists.
- It asks, tries the test copy, then asks again before the live copy. Look at the test copy in your browser in between.
- `ops/update.sh --yes` skips the questions; the test copy still has to pass before the live copy is touched.
- If the test copy fails, or you answer anything but YES, the live copy is not changed and the folder goes back to how it was.

**From your iMac or Windows PC instead** (optional): copy `ops/one-click/Update StudioOS.command` (iMac) or `Update StudioOS.bat`
(Windows) to your desktop, create the settings file the top of that file describes (`NAS_HOST`, `NAS_USER`, `NAS_DIR`; no password,
use an SSH key), and double-click it. It only connects to the NAS and runs `ops/update.sh` there. Not tried on a real Windows PC yet.

**To go back to the previous version:** `ops/rollback.sh --to <old version>` (code only, keeps all data). The earlier image must still
be on the NAS, so **never run `docker image prune -a` or `docker system prune -a`** there. `ops/rollback.sh --restore-db <backup>`
also puts the database back, keeping the current one under a new name.

**What can go wrong, in plain words:**
- *"Could not download ..."*: the NAS is not signed in to the image store (setup step 2) or the token expired; make a new read-only token.
- *"not built from the files in this folder"*: the downloaded image does not belong to the release the folder is on. Nothing was changed. Do not use it; tell the developer.
- *"files ... were edited by hand"*: someone changed a tracked file in the StudioOS folder. Put it back (`git status` shows which), then run again.
- *"Another update seems to be running"*: delete the `.update.lock` folder only if you are sure none is.

## Phone alerts (notices on the iPhone lock screen)
One-time setup, done by you on the server (an agent never touches the settings file):
1. Make the key: `python ops/make_vapid_key.py`. It prints one line starting `STUDIOOS_VAPID_PRIVATE_KEY=`.
2. Paste that line into the server's settings file (the env file), keep it private like a password, and restart StudioOS. Keep the same key forever: a new key switches everyone's phone alerts off until they turn them on again.
3. On each iPhone (iOS 16.4 or newer): open StudioOS in Safari, tap Share, then **Add to Home Screen**. Open StudioOS **from the Home Screen icon**, sign in, tap the bell at the top, then **Turn on phone alerts** and allow Notifications. A test alert should arrive within seconds.
4. Set `STUDIOOS_APP_URL` to the staff address too (for example `https://app.sensestudios.in`): Apple refuses alerts from a server that gives no real contact address.
Alerts are on by default: once the key is set, each phone that has not chosen yet shows a **Turn on phone alerts** message after sign-in (the phone itself requires that one tap). **Not now** asks again after 7 days. Each time StudioOS opens it checks the phone is still registered and repairs it. **Turn off** under the bell stops this on that phone.
Phone alerts are used for Needs-action and Urgent notices, and for holidays. Other normal notices stay in the bell list. An overdue task is told to the person on the first day, to their manager (People, Job, Reports to; every manager when none is set) after one more working day, and to the Admin after three. Quiet hours (9 pm to 7 am by default) hold everything except Urgent. The alert on the lock screen shows only the notice title; the details are fetched inside the app after you sign in.
The server must be able to reach Apple's push service (`web.push.apple.com`), Google's (`fcm.googleapis.com`) and Mozilla's (`updates.push.services.mozilla.com`).

## Attendance (checking in from a phone)
1. In the office, on a phone, open **People, Attendance, Office and times** as the Admin. Tap **Use this phone's place**, check the area (100 m) and times (10:00, late after 30 minutes), then **Turn on check-in**. Nothing happens for anyone until this is done.
2. Everyone taps **Check in** on Home. In the office the place is enough; anywhere else StudioOS asks for a selfie. The phone asks once to allow location. With no signal the check-in is kept on the phone and sent later (up to 48 hours); the approver is told the time is the phone's own.
3. The Admin approves under **Attendance, To approve**. Until then the day is not counted as present. A refused check-in needs a reason and can be tried again.
4. Reminders: "time to check in" at each person's start time, one list of who is late or missing to the Admin and managers just after the late time, and waiting check-ins to the Admin at 11 am and 5 pm. None on a day off, a holiday or leave. The Admin is never chased.
5. Part-time staff: **People**, open the person, **Change**, **Job**, tick their own working days and times. Leave and capacity use those days too.
Exact places and selfies are deleted from the database 50 days after the check-in; older database backups still hold them until those backups are removed. Before go-live, ask your lawyer or accountant to check the notice staff get about location and selfies, and how long attendance must be kept.

## Tasks and projects day to day
- **Tasks** (the Tasks page and each project's tasks) show what is still to do. **Show completed** under the list brings back finished
  ones; a search finds them too. The board view always shows every stage.
- **Projects** hides closed jobs. **Show closed** brings them back.
- **Weekly update:** open a project, then **Overview**, **Write this week's update**. Admin, managers and architects can write one.
  An update cannot be edited or deleted; post a newer one to correct it. There is no Friday reminder yet.
- **Waiting on client** (same screen) lists files you asked the client to approve and, for Admin, managers and accounts, unpaid
  invoices. Other things you are chasing are not listed there.
- **Pin project** (same screen) puts it first in your own list.
- **Sensy** follows the same rules and can tell you a project's latest update and what is waiting. It does not write updates.

## Inviting people, signing in and forgotten passwords
1. Under **Team and roles**, press **Invite someone** and give their name, email and role. The link works once, for 7 days.
   Invitations nobody used stay listed, marked **Link expired**, with a **Send again** button.
2. They choose a password and then fill in their profile: name and phone are needed, a photo is optional and shows beside
   their tasks. Anyone without a phone number on their account, the owner included, is asked for it once after signing in.
3. People sign in with their **email or username**.
4. **Forgot password?** emails a link that works once, for 30 minutes. It needs the mail settings and `STUDIOOS_APP_URL`
   described under "Email notices" below. Without them the screen asks for the phone codes instead. Two-factor login is
   still asked for after a new password.
5. Email invitations and reset links are not used when passwords are switched off (passkeys only).

## Email notices
Email notices are the same notices as the bell and phone alerts, also sent by email. Each person chooses under the bell,
**Email and calendar**: **No email**, **Only things that need me** (Needs-action and Urgent, the default) or **Every notice**.
1. Email uses the mail settings that already exist for emailed summaries, in the server's settings file (the env file), never in
   the app: `STUDIOOS_SMTP_HOST`, `STUDIOOS_SMTP_PORT` (587), `STUDIOOS_SMTP_USER`, `STUDIOOS_SMTP_PASSWORD`, `STUDIOOS_SMTP_FROM`.
   compose.yaml already passes them to StudioOS. Any mail service that offers SMTP works, for example Google Workspace or Gmail
   (with an app password made for StudioOS, not your normal password) or Zoho Mail. Keep the password private like any other.
2. Set `STUDIOOS_APP_URL` to the staff address, for example `https://app.sensestudios.in`, so emails can link to StudioOS and
   calendar links use the right address. Restart StudioOS.
3. Each person needs an email address on their StudioOS account. Anyone without one is asked for it right after signing in
   (or the next time they open StudioOS) and cannot go further until it is saved. Open the bell, then **Email and calendar**, then
   **Send me a test email**.
Each email arrives as a card in StudioOS colours: a label (Urgent, Needs your action or For your information), the notice,
each task on its own row and an **Open in StudioOS** button. It also carries a plain-text copy for older mail apps. The card
loads nothing from the internet (no pictures, fonts or tracking), so it looks the same everywhere.
So that an AI assistant reading the mailbox or calendar can tell what is happening, every email also carries the same facts
in fixed forms: a "Details" block at the end (notice number and type, urgency, and for each task its number, project, due
date, status, priority and who it is assigned to), a "What to do" line, `X-StudioOS-Notice`, `-Type`, `-Urgency` and `-Tasks`
mail headers, and a schema.org JSON-LD block in the card. Each calendar event's notes carry the same task facts, what to do
and a link back. The subject reads `[StudioOS] Urgent: ...`, `[StudioOS] Needs your action: ...` and so on.
Rules: quiet hours hold email like phone alerts (Urgent still goes at once); a notice is emailed once and never more than a
day late; a site engineer (or anyone whose role may not see amounts) never gets an amount by email: a task with an amount is
left out of their email and counted as "and 1 more in StudioOS", and the other tasks still show.
Books notices go only to Admin, Accounts and Manager (the roles that see amounts); a reversal goes to Admin and Accounts.
They are: client invoices past due, and due within 3 days (each morning); supplier bills past due (Urgent) and due within
3 days (each morning); a client payment recorded (For your information, so only "Every notice" emails it); a Books entry
reversed, with its reason; drafts waiting for approval (each morning, Admin and Manager); bank lines to match; a budget
passed; last month not closed. Their emails list each invoice, bill, payment, reversal or draft with its number, client or
supplier, project, due date and days late, the amount still owed and its status, read from Books when the email is written,
so a bill paid in the meantime drops out. The `X-StudioOS-Records` header names them (for example `invoice:12,invoice:14`) and
the JSON-LD block describes invoices and bills as schema.org `Invoice` (due date, amount due in INR, client or supplier).

## Connect Google (sign in with Google, reminders in Google Calendar)
Set up once by the owner:
1. Open https://console.cloud.google.com, make a project, and under **APIs and services** switch on **Google Calendar API**.
2. Set up the **OAuth consent screen**. With Google Workspace choose **Internal**. With ordinary Gmail choose **External**,
   then **publish** it: while it says "Testing", Google ends each connection after 7 days. Google may show staff an
   "unverified app" warning until you ask Google to verify it.
3. Under **Credentials**, make an **OAuth client ID** of type **Web application**, with this redirect address:
   `<STUDIOOS_APP_URL>/api/auth/google/callback` (for example `https://app.sensestudios.in/api/auth/google/callback`).
4. In the server's settings file set `STUDIOOS_GOOGLE_CLIENT_ID`, `STUDIOOS_GOOGLE_CLIENT_SECRET` and `STUDIOOS_APP_URL`.
   The two-factor key file must be set too (it encrypts Google's key). The scheduler must be on. Restart StudioOS.

Each employee, once: sign in as usual, open the bell, then **Email, calendar and quiet hours**, then **Connect Google**.
After that **Sign in with Google** works for them, and their dated tasks appear in a **StudioOS tasks** calendar with a
reminder at 9 am the day before. StudioOS cannot read their mail or other calendars. Google sign-in is not offered to
accounts with two-factor codes, or when passwords are switched off. When someone leaves, make their account inactive:
Google sign-in and calendar updates stop (events already in their calendar stay).

## Calendar link (tasks in Google Calendar)
Each person can put their own open StudioOS tasks that have a due date into Google Calendar (or Apple or Outlook Calendar).
Open the bell, then **Email and calendar**, then **Get my calendar link**, and copy the link. In Google Calendar on a computer:
next to **Other calendars** press **+**, choose **From URL**, paste the link, then **Add calendar**. Google reads the link by
itself, usually every few hours, so a change in StudioOS takes a while to show. It is one-way: StudioOS stays the record.
- The link is private: anyone who has it can see that person's task names. **Make a new link** stops the old one at once;
  **Switch off** stops it completely. An inactive person's link stops working.
- Google's servers read the link without signing in, so the address `/cal/` must stay reachable from the internet. If you
  later put Cloudflare Access in front of the staff address, add a bypass rule for the path `/cal/` only.
- A full two-way Google Calendar connection (StudioOS writing events straight into Google, or reading your free time) would need
  a Google Cloud project with the Calendar API, an OAuth consent screen and a client ID and secret kept in the settings file.
  It is not built; the link above covers tasks with due dates without any of that.

## Passkey sign-in (staff) — step 1 and 2 of PASSKEY_PLAN.md
Passkeys let staff sign in with a fingerprint, face or screen lock. Passwords still work next to them for now.
1. **Pick the permanent staff address.** Use the https name staff already open (for example the Tailscale name from `tailscale serve`).
   In the live env file set `STUDIOOS_WEBAUTHN_RP_ID` to that name **without** `https://`, and `STUDIOOS_WEBAUTHN_ORIGINS` to the full `https://…` address.
   **Passkeys are tied to this name. If the name changes later, every passkey stops working**, and each person must add new ones.
2. Leave both settings empty to keep passkeys off (the sign-in button is then hidden).
3. Restart, then each person opens **My account → Passkeys** and adds one on each phone or computer, plus a spare.
4. Passkeys only work on the real address. They do not work on an IP address or over plain `http://`.
5. **Sign-in links (Team screen, Admin only).** **Sign-in link** makes a one-time link for a person. They open it on their own phone or
   computer and create a passkey, with no password. **Lost device** makes a recovery link: when it is used, all their old passkeys stop
   working and they are signed out everywhere. A link works once, expires in 24 hours, and a new link cancels the older one. Give it to
   them in person or by phone, not in a group chat. The Admin can also add a person with **no password** through the API (leave
   `password` out); the answer carries their first link.
6. **If the owner (Admin) is locked out,** on the server run (like the other `python -m studioos.…` commands, inside the app container):
   `python -m studioos.passkey_recover --user admin --reason "lost phone"`
   It prints a one-time link and writes the event to the audit history. Practise this on the **test copy** before you ever need it.
7. Test copies delete every passkey and link when they are made, so nobody can sign in to a test copy with a live passkey.
8. **Confirming sensitive actions.** Where StudioOS asks for your password (and a code), a person who has a passkey sees
   **Confirm with my passkey instead**. It covers: creating an AI connector key, setting up or turning off two-factor login,
   replacing recovery codes, and adding another passkey. The password way still works. (Money approvals never asked for a
   password; they keep their two-person rule unchanged.)
9. **Admin two-factor rule:** with `STUDIOOS_REQUIRE_ADMIN_2FA=true` the Admin still has to set up an authenticator app, even when
   signing in with a passkey. Changing that so a passkey counts is part of the step that turns passwords off.
10. **Clients (portal):** on the project's **Client portal → Setup** tab each person has **Sign-in link** and **Lost device**.
    The Admin and any **manager** can make these links (a manager sees a **Sign-in links** tab with only those two buttons; adding
    people, switching them off and the portal address stay with the Admin). Every link is recorded in the audit history with who made it.
    Give it to the client in person, by phone or by WhatsApp; no email or SMS setup is needed for clients who use passkeys. The client opens
    the link on their own phone or computer (on their own project address) and creates a passkey. A client passkey works only on that
    one project's address. Needs the portal domain from the "Client portal" section above; the link is a normal `https://` address.

## Staff address with a Cloudflare Tunnel and your own domain
The real set-up, in order, with the mistakes made and how to avoid them: `WEB_ADDRESS_SETUP_RECORD.md`.

Gives staff a real `https://` address with no open router port. Use a subdomain such as `app.yourstudio.com`; keep the public
website on the main name. The staff address must never change once people add passkeys.
1. **Put the domain's DNS on Cloudflare** (free plan). First copy every existing record (website, email MX and TXT) so nothing breaks
   when the nameservers change.
2. In Cloudflare **Zero Trust → Networks → Tunnels → Create a tunnel (Cloudflared)**, name it `studioos`, and copy the token.
   Put it only in `.env.live` as `CLOUDFLARE_TUNNEL_TOKEN=...`. Never paste it in chat.
3. On the tunnel's **Public hostname** tab add `app.yourstudio.com`, type **HTTP**, URL **`app:8000`**.
4. Add this service to the Compose project (pick the current stable `cloudflared` tag from Docker Hub) and redeploy:
   ```yaml
     tunnel:
       image: cloudflare/cloudflared:<stable tag>
       command: tunnel --no-autoupdate run
       environment:
         TUNNEL_TOKEN: ${CLOUDFLARE_TUNNEL_TOKEN:?Set CLOUDFLARE_TUNNEL_TOKEN in the env file}
       depends_on:
         app:
           condition: service_healthy
       restart: unless-stopped
   ```
5. In the live env file set `STUDIOOS_SECURE_COOKIE=true`, `STUDIOOS_WEBAUTHN_RP_ID=app.yourstudio.com` (no `https://`),
   `STUDIOOS_WEBAUTHN_ORIGINS=https://app.yourstudio.com`, and `STUDIOOS_TRUSTED_PROXIES` to the Docker network of the tunnel
   (for example `172.16.0.0/12`; check with `docker network inspect <project>_default`). Without it every sign-in attempt looks like
   it comes from the tunnel and the failed-sign-in limit is shared by everyone.
   **Leave `STUDIOOS_PUBLIC_HOST` empty**: it is the address of the AI connector and hides the staff pages on that name.
6. Open `https://app.yourstudio.com`, sign in with your password, and add passkeys (see "Passkey sign-in"). Do not switch passwords off yet.
7. Keep the app port closed on the router. Optional: put **Cloudflare Access** (an email sign-in) in front of the name as a second gate
   for the first weeks, and a Cloudflare rate-limiting rule on `/api/auth/login`.

## Switching passwords off (staff and clients)
Do this only when Vijay says so. Two separate switches in the live env file, both `false` until then:
- `STUDIOOS_PASSWORDLESS=true` — staff can sign in only with a passkey. Passwords, "forgot password" and "change password" stop working;
  the add-person form drops its password box and makes a one-time link instead. The Admin no longer needs an authenticator app.
- `STUDIOOS_PORTAL_PASSWORDLESS=true` — clients can sign in only with a passkey. Emailed or texted codes stop working.

**Before you switch:**
1. Every active staff member (the Admin too) needs **2** passkeys; every client on a switched-on portal needs **1**.
   Check: `python -m studioos.passkey_preflight` (lists each person who would be locked out; changes nothing).
2. Make sure `STUDIOOS_WEBAUTHN_RP_ID` / `STUDIOOS_WEBAUTHN_ORIGINS` are set (staff) and `STUDIOOS_PORTAL_DOMAIN` (clients).
3. **Recovery drill on the test copy first** (the test copy has `STUDIOOS_PASSWORDLESS=false`, because test copies delete all passkeys):
   run `python -m studioos.passkey_recover --user admin`, open the link on a spare device, create a passkey, sign in with it.
   Do not switch the live copy until this has worked once. Also try **Lost device** for one test person.
4. Real-device check: an Android phone, a Windows PC, an iPhone and an iMac each create a passkey and sign in; also sign in on a PC or
   iMac using the phone's passkey (the "use my phone" QR code).
5. Take the usual verified backup (`ops/backup-now.sh`).

**Switching:** set the flag to `true`, then restart (`ops/start.sh`). StudioOS repeats the pre-flight check at start-up and refuses to
start, naming the people, if anyone would be locked out. After it has started once, a person added later is not checked again; give
them a sign-in link as usual.

**Going back (rollback):** set the flag to `false` and restart. Anyone who still has a password can sign in with it again; accounts
made with no password need a sign-in link first. Passkeys stay registered.

**If the Admin is locked out:** on the server run `python -m studioos.passkey_recover --user admin`, as in the section above.
Test on the test copy first, on an Android phone, a Windows PC, an iPhone and an iMac.

## Optional WhatsApp chat reminders

Set `STUDIOOS_CHAT_WHATSAPP_WEBHOOK_URL` and `STUDIOOS_CHAT_WHATSAPP_WEBHOOK_TOKEN` for the configured provider.
Each person turns reminders on in Chat. The morning job sends at most one reminder per day to their saved work
number. It posts `to`, `via` (`whatsapp`), and a generic `text` to the HTTPS webhook using Bearer authentication.
The provider sends the approved WhatsApp template. The reminder contains no project names, task details, or amounts.

## AI usage and model choices

The Admin can open **Settings → AI usage and quality** to see the last seven days of metered calls, reported spend,
reservations, slow calls and chat feedback. A call with missing billing data stays reserved against the daily cap.

To offer additional chat models for the active provider, set `STUDIOOS_MODEL_RATES` to a JSON object keyed by
`provider:model`. Each entry needs `input` and `output` prices in USD per million tokens, with optional
`cache_read` and `cache_write` prices in the same units. Use the provider's published prices. Leaving a model choice
empty in Settings uses the active model. `STUDIOOS_DAILY_USD_CAP` still applies across all models.

To opt in to Claude prompt caching, set `STUDIOOS_CLAUDE_PROMPT_CACHE=true` and configure both cache prices for
each Claude model you plan to cache. StudioOS marks the fixed instructions for reuse and bills based on reported
usage. Reservations use the highest applicable input price. The agent chat uses the same switch: the rules and the form
list are then read once and reused in every later step, which also makes answers start sooner.

`STUDIOOS_CLAUDE_QUICK=true` (Settings > All settings > "Quicker Claude answers") asks Claude 5 models to think less before
each chat reply. It is faster and cheaper, and may ask more questions or miss a detail. It is off by default.

### AI analyst in chat (`STUDIOOS_AGENT_CHAT`, `STUDIOOS_AGENT_DRAFTS`)

Both default to `false`; the existing chat is unchanged while they are off. With `STUDIOOS_AGENT_CHAT=true`, a plain
question (one that opens like a question and contains no change word) is answered by an agent that queries a private,
read-only copy of only the data that person may see (`ONTOLOGY.md` section 3c). It can show tables and bar charts, and
roles that may read Books also get the app's own Books reports for money figures. It makes up to four model requests
per message (five with drafts on), each metered against the daily cost cap. A failed or refused answer says "No record changed".
With `STUDIOOS_AGENT_DRAFTS=true` as well, every message goes to the agent and it may propose one change per message
through the same validations as the forms. The server creates one pending ticket and the chat shows it on the
Approve card; nothing is saved until a person approves, and the two-person rule still applies.
The draft tools also need `STUDIOOS_CHAT_CARDS=true`; without it the agent can answer but cannot propose changes.
The agent first receives only a short list of the forms that person may use (`open_form`); a form's fields are sent
once the agent opens it for the message. Sending every form's fields with every question made an Admin's first request
about 29,500 bytes against the default 30,000-byte limit, so a lookup round was refused; it is now about 8,000.
In the same way `describe_data` first returns only the table names; the agent then asks for up to four tables' columns.
Every provider reply passes its token usage to the cost meter (`providers._metered_live_request`); a reply without
usage is refused, so the agent chat needs a provider that reports usage. `tests/test_agent_chat_metering.py` runs the
chat through the real meter with a scripted provider.
Besides the form drafts, the agent can draft a project note (saved as a site report), a comment on a task, or a new
task, so a fact that fits no form is still kept for approval. Each is offered only to roles that may propose it
(`roles.INTENT_RULES`). The agent also receives the conversation's last few turns (`context_manager`, same person,
same conversation, only while their project access is unchanged), masked like the message.
Both have only been exercised with scripted replies. Run a live check on a fictional environment before enabling
them for real use. Set both to `false` to return to the existing chat.

The reply appears on screen as it is written. Set `STUDIOOS_CHAT_STREAM=off` to show it only when it is complete (default
`on`). Live text is a preview: the saved reply always replaces it. A reply stopped half way is not kept.
If the AI service cannot be reached, a plain request such as "show tasks" is answered from the records; anything else
gets a message saying what went wrong.

### Chat record cards

`STUDIOOS_CHAT_CARDS` defaults to `false`. Leave it off while the full chat-first rollout is under review.
Set it to `true` on a disposable fictional environment to exercise governed queries and the card UI.
For model-selected lookups, enable `STUDIOOS_CHAT_CONVERSATION` and choose OpenAI as the provider (Claude uses Agent chat instead). The personal open-task card also works in the offline demo.
Staff see the records and fields their role and project access permit. Task card changes create drafts for the existing review flow. Sales, Books, and site expense drafts use the same validations as their screens. Project assignments drafted in chat require the owner’s approval before access changes.
A button is usable for ten minutes and once per card action. Ask for the task again to get fresh buttons.
Set the switch to `false` to return to the existing chat and views paths. Previously served query results are hidden in chat history while the switch is off.

Clients that implement the StudioOS card catalog can pass `"card_protocol": "a2ui-v0.9.1"` to `/api/chat`. The
final reply carries an ordered `a2ui` message array for that catalog. StudioOS validates
the component tree before conversion. The browser uses the built-in renderer with its existing format.

## Chart of accounts: moving, merging, opening balances (v91)

Every chart change is an approval ticket; a person reviews it before anything posts.

- **Move entries** (Chart of accounts, Chart tools, Move entries): pick the "from" account, tick the entries, give a reason of at least 10 characters. Approval posts one correcting journal per moved entry, dated like the original (or today). The original is never edited. A line can be moved once; to undo, move the correcting line back. Customer, supplier and bank accounts (control accounts) cannot be moved this way.
- **Merge accounts**: moves every entry (up to 500) to the account that remains, makes the old account inactive and keeps its name as another name for the remaining account.
- **Opening balances**: enter them once, before other entries. If debits and credits differ, the difference is posted to "Opening Balance Adjustments" and shown on the card; ask the accountant to clear it. To correct an opening, reverse the opening journal and enter it again.
- **Period lock area "Accounts"**: locking a month in this area blocks manual journals, typed entries, moves and openings dated in that month.
- **Account codes and default accounts**: changes apply to entries made from now on.
- **Moved entries report**: Books reports, `moved-entries` (CSV export supported).
- **Database**: version 91 adds columns and four tables (additive only). It touches `db.py` and a migration, so the pull request waits for the owner's yes before merge.

## Banking, reports, tags and fixed assets (v93 to v100)
All of these are approval tickets; a person reviews before anything posts. Nothing here is tagged or deployed by an agent.
- **Reconcile a bank period** (Reports, More Books tools, Bank reconciliation): needs every statement line in the period matched or set aside, and the closing balance to agree to the paisa. A reconciled period is locked: no match, un-match or posting dated inside it until the latest period is undone.
- **Saved and scheduled reports** are preferences. A schedule sends an in-app notice with a sign-in link; figures are never sent. Scheduled notices go out with the owner's daily check.
- **GSTR-2B check:** upload the portal JSON or a CSV; nothing is saved. A difference of ₹1 or less in a tax head counts as matched.
- **Fixed assets:** register an asset, then post depreciation one month at a time, in order. A posted month is undone like any journal, by a reversal ticket.
- **Reverse charge:** on the supplier bill pick the kind (transport, legal, import of services, unregistered rent) and set line GST to 0%. The bill posts Input and Output GST for the tax, so GSTR-3B shows both and the supplier is owed the bill value only. The note under the field says how the supplier's tax profile treats GST.
- **Report columns and filters:** More reports can be limited to one account or one supplier or client (day book, journal report, ledger, expense reports) and the columns can be hidden and reordered; saved reports and the PDF keep the choice.
- **Bank import mapping:** the columns used for a bank's last import are offered again, for everyone, when the next file has the same column names.
- **Yearly budgets:** Books, More tools, Yearly budgets. One account (optionally for one project) for a whole April-to-March year, or copy a year to the next with a rise. Each is one ticket. Budget vs actual in More reports covers up to 24 months.
- **Journal tools:** Books, More tools, Journal tools. Copy a posted journal, save and reuse a template, import up to 50 journals from a CSV (one ticket), print a journal. "Reverse on a date" only plans it: on that day the daily job drafts the reversing journal as a ticket, and a person approves it. If the date falls in a closed period the draft is skipped and the reversal must be done by hand. The Year-end adjustments report lists journals entered after their financial year ended.
- **Rollback:** the migrations only add columns, tables and indexes. To roll back, restore the pre-migration backup the app takes before a schema change.

## Connect Todoist

Each person can have their open tasks kept in their own Todoist.

1. The two-factor key file must be set (it encrypts the token) and the scheduler must be on. Nothing else is needed on the server.
2. The person opens the bell, then **Email, calendar and quiet hours**.
3. In Todoist they open **Settings, Integrations, Developer**, copy the API token and paste it into **Connect Todoist**.

Within a few minutes their open tasks appear in the Todoist Inbox. New, changed, finished and deleted tasks follow.
It is one-way: StudioOS stays the record. Disconnect stops the updates and leaves the tasks already in Todoist.

## Sending record updates to another program (off by default)

Set `STUDIOOS_UPDATES_URL` (an https address) in the server's environment and restart. Each time a custom record is
created, changed or deleted, StudioOS sends that address one small message: what happened, the record type, the record
number and the time. No field values, names or amounts. Set `STUDIOOS_UPDATES_SECRET` to have each message signed in the
`X-StudioOS-Signature` header. A message that cannot be delivered is logged and not sent again. Unset the address to stop.
