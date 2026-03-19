#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"

echo "=== Ridges Analyzer Setup ==="
echo "Project: $PROJECT_DIR"
echo ""

# --- System dependencies ---
echo "[1/5] Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y \
    python3-full \
    python3.12-venv \
    libatk1.0-0t64 \
    libatk-bridge2.0-0t64 \
    libatspi2.0-0t64 \
    libxdamage1 \
    libasound2t64 \
    libcups2t64 \
    libcairo2 \
    libpango-1.0-0

# --- Virtual environment ---
echo ""
echo "[2/5] Creating virtual environment..."
if [ -d "$VENV_DIR" ]; then
    echo "  Removing existing venv..."
    rm -rf "$VENV_DIR"
fi
python3 -m venv "$VENV_DIR"

# --- Pip + Python dependencies ---
echo ""
echo "[3/5] Installing Python dependencies..."
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$PROJECT_DIR/requirements.txt"

# --- Playwright browser ---
echo ""
echo "[4/5] Installing Playwright Chromium browser..."
"$VENV_DIR/bin/python3" -m playwright install chromium

# --- Verify ---
echo ""
echo "[5/5] Verifying installation..."
"$VENV_DIR/bin/python3" -c "
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
print('  playwright OK')
print('  playwright-stealth OK')
"

echo ""
echo "=== Setup complete ==="
echo "Run the scraper with:"
echo "  $VENV_DIR/bin/python3 ridges_ai_scrapper.py --headless --limit 5"
echo ""
echo "Build benchmark table with:"
echo "  $VENV_DIR/bin/python3 build_benchmark_table.py"
