# StudioOS: first install on your NAS

Written from GitHub `main` at commit `928c5c5` (version 0.28.1). **None of these steps has been run on a NAS.**
The folder paths are the Synology examples; change them if your NAS is different.
Never paste passwords, keys or `.env` files into chat or email.

## Before you start
- The NAS has Docker with `docker compose` (Synology: Container Manager), Tailscale, SSH switched on, and internet access.
- A USB drive (or second NAS, or cloud-synced folder) for the second copy of live backups.
- In the Tailscale admin console, HTTPS certificates are switched on.
- This release has not had a full-month qualification (see `HELD_FOR_OWNER.md`). Run your old way of working alongside it at first.

## 1. Pack a clean copy (on your PC, PowerShell, in the project folder)
```powershell
git fetch origin main
```
```powershell
git -c core.autocrlf=false archive -o "$HOME\studioos-main.tar.gz" 928c5c565245b19c407597939cd55eed98775c5f
```
This packs only what is on GitHub `main`, not your unfinished local files.
Copy `studioos-main.tar.gz` from your user folder to the NAS.

## Instead of steps 1 and 2: fetch straight to the NAS
This works only while the GitHub repository is public. On the NAS, over SSH:
```bash
sudo mkdir -p /volume1/studioos/app
cd /volume1/studioos/app
curl -fL https://github.com/vijaychintala05/ai---studio-os-/archive/928c5c565245b19c407597939cd55eed98775c5f.tar.gz | sudo tar -xz --strip-components=1
```
Then go to step 3. There is no ready-made StudioOS image to `docker pull`; the NAS builds it in step 5.

## 2. Unpack (on the NAS, over SSH)
Skip if you fetched straight to the NAS. Everything from here is typed on the NAS.
```bash
sudo mkdir -p /volume1/studioos/app
sudo tar -xzf /path/to/studioos-main.tar.gz -C /volume1/studioos/app
cd /volume1/studioos/app
```

## 3. Make the folders
```bash
sudo mkdir -p /volume1/studioos/test/{backups,backups-second-copy,files}
sudo mkdir -p /volume1/studioos/live/{backups,files}
sudo mkdir -p /volumeUSB1/usbshare/studioos-live-copies
sudo mkdir -p /volume1/studioos/secrets no-2fa-key
sudo chown -R 10001:10001 /volume1/studioos/test /volume1/studioos/live /volume1/studioos/secrets
sudo chown -R 10001:10001 /volumeUSB1/usbshare/studioos-live-copies
```
If the last line fails, the USB drive's format may not support it. Check that the live backup works in step 7.

## 4. Fill in the settings
```bash
sudo cp env.test.example .env.test
sudo cp env.live.example .env.live
sudo vi .env.test
sudo vi .env.live
```
In **both** files:
- `DB_PASSWORD`, `STUDIOOS_APP_DB_PASSWORD`, `STUDIOOS_ADMIN_PASSWORD`: long, all different. Use only letters,
  digits, `-` and `_`. At least 24 characters for the database, 16 for the others.
- Check every folder path. `NAS_PROJECTS_PATH` must be a folder that exists; StudioOS only reads it.

In **`.env.live`** only:
- `OFFSITE_PATH`: your USB or other off-NAS folder.
- `TWOFA_KEY_DIR=/volume1/studioos/secrets`
- `STUDIOOS_2FA_KEY_FILE=/secrets/twofa.key`
- `STUDIOOS_INTAKE_DIR`: leave as it is.
- Leave AI on `demo`, and the portal and connector off.

## 5. Start the test copy
```bash
sudo bash ops/start.sh --test
sudo bash ops/status.sh --test
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8001
```
The first start takes several minutes. Open the `https://…:8443` address Tailscale prints, from a device on your
Tailscale. Sign in and try it with **made-up data only**: a project, a task, a money entry, an approval, an attached photo.

(If `tailscale` is "not found" on Synology, use `/var/packages/Tailscale/target/bin/tailscale`.)

## 6. Create the two-factor key (once)
```bash
sudo docker run --rm -v /volume1/studioos/secrets:/secrets studioos-app:0.28.1 python -m studioos.encrypt_2fa --create-key /secrets/twofa.key
```
Copy `/volume1/studioos/secrets/twofa.key` to a password manager or a separate USB drive kept away from the NAS.
Do not put it on the backup drive.

## 7. Start the live copy
```bash
sudo bash ops/start.sh
sudo bash ops/status.sh
sudo tailscale serve --bg --https=443 http://127.0.0.1:8000
```
- Sign in as the admin from the `https://` address and set up two-factor.
- Wait a few minutes, run `sudo bash ops/status.sh` again, and check there is a backup and a passed restore test.
- Check the backup also appears in your off-NAS folder.
- Only then enter real data.

Never open ports 8000 or 8001 on your router.

## If a start fails
```bash
sudo docker compose -p studioos-test --env-file .env.test -f compose.yaml -f compose.test.yaml logs --tail 50 migrate app
```
For live: `sudo docker compose -p studioos-live --env-file .env.live logs --tail 50 migrate app`.
Check the output for passwords before sharing it.

## Later
- Updates use `ops/upgrade.sh --test`, then `ops/upgrade.sh`, not these steps.
- After the first week, confirm `STUDIOOS_TRUSTED_PROXIES` (see `RUNBOOK.md`).
