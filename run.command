#!/bin/bash
# ────────────────────────────────────────────────────────────────
#  Translab — double-click launcher for macOS
# ────────────────────────────────────────────────────────────────
cd "$(dirname "$0")"

PYTHON=/opt/homebrew/bin/python3.13

if [[ ! -x "$PYTHON" ]]; then
    osascript -e 'display alert "Setup needed" message "Please double-click INSTALL.command first to set everything up."'
    exit 1
fi

$PYTHON tiktok_scraper.py

#!/bin/bash
# ────────────────────────────────────────────────────────────────
#  Audio Transcription Lab — double-click launcher for macOS
# ────────────────────────────────────────────────────────────────

cd "$(dirname "$0")"

PYTHON=/opt/homebrew/bin/python3.13
APP_FILE="translab.py"
REQ="requirements.txt"

# ── Check Python ────────────────────────────────────────────────
if [[ ! -x "$PYTHON" ]]; then
    osascript -e 'display alert "Python not found" message "Please run INSTALL.command first."'
    exit 1
fi

# ── Check app file ──────────────────────────────────────────────
if [[ ! -f "$APP_FILE" ]]; then
    osascript -e 'display alert "translab.py missing" message "Could not find translab.py in this folder."'
    exit 1
fi

# ── Install/update dependencies ────────────────────────────────
osascript -e 'display notification "Checking dependencies…" with title "Audio Transcription Lab"'

"$PYTHON" -m pip install --upgrade pip --break-system-packages

"$PYTHON" -m pip install \
    --upgrade \
    --break-system-packages \
    -r "$REQ"

if [[ $? -ne 0 ]]; then
    osascript -e 'display alert "Dependency install failed" message "Some Python packages could not be installed.\n\nTry running INSTALL.command again."'
    exit 1
fi

# ── Launch app ─────────────────────────────────────────────────
exec "$PYTHON" "$APP_FILE"