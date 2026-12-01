# One-click update on Docker Desktop: plan

Status: **proposal, nothing built.** Needs Vijay's approval. Separate task from the passkey work. Follow `AGENTS.md`.

## Goal
Vijay double-clicks one file on the computer running Docker Desktop and gets the latest **approved** StudioOS version, with a backup first and automatic rollback if it fails.

## Why it is not possible today
`compose.yaml` uses `studioos-app:${STUDIOOS_VERSION}`, built locally by `ops/upgrade.sh`. No image is published, so there is nothing to pull. Docker Desktop has no built-in "update this whole app" button, so the click has to be a small script we provide.

## Design
1. **Publish images.** A release workflow in `.github/workflows/` builds the image and pushes `ghcr.io/<owner>/studioos-app:<version>` (private) **only when Vijay creates a release tag**. Agents never create the tag. The image is built from the same tested code; CI must be green first.
2. **Compose uses the registry image,** pinned to the version in `STUDIOOS_VERSION`. Never `latest`, never auto-update (no Watchtower).
3. **Double-click files:** `Update StudioOS.command` (iMac) and `Update StudioOS.bat` (Windows). Each calls one script, `ops/update-from-registry.sh`, which:
   - reads the newest approved version (a `VERSION` / release marker), shows "Version X is available. Update?";
   - runs the **verified backup** (`safekeeping backup`);
   - runs the **test copy first** and shows the result; only then offers "Update live";
   - `docker compose pull`, runs the existing `migrate` service, recreates the app, runs the health check;
   - **switches back automatically** to the old version if the check fails, same as `ops/upgrade.sh`.
   Reuse the logic in `ops/upgrade.sh` and `ops/_common.sh`; do not weaken its "tested exact image" proof, adapt it to the registry image digest.
4. **Registry login** is a read-only token stored in Docker Desktop's credential store, never in the repo or `.env` files committed anywhere.
5. **Docs:** `RUNBOOK.md` gets a plain-English "Update with one click" section, plus a "go back to the previous version" section.

## Tests and checks
- Script tests with a fake registry: success, pull fails, migration fails, health check fails (must roll back), backup fails (must change nothing), already up to date.
- Image built by CI has the same digest the script verifies.
- Works on iMac (bash) and Windows (Docker Desktop with WSL2); say honestly what was not run on real machines.
- No secrets in the repo; secrets scan green.

## Open questions for Vijay
1. Which computer runs the live app: the iMac, a Windows PC, or something else? (Docker Desktop on a PC that sleeps or restarts is not ideal for live business data.)
2. OK to use a private GitHub registry (`ghcr.io`) for the images?
3. Where does the current live copy keep its backup folder and files folder (`BACKUP_PATH`, `FILES_PATH`)? The script must not touch them.
