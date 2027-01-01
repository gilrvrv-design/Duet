#!/bin/bash
# Sets up a Mac to build and burn the Duet firmware, then builds it (and burns it with
# "upload"). Safe to run again: each step is skipped when already done.
#
#   bash tools/mac_setup.sh                      # install, then build for the bench board
#   bash tools/mac_setup.sh esp32-bench upload   # ... and burn it onto the board on USB
#   bash tools/mac_setup.sh piano-sp805e upload  # the piano board
#   bash tools/mac_setup.sh piano-sp805e fresh   # erase the board first, then burn
#
# "fresh" is for a board that ran other sketches before (the Arduino IDE's): their flash
# storage can make the Duet firmware restart over and over. Erasing also clears what the
# board kept: its Wi-Fi, PIN, linked server and stored songs.
#
# Boards: firmware/README.md#boards.
set -euo pipefail

BOARD="${1:-esp32-bench}"
ACTION="${2:-build}"
REPO="https://github.com/gilrvrv-design/Duet.git"
CLONE="$HOME/Duet"

step() { printf '\n== %s\n' "$1"; }

step "Command-line developer tools (git)"
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install
  echo "Finish the installer window that opened, then run this script again."
  exit 1
fi

step "Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi
for prefix in /opt/homebrew /usr/local; do  # Apple silicon, then Intel
  if [ -x "$prefix/bin/brew" ]; then
    eval "$("$prefix/bin/brew" shellenv)"
    line="eval \"\$($prefix/bin/brew shellenv)\""
    grep -qxF "$line" ~/.zprofile 2>/dev/null || echo "$line" >> ~/.zprofile
    break
  fi
done

step "PlatformIO"
command -v pio >/dev/null 2>&1 || brew install platformio

step "The Duet code"
here="$(cd "$(dirname "$0")" && git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$here" ] && [ -f "$here/firmware/platformio.ini" ]; then
  root="$here"
elif [ -d "$CLONE/.git" ]; then
  root="$CLONE"
  git -C "$root" pull --ff-only
else
  git clone "$REPO" "$CLONE"
  root="$CLONE"
fi
echo "$root"

cd "$root/firmware"
if [ "$ACTION" = "fresh" ]; then
  step "Erasing the board (its Wi-Fi, PIN, linked server and stored songs too)"
  pio run -e "$BOARD" -t erase
  ACTION=upload
fi
if [ "$ACTION" = "upload" ]; then
  step "Burning $BOARD (the board must be on USB)"
  ls /dev/cu.* 2>/dev/null | grep -v -e Bluetooth -e debug-console \
    || echo "No USB serial port seen: try a data cable, or the board's USB driver (CH340 or CP2102)."
  pio run -e "$BOARD" -t upload
  echo
  echo "Burnt. The first time, join its Wi-Fi network (\"Duet-setup\", the bottle rig's \"Duet-setup-bottles\") from a phone and open"
  echo "http://192.168.4.1 to choose the home Wi-Fi. Serial monitor: cd \"$root/firmware\" && pio device monitor"
else
  step "Building $BOARD (the first build downloads the ESP32 tools: a few minutes)"
  pio run -e "$BOARD"
  echo
  echo "Built. To burn it: bash \"$0\" $BOARD upload"
fi
