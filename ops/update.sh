#!/usr/bin/env bash
# One-click update to the newest APPROVED StudioOS release. Run this on the NAS (or from your iMac/PC with ops/one-click/).
#
#   ops/update.sh             look for a newer release, try it on the TEST copy, then ask before updating the LIVE copy
#   ops/update.sh --check     only say whether a newer release exists; changes nothing
#   ops/update.sh --yes       do not ask questions (the test copy must still pass before the live copy is touched)
#
# What it does, in order: finds the newest release tag (only Vijay creates these), makes this folder match it, then runs
# ops/upgrade.sh --test and ops/upgrade.sh with the PUBLISHED image. upgrade.sh does the verified backup, the restore test,
# the health and smoke checks, and switches back by itself if the new version does not start. Database changes only add
# things, so going back loses no data. It never touches BACKUP_PATH or FILES_PATH except through those existing steps.
source "$(dirname "$0")/_common.sh"

LOCK=.update.lock
PREV_REF=""        # where this folder was before: a branch name, or a commit
SWITCHED=no        # true once this folder was moved to the release tag

usage() { echo "Usage: ops/update.sh [--check] [--yes]"; }

restore_checkout() {
  [[ "$SWITCHED" == yes ]] || return 0
  git checkout --quiet "$PREV_REF" 2>/dev/null || git checkout --quiet --detach "$PREV_REF" 2>/dev/null || true
  SWITCHED=no
}

ask() {   # ask "question"  -> succeeds only when YES is typed (or --yes was given)
  [[ "$ASSUME_YES" == yes ]] && return 0
  local answer
  read -r -p "$1 Type YES to continue: " answer || answer=""
  [[ "$answer" == YES ]]
}

main() {
  local CHECK_ONLY=no latest running reg tag
  ASSUME_YES=no
  set -- "${ARGS[@]+"${ARGS[@]}"}"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --check) CHECK_ONLY=yes ;;
      --yes) ASSUME_YES=yes ;;
      -h|--help) usage; return 0 ;;
      *) usage >&2; fail "Unknown option $1" ;;
    esac
    shift
  done
  [[ "$TARGET" == live ]] || fail "ops/update.sh updates the live copy and tries the test copy by itself. Leave out --test."

  # ---- checks that change nothing -------------------------------------------------------------------------------
  git rev-parse --git-dir >/dev/null 2>&1 || fail "This folder is not a Git checkout, so it cannot fetch an approved release. Nothing was changed."
  [[ -z "$(git status --porcelain --untracked-files=no)" ]] || fail "Files in this folder were edited by hand. Put them back first (git status shows which). Nothing was changed."
  reg=$(env_value STUDIOOS_REGISTRY_IMAGE || true)
  [[ -n "$reg" ]] || fail "STUDIOOS_REGISTRY_IMAGE is not set in $ENVFILE (for example ghcr.io/owner/studioos-app). See RUNBOOK.md, \"Update with one click\". Nothing was changed."
  for name in BACKUP_PATH FILES_PATH; do
    [[ -n "$(env_value "$name" || true)" ]] || fail "$name is not set in $ENVFILE. Nothing was changed."
    [[ -d "$(env_value "$name")" ]] || fail "The folder $name points to does not exist or is not reachable: $(env_value "$name"). Nothing was changed."
  done
  [[ -f .env.test ]] || fail ".env.test is missing, so there is no test copy to try the update on. Nothing was changed."
  docker info >/dev/null 2>&1 || fail "Docker is not running or not reachable. Nothing was changed."

  git fetch --quiet --tags --prune origin || fail "Could not get release information from GitHub: check the network and the read-only access key. (It also stops if a release tag was changed after it was published, which must never happen.) Nothing was changed."
  latest=$(git tag --list 'v*' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sed 's/^v//' | sort -V | tail -1 || true)
  running=$(env_value STUDIOOS_VERSION || true)
  [[ -n "$running" ]] || fail "STUDIOOS_VERSION is not set in $ENVFILE. Nothing was changed."
  if [[ -z "$latest" ]]; then echo "No approved release has been published yet. Nothing to do."; return 0; fi
  if [[ "$(printf '%s\n%s\n' "$latest" "$running" | sort -V | tail -1)" == "$running" ]]; then
    echo "StudioOS is up to date (version $running)."; return 0
  fi
  echo "Version $latest is available. This StudioOS runs version $running."
  [[ "$CHECK_ONLY" == no ]] || { echo "Run ops/update.sh to update."; return 0; }

  # ---- one update at a time -------------------------------------------------------------------------------------
  mkdir "$LOCK" 2>/dev/null || fail "Another update seems to be running (folder $LOCK exists). If you are sure none is, delete that folder. Nothing was changed."
  trap 'rmdir "$LOCK" 2>/dev/null || true' EXIT

  ask "Try version $latest on the test copy now?" || { echo "Cancelled. Nothing was changed."; return 0; }

  # ---- make this folder match the release, then try it on the test copy -------------------------------------------
  PREV_REF=$(git symbolic-ref -q --short HEAD || git rev-parse HEAD)
  tag="v$latest"
  git checkout --quiet --detach "$tag" || fail "Could not switch to $tag. Nothing was changed."
  SWITCHED=yes
  if [[ "$(tr -d '[:space:]' < VERSION)" != "$latest" ]]; then
    restore_checkout
    fail "Release $tag does not contain version $latest in its VERSION file, so it was not used. Nothing was changed."
  fi

  say "Trying version $latest on the test copy"
  if ! STUDIOOS_UPDATE_SOURCE=registry STUDIOOS_REGISTRY_IMAGE="$reg" ops/upgrade.sh --test; then
    restore_checkout
    fail "The test copy did not update. The live copy was not touched and still runs $running."
  fi

  echo
  echo "The test copy now runs version $latest (open it on port $(env_value APP_PORT || true) of the test copy, and look around)."
  if ! ask "Update the LIVE copy from $running to $latest?"; then
    restore_checkout
    echo "The live copy was not changed. Run ops/update.sh again when you are ready."
    return 0
  fi

  # ---- the live copy: upgrade.sh takes a verified backup first and switches back by itself if it fails -------------
  say "Updating the live copy to version $latest"
  if ! STUDIOOS_UPDATE_SOURCE=registry STUDIOOS_REGISTRY_IMAGE="$reg" ops/upgrade.sh; then
    restore_checkout
    fail "The live update did not finish. ops/upgrade.sh switched back to $running (see its messages above); your data was kept."
  fi
  SWITCHED=no       # the folder stays on the release
  say "Done: StudioOS now runs version $latest."
  [[ -f ".registry-digest-$latest" ]] && echo "Image: $(cat ".registry-digest-$latest") (compare with the release page on GitHub)."
  echo "To go back to version $running: ops/rollback.sh --to $running"
}

# One line on purpose: this file can be replaced while it runs (the folder is moved to the release), so bash must not read on.
main; exit $?
