#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$PROJECT_DIR/.venv"

echo "=== Ridges Monitor Setup ==="

echo "[1/3] Installing monitor dependencies..."
"$VENV/bin/pip" install requests

echo ""
echo "[2/3] Creating data directory..."
mkdir -p "$PROJECT_DIR/data"

echo ""
echo "[3/3] Checking configuration..."
if [ ! -f "$PROJECT_DIR/.env" ]; then
    echo ""
    echo "IMPORTANT: Create $PROJECT_DIR/.env with:"
    echo "  RIDGES_TELEGRAM_BOT_TOKEN=your_bot_token_here"
    echo "  RIDGES_TELEGRAM_CHAT_ID=your_chat_id_here"
    echo ""
    echo "To get these values:"
    echo "  1. Message @BotFather on Telegram to create a bot"
    echo "  2. Message @userinfobot to get your chat ID"
fi

echo ""
read -p "Install systemd timer (hourly checks)? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    sudo cp "$PROJECT_DIR/systemd/ridges-monitor.service" /etc/systemd/system/
    sudo cp "$PROJECT_DIR/systemd/ridges-monitor.timer" /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now ridges-monitor.timer
    echo "Timer installed and started. Check with: systemctl status ridges-monitor.timer"
fi

echo ""
echo "Test with: $VENV/bin/python3 monitor.py --test-telegram"
echo "Manual run: $VENV/bin/python3 monitor.py --once"
