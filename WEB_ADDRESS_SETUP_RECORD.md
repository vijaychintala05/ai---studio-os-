# Putting StudioOS on the web: what was done, in order (record for agents and for Vijay)

Written 3 Dec 2026 (AI price notes added 6 Dec) from the real set-up session. It covers: the NAS Compose file, the Cloudflare tunnel, the address
`app.sensestudios.in`, the link from the website, and every mistake made on the way, so nobody repeats them.

**Rules for any agent reading this** (they come from AGENTS.md and still apply):
- Never ask for, read, paste or commit passwords, API keys, the Cloudflare tunnel token, Compose files with real values, backups or
  anything else from the NAS. Vijay types secrets into his own files. If a secret shows up in a screenshot or chat, tell him to
  change it. Several did during this session (database password, admin password): treat all of them as **already leaked** and
  rotated. Nothing in this file is a real secret.
- Agents never touch the NAS, the live site, Cloudflare or GitHub releases. This file is instructions for Vijay (a business owner,
  not a programmer, on a Windows PC with a Minisforum MinisCloud NAS that has **no terminal**). Use plain words, one step at a time.
- Ask for a screenshot of a *screen*, never of the `environment:` section of the Compose file.

## 1. What the finished set-up looks like

```
 visitor / staff phone
        |  https://sensestudios.in            -> the website (made with ChatGPT Sites; has a "Staff login" link and /login page)
        |  https://app.sensestudios.in        -> Cloudflare (DNS + HTTPS, free plan)
        v
 Cloudflare Tunnel "Studio OS"  (outbound-only: nothing is opened on the home router)
        ^
        |  the `tunnel` container (cloudflare/cloudflared) on the NAS dials out to Cloudflare
        v
 NAS Docker Compose project "studioostest":  tunnel  ->  app:8000   (the StudioOS app)
                                                         backup     (safekeeping every 6 hours)
                                                         db         (PostgreSQL 16, data in a NAS folder)
```

| Thing | Where | Notes |
|---|---|---|
| Domain `sensestudios.in` | registered at GoDaddy, DNS moved to Cloudflare | DNSSEC was off at GoDaddy before the move |
| Website | ChatGPT Sites (hosted by them) | its records in Cloudflare are **DNS only (grey cloud)**: proxying them gave `ERR_SSL_VERSION_OR_CIPHER_MISMATCH` |
| Email | Google Workspace | its MX records were copied to Cloudflare unchanged |
| App address | `app.sensestudios.in` | a CNAME that Cloudflare created by itself when the route was added; it **is** proxied (orange), which is correct |
| Tunnel | Cloudflare One (Zero Trust, Free) -> Networks -> Tunnels -> "Studio OS" | one route: `app.sensestudios.in` -> `http://app:8000` |

## 2. The steps, in the order they were done

### A. Website and DNS (done earlier)
1. Cloudflare account, add `sensestudios.in`, copy the existing GoDaddy records (website, email, verification) across.
2. At GoDaddy, change the two nameservers to the ones Cloudflare shows. Wait for Cloudflare to say the domain is active.
3. Set the website records (`@` and `www`) to **DNS only**. If the site shows a certificate error (`ERR_SSL_VERSION_OR_CIPHER_MISMATCH`)
   or "no site here", this is the first thing to check.
4. Later: GoDaddy auto-renew on and 2-step verification on (the domain is the key to everything).

### B. The app on the NAS (Compose project `studioostest`)
1. Import `studioos-app-<version>.tar` (from the GitHub release) in **Docker -> Local Images**; see RUNBOOK "Updating on the MinisCloud NAS".
2. **Compose -> studioostest -> Edit**. Services: `app` (port `8001` published for the home network), `backup`, `db`, and (step D) `tunnel`.
3. **The database must live in a NAS folder (a "bind mount") and not in a Docker named volume.** See the lesson in section 4.
4. Keep one copy of the real file on the PC and treat it like a password list. Edit it in **Notepad** and paste the whole file into the NAS
   editor (Ctrl+A, Delete, Ctrl+V), then **Save and redeploy**.

### C. The Cloudflare tunnel (one time)
1. Cloudflare dashboard -> **Zero Trust / Cloudflare One** (free plan) -> **Networks -> Tunnels -> Create Tunnel**.
2. Type **Cloudflared**, name it (`Studio OS`), environment **Docker**.
3. The page shows `docker run cloudflare/cloudflared ... --token eyJ...`. **Do not run it.** Copy it to Notepad only. The token is the
   long text after `--token`, starting `eyJ`. It stays on Vijay's PC and in his Compose file, and nowhere else.
4. The **Continue** button stays grey ("No connection detected yet") until the NAS tunnel container is running. Add the `tunnel` service
   (section 3), Save and redeploy, and the page turns green: **"Tunnel connected successfully"**. Then Continue.
5. **Add route** -> **Published application**: Subdomain `app`, Domain `sensestudios.in`, Path empty, Service URL `http://app:8000`
   (`http://`, not `https://`). Cloudflare creates the DNS record itself.
6. Test on a phone with Wi-Fi **off**: `https://app.sensestudios.in` shows the StudioOS sign-in page.

### D. Telling the app its web address (Compose, `app` -> `environment`)
```
STUDIOOS_SECURE_COOKIE: "true"
STUDIOOS_TRUSTED_PROXIES: "172.16.0.0/12"
STUDIOOS_WEBAUTHN_ORIGINS: "https://app.sensestudios.in"
STUDIOOS_WEBAUTHN_RP_ID: "app.sensestudios.in"
```
Leave `STUDIOOS_PUBLIC_HOST` **empty** (it is the AI-connector host and makes the staff pages return "Not found").
Do **not** set `STUDIOOS_PASSWORDLESS` until every person has two passkeys (RUNBOOK "Passkey sign-in" and "Staff address with a
Cloudflare Tunnel and your own domain").

### E. The link from the website
Ask ChatGPT Sites for a small "Staff login" link in the header or footer and a `/login` page whose only button goes to
`https://app.sensestudios.in`. **A plain link, never an iframe** (the app forbids being framed) and **no password box on the website**.

## 3. Reference: the Compose pieces (placeholders only; Vijay types the real values)

The NAS rewrites the file when you save: it sorts the keys and replaces `*anchors` with the literal text. That is normal, so the file you
reopen looks different from the one you pasted. **Quote every value you type**, because a password with `#`, `:` or `@` breaks YAML.

```yaml
x-database-password: &dbpw "PUT_DB_PASSWORD"          # typed once; db, app and backup all use it
name: studioostest
services:
  tunnel:                                              # 2 spaces: same level as app, backup and db
    image: cloudflare/cloudflared:latest
    command: tunnel --no-autoupdate run
    environment:
      TUNNEL_TOKEN: "PASTE_TUNNEL_TOKEN"               # only the part starting eyJ, one pair of straight quotes
    depends_on:
      - app
    restart: unless-stopped
  db:
    environment:
      PGDATA: /var/lib/postgresql/data/pgdata          # a subfolder, so a fresh folder never fights the mount
      POSTGRES_DB: studioos
      POSTGRES_PASSWORD: *dbpw
      POSTGRES_USER: studioos
    image: postgres:16-alpine
    volumes:
      - type: bind
        source: <NAS folder>/studioostest/pgdata4       # a folder, not a named volume
        target: /var/lib/postgresql/data
        bind:
          create_host_path: true
```
The service that Cloudflare points at must be called exactly `app` (the route is `http://app:8000`).

## 4. Lessons learned (each one cost time; check these first when something breaks)

**Data**
- **"Save and redeploy" on the NAS can recreate a named Docker volume and wipe it.** The first live data was lost this way. The database is
  now in a bind-mounted NAS folder and survived a redeploy (checked by Vijay). The uploaded-files volume (`appdata_*`) is still a named
  volume: whether it survives a redeploy has **not** been tested. Test it before real files go in, or bind-mount it (the app runs as user
  10001, so the folder needs the right permissions) or rely on the backup mirror and `restore-files` (`studioos.safekeeping`).
- **PostgreSQL only reads `POSTGRES_PASSWORD` the first time a data folder is created.** Changing the password in the Compose file later
  makes the app say "password authentication failed". Either change it inside the database, or start a new empty folder (below).
  `PGPASSWORD` in `app` and `backup` must be the same text as `POSTGRES_PASSWORD`.
- **A clean start with no commands:** change the database folder name (`pgdata3` -> `pgdata4`) and the files volume name
  (`appdata_v2` -> `appdata_v3`, in every place including the `name:` line at the bottom), put the **new** passwords in, Save and redeploy.
  The app starts empty and takes the new admin password. The old folder and volume stay untouched, so changing the names back restores
  the old data. Take a backup first; delete the old folders only after days of good running.
- One "Connection refused" in the app log right after a redeploy, followed by "Application startup complete", is a harmless start-up race.

**The NAS Compose editor**
- It has no search and no Replace All, and it mangles indentation when you edit by hand. **Edit the whole file in Notepad** (Ctrl+F, Ctrl+H) and
  paste it in. Use spaces, never the Tab key.
- A new service must sit under `services:` at the same indentation as `app:`. Putting `tunnel:` after the `networks:` / `volumes:` /
  `x-database-password` lines at the bottom gives `additional properties 'tunnel' not allowed`.
- `mapping key "X" already defined` = the same setting twice (an old `STUDIOOS_SECURE_COOKIE: "false"` plus a new `"true"`). Keep one.
- A key shown in a different colour from its neighbours, or everything below turning yellow after a delete, means a quote is unbalanced
  (for example `"false''`) or the indentation differs. The "line N" in the error message often points far away from the real mistake.
- `services.app.environment must be a mapping` = one line in the app's settings is not `NAME: "value"` (usually an unquoted password with
  symbols, a placeholder left in, or two lines joined). Quote every typed value.

**The AI and its price check**
- StudioOS refuses to call any model whose price it does not know (it protects the daily cost limit). The chat then says
  "The price for this AI model is not set". Fix: `STUDIOOS_RATE_MODEL` plus the two `STUDIOOS_*_USD_PER_1M` lines must match the exact
  model name, **or** list every model once in `STUDIOOS_MODEL_RATES`, one single-quoted JSON line, for example
  `'{"claude:claude-haiku-5-5":{"input":"0.10","output":"0.50"}}'` (US dollars per million tokens; check the provider's price page).
  There is no catch-all price today. A model that is not listed is refused on purpose.
- Anthropic and Groq keys are Compose settings (`ANTHROPIC_API_KEY`, `GROQ_API_KEY`). `STUDIOOS_PROVIDER`, `ANTHROPIC_MODEL` and the model
  name in `STUDIOOS_MODEL_RATES` must all spell the model the same way. Do not leave two copies of `STUDIOOS_PROVIDER` in the file.
- "I could not turn that into a report" is the report builder's fallback when the AI did not answer (AI refused or off). It is not an AI answer.
- The NAS runs the version of the image that was imported. Chat fixes merged after `v0.30.0` (for example the chart of accounts and trial
  balance answers, with "Open page" buttons) reach the NAS only after a new release is imported (RUNBOOK "Updating on the MinisCloud NAS").

**Cloudflare**
- `Provided Tunnel token is not valid` in the tunnel container log = the token is wrong: the word `--token` or the whole command was pasted,
  the copy was cut off at the `...`, or it is the token of a different (deleted) tunnel. Use the token of the tunnel that has the route.
- Vijay accidentally made two tunnels; only the one that shows **Healthy** and has the route matters. Do not press Cancel in the create flow.
- **Error 1033** ("Cloudflare Tunnel error") on `app.sensestudios.in` = Cloudflare cannot see a connected tunnel: the `tunnel` container is stopped,
  restarting, or has a bad token. Check Tunnels -> status (Healthy / Down) and the container log.
- Wildcard client-portal addresses (`*.portal.sensestudios.in`) are not covered by the free certificate; see the client-portal decision in
  RUNBOOK ("Linking the website and the app").
- The tunnel makes `app.sensestudios.in` reachable by **anyone on the internet**. The sign-in page is the only protection until the steps in
  section 5 are done.

## 5. State on 3 Dec 2026 and what is still to do (in this order)

Done: website linked (staff login link and `/login`); `app.sensestudios.in` live through the tunnel on the free Cloudflare plan; database
in a NAS folder; clean database started with new passwords (`pgdata4`, `appdata_v3`).

Still open:
1. Back up the clean system; copy the `backups` folder off the NAS regularly.
2. Change the database password properly for the live database (it only reaches the app inside Docker, so lower risk) and keep all
   passwords in a password manager, not in Notepad on the desktop.
3. **Close the side door:** remove the published `8001` port from `app` so the only way in is through Cloudflare.
4. **Cloudflare Access** (free) in front of `app.sensestudios.in` (an email one-time code) as a second gate.
5. Admin 2-step sign-in (`STUDIOOS_REQUIRE_ADMIN_2FA`), then switch `STUDIOOS_ENV` from `test` to `production` as its own careful step
   (backup first; production checks stricter settings).
6. Two passkeys per person, practise recovery, then `STUDIOOS_PASSWORDLESS=true`.
7. Test that uploaded files survive a redeploy (see section 4).
8. An uptime monitor (for example UptimeRobot) on `https://app.sensestudios.in`.
9. The AI key: **Anthropic keys are not typed in the app; they are Compose settings** on the `app` service:
   `ANTHROPIC_API_KEY: "sk-ant-..."`, `STUDIOOS_PROVIDER: claude`, `ANTHROPIC_MODEL: claude-haiku-5-5`. Names come from `PROVIDERS` in
   `studioos/providers.py`. Keep `STUDIOOS_DAILY_USD_CAP` and the per-million prices matched to the model.
10. Website enquiry form (needs the `enquiry` listener as one more Compose service and one more tunnel route, for example
    `enquiry.sensestudios.in` -> `http://enquiry:<port>`; see RUNBOOK "Website enquiry form") and the client portal addresses.
    Do these only after steps 1 to 6, so the public form does not open another door early.
11. The first real update to a new version, using the RUNBOOK steps ("Updating on the MinisCloud NAS"), with a backup first.
