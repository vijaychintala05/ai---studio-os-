#!/usr/bin/env bash
# Double-click on the iMac to update StudioOS on the NAS. It only connects over SSH and runs ops/update.sh THERE,
# so the update itself (test copy first, backup, automatic switch-back) is exactly the one described in RUNBOOK.md.
#
# One-time setup: create the file ~/.studioos-update.conf containing three lines (no passwords; use an SSH key):
#   NAS_HOST=your-nas-name-or-address
#   NAS_USER=your-nas-login
#   NAS_DIR=/full/path/to/the/StudioOS/folder/on/the/NAS
CONF="${STUDIOOS_UPDATE_CONF:-$HOME/.studioos-update.conf}"
pause() { [[ "${STUDIOOS_NO_PAUSE:-}" == yes ]] || read -r -n 1 -p "Press any key to close this window. " _; echo; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; pause; exit 1; }

[[ -f "$CONF" ]] || stop "The settings file $CONF does not exist. See the top of this file for what to put in it."
NAS_HOST=""; NAS_USER=""; NAS_DIR=""
while IFS='=' read -r key value; do   # only these three names are read; nothing in the file is ever run
  case "$key" in
    NAS_HOST) NAS_HOST="$value" ;;
    NAS_USER) NAS_USER="$value" ;;
    NAS_DIR)  NAS_DIR="$value" ;;
  esac
done < "$CONF"
[[ "$NAS_HOST" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || stop "NAS_HOST in $CONF is missing or has odd characters."
[[ "$NAS_USER" =~ ^[A-Za-z_][A-Za-z0-9_.-]*$ ]] || stop "NAS_USER in $CONF is missing or has odd characters."
[[ "$NAS_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || stop "NAS_DIR in $CONF must be a full path such as /volume1/studioos (letters, numbers, . _ - /)."
command -v ssh >/dev/null 2>&1 || stop "ssh was not found on this computer."

echo "Connecting to $NAS_USER@$NAS_HOST ..."
ssh -t "$NAS_USER@$NAS_HOST" "cd '$NAS_DIR' && ops/update.sh"
status=$?
echo
if [[ $status -eq 0 ]]; then echo "Finished."; else echo "The update stopped (code $status). Read the messages above. Nothing is half-done: ops/update.sh switches back by itself."; fi
pause
exit $status
