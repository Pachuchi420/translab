#!/bin/bash
# ════════════════════════════════════════════════════════════════
#  🎙 Audio Transcription Lab — One-Click Installer
#  Double-click this file once to set everything up.
# ════════════════════════════════════════════════════════════════

set -e  # stop on any error

# ── Colours for pretty output ─────────────────────────────────
PINK='\033[38;5;213m'
GREEN='\033[0;32m'
RED='\033[0;31m'
BOLD='\033[1m'
RESET='\033[0m'

log()  { echo -e "${PINK}${BOLD}▸ $*${RESET}"; }
ok()   { echo -e "${GREEN}✓ $*${RESET}"; }
err()  { echo -e "${RED}✗ $*${RESET}"; exit 1; }

# ── Move to the folder this script lives in ───────────────────
cd "$(dirname "$0")"
SCRIPT_DIR="$(pwd)"

echo ""
echo -e "${PINK}${BOLD}════════════════════════════════════════${RESET}"
echo -e "${PINK}${BOLD}  🎙  Audio Transcription Lab Installer  ${RESET}"
echo -e "${PINK}${BOLD}════════════════════════════════════════${RESET}"
echo ""

# ── 1. Homebrew ───────────────────────────────────────────────
log "Checking for Homebrew…"
if command -v brew &>/dev/null; then
    ok "Homebrew already installed"
else
    log "Installing Homebrew (this may take a few minutes)…"
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

    # Add Homebrew to PATH for Apple Silicon
    if [[ -f /opt/homebrew/bin/brew ]]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
        # Also write to shell profile so it persists
        echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
    fi
    ok "Homebrew installed"
fi

# Make sure brew is in PATH
eval "$(brew shellenv 2>/dev/null || true)"

# ── 2. Python 3.13 with Tk ────────────────────────────────────
log "Checking for Python 3.13 with Tk support…"
if brew list python@3.13 &>/dev/null; then
    ok "python@3.13 already installed"
else
    log "Installing python@3.13…"
    brew install python@3.13
    ok "python@3.13 installed"
fi

log "Checking for python-tk@3.13…"
if brew list python-tk@3.13 &>/dev/null; then
    ok "python-tk@3.13 already installed"
else
    log "Installing python-tk@3.13 (required for the UI)…"
    brew install python-tk@3.13
    ok "python-tk@3.13 installed"
fi

PYTHON=/opt/homebrew/bin/python3.13
APP_FILE="$SCRIPT_DIR/translab.py"

# ── 3. ffmpeg ─────────────────────────────────────────────────
log "Checking for ffmpeg…"
if brew list ffmpeg &>/dev/null; then
    ok "ffmpeg already installed"
else
    log "Installing ffmpeg…"
    brew install ffmpeg
    ok "ffmpeg installed"
fi

# ── 4. Python packages ────────────────────────────────────────
log "Upgrading pip…"
$PYTHON -m pip install --upgrade pip --break-system-packages
ok "pip upgraded"

log "Installing Python dependencies from requirements.txt…"
log "(this may take several minutes — WhisperX + Torch are large downloads)"

$PYTHON -m pip install \
    --upgrade \
    --break-system-packages \
    -r "$SCRIPT_DIR/requirements.txt"

ok "All Python dependencies installed"

# ── 4.5 Verify app file ───────────────────────────────────────
log "Checking for translab.py…"

if [[ ! -f "$APP_FILE" ]]; then
    err "translab.py not found in:\n$SCRIPT_DIR"
fi

ok "translab.py found"

# ── 5. Make launcher executable ───────────────────────────────
log "Setting up app launcher…"
chmod +x "$SCRIPT_DIR/Launch TransLab.command"
ok "Launcher is ready"

# ── Done ──────────────────────────────────────────────────────
echo ""
echo -e "${PINK}${BOLD}════════════════════════════════════════${RESET}"
echo -e "${GREEN}${BOLD}  ✅  Installation complete!             ${RESET}"
echo -e "${PINK}${BOLD}════════════════════════════════════════${RESET}"
echo ""
echo -e "  👉  Double-click ${BOLD}'Launch TransLab.command'${RESET}"
echo -e "      to open the app anytime."
echo ""
echo "  (This window will close in 5 seconds…)"
sleep 5
