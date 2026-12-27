#!/usr/bin/env bash
# Install or update photos-to-sheet for the current user, or remove it with --uninstall.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
program=$HOME/.local/share/photos-to-sheet
settings=${XDG_CONFIG_HOME:-$HOME/.config}/photos-to-sheet
units=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user

if [[ ${1:-} == --uninstall ]]; then
  systemctl --user disable --now photos-to-sheet.timer || true
  rm -f "$units"/photos-to-sheet.{service,timer}
  rm -rf "$program" "${XDG_STATE_HOME:-$HOME/.local/state}/photos-to-sheet"
  systemctl --user daemon-reload
  echo "Removed. Your photos, your sheet and the settings in $settings are still there."
  exit
fi

mkdir -p "$program" "$settings" "$units"
chmod 700 "$settings"  # it holds your keys
[[ -d $program/venv ]] || python3 -m venv "$program/venv"
"$program/venv/bin/pip" install --quiet -r "$here/requirements.txt"
install -m 644 "$here"/{checks,photos_to_sheet}.py "$program/"
install -m 644 "$here"/systemd/photos-to-sheet.{service,timer} "$units/"
[[ -e $settings/config.json ]] || install -m 600 "$here/config.example.json" "$settings/config.json"
systemctl --user daemon-reload

if grep -q '"ID of your' "$settings/config.json" || [[ ! -e $settings/google-key.json ]]; then
  echo "Installed, but not started yet. Fill in $settings/config.json, save your Google key as"
  echo "$settings/google-key.json, and run ./install.sh again."
else
  systemctl --user enable --now photos-to-sheet.timer
  echo "Installed. It looks for new photos every 15 minutes."
  echo "To look now: systemctl --user start photos-to-sheet; journalctl --user -u photos-to-sheet -n 20"
fi
