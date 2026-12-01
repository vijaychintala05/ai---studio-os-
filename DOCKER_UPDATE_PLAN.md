# One-click update on Docker Desktop: plan

**Correction (1 Dec): the real setup is different.** Vijay's chat "Application deployment" shows StudioOS runs on a MinisCloud NAS managed only through its web screens: images are imported from a `.tar` file (Docker → Local Images → Import Image) and the Compose file (project `studioostest`, `pull_policy: never`) is pasted into Compose → Save and redeploy. There is no Git folder, terminal, `.env.live` or `ops/` scripts on the NAS, so `ops/update.sh` below does **not** fit that setup. What fits it: the release workflow now also attaches `studioos-app-<version>.tar` to the GitHub release, and `ops/set-compose-version.py` changes only the image lines of the saved Compose file. See RUNBOOK.md "Updating on the MinisCloud NAS". Whether MinisCloud can pull from a private registry could not be confirmed from the web (its documentation does not say); `ops/set-compose-version.py --registry` is ready if it can.

Status of the terminal-based design: **built, not yet run on a real NAS** (branch `claude/vibrant-fermi-8n35t7`). What exists: `.github/workflows/release-image.yml` (publishes the private image on a `vX.Y.Z` tag), `ops/update.sh` (the one-click entry point), `ops/_registry.sh` (downloads the image and proves it belongs to this checkout), a small registry branch in `ops/upgrade.sh`, `ops/one-click/` (iMac `.command` and Windows `.bat` wrappers that run it on the NAS over SSH), 70 script tests with a pretend docker and a real local Git repository, and the plain-English steps in `RUNBOOK.md` ("Update with one click"). Differences from the design below: the update runs on the NAS first, as Vijay chose; the folder is moved to the release tag (so the scripts and compose file match the image); the image is tied to the checkout by the `org.opencontainers.image.revision` label rather than by a digest written into the repository (a digest cannot be committed before the image exists); the exact-image proof from `ops/upgrade.sh` is kept unchanged. Not tested: the GitHub workflow itself (it only runs on a real tag), a real registry login, the real NAS, Windows, a real SSH connection. Follow `AGENTS.md`.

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

## Answers from Vijay
- **Images:** stored privately (private GitHub Container Registry, same account as this private repo). The NAS gets a read-only token.
- **Where it runs:** the live app lives on the **NAS**, not on the iMac or PC. So the update runs against the NAS's Docker, not Docker Desktop on a personal computer.

### What that changes
- The one-click file can no longer assume Docker Desktop is the live host. Two ways, the agent should build the first and keep the second as an option:
  1. **Runs on the NAS** (a script in the NAS's task scheduler or Container Manager "project", started by hand from the NAS web page), same steps as above.
  2. **Double-click on the iMac or PC** that connects to the NAS over SSH (or a Docker remote context over Tailscale, see `RUNBOOK.md`) and runs the same script there.
- The NAS brand and its Docker version decide the exact steps (Synology Container Manager and QNAP Container Station differ). The agent must **ask Vijay which NAS** before writing the NAS-specific part.
- `AGENTS.md` still applies: agents never touch the NAS, never deploy. The agent writes and tests the scripts only (with a fake registry and fake NAS); Vijay runs them.

## More answers from Vijay
- **NAS:** a Minisforum NAS. These are general-purpose boxes that run whichever operating system the owner installed, so the brand alone does not say how Docker is managed. **The agent must ask Vijay which operating system is on it** (for example TrueNAS, Unraid, fnOS, or plain Linux such as Ubuntu or Debian) and read `RUNBOOK.md` for how the current live copy is started, before writing any NAS-specific step. Do not assume Synology or QNAP tooling.
- **Backups and files:** live in a **private pool** on the NAS (a storage pool or dataset only StudioOS uses). The exact paths are whatever `BACKUP_PATH` and `FILES_PATH` already say in the live env file; the agent must not read that file (AGENTS.md), so Vijay supplies the two paths in the pull request or the runbook step. The update script must only read them from the environment it is given, never move, mount over or delete them, and must refuse to run if either is missing or empty.

## Operating system: Minisforum's own NAS OS
Vijay says the NAS runs Minisforum's own operating system. Nothing in this repository or in what we know says how that system handles Docker, compose files, scheduled tasks or SSH, so **none of it is assumed**:
- Before writing any NAS-specific step, Vijay checks and reports: (1) does the NAS OS have a Docker or "Container" app, and does it accept a compose file or project; (2) can it pull from a private registry (GitHub `ghcr.io`) with a token; (3) is SSH or a terminal available; (4) can it run a scheduled or manual script.
- Build the update script as plain Docker Compose and bash, so it works wherever Docker runs, and keep NAS-specific pieces in one small, separate file.
- **If the NAS OS cannot pull from a private registry or run scripts**, fall back to option 2 above: the double-click file on the iMac or PC controls the NAS's Docker over SSH or a Docker remote context. If that is not possible either, stop and report to Vijay rather than inventing a workaround.
- The same applies to how StudioOS is already started on this NAS today: follow `RUNBOOK.md`, do not change it.

## Vijay's answers to the NAS checks
The Minisforum NAS OS **has** a Docker app that takes a compose file, can log in to a private registry, offers SSH or a terminal, and can run scripts. So build **option 1 first: the update runs on the NAS itself**. Keep the iMac/PC double-click version as an optional extra, not a requirement.

## Still open
1. **Folder paths.** Vijay does not know them. He (not the agent) finds them on the NAS: they are the values `BACKUP_PATH`, `FILES_PATH` (and `OFFSITE_PATH`, `TWOFA_KEY_DIR` if used) in the live env file that sits next to the live `compose.yaml`, or in the NAS Docker app's volume list for the StudioOS project. Vijay must not paste any other line of that file, and never any password or key. Until he gives the folder paths, the script reads them from its environment at run time and the agent only tests with fictional folders.
2. A real-device check list before the first real update (done by Vijay): test copy first, restore check, and a practice rollback.
