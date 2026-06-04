#!/bin/bash
# ────────────────────────────────────────────────────────────────
#  TikTok Scraper — double-click launcher for macOS
# ────────────────────────────────────────────────────────────────
cd "$(dirname "$0")"

PYTHON=/opt/homebrew/bin/python3.13

if [[ ! -x "$PYTHON" ]]; then
    osascript -e 'display alert "Setup needed" message "Please double-click INSTALL.command first to set everything up."'
    exit 1
fi

$PYTHON tiktok_scraper.py
