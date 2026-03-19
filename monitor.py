#!/usr/bin/env python3
"""
Ridges.AI Monitoring Agent
Periodically checks the leaderboard, detects changes, and sends Telegram notifications.
"""

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ridges_ai_scrapper import extract_agents_from_explore, ensure_playwright_browser
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

from monitor_config import (
    SNAPSHOT_PATH, LOG_PATH, DATA_DIR,
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
    AGENT_LIMIT, HEADLESS,
)
from monitor_diff import load_snapshot, save_snapshot, compute_diff
from monitor_telegram import format_changes_message, send_telegram_message

os.makedirs(DATA_DIR, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def show_bot_info():
    import requests
    if not TELEGRAM_BOT_TOKEN:
        print("ERROR: RIDGES_TELEGRAM_BOT_TOKEN not set in .env or environment")
        return

    base = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

    # Get bot info
    resp = requests.get(f"{base}/getMe", timeout=10)
    if resp.status_code != 200 or not resp.json().get("ok"):
        print(f"ERROR: Invalid bot token. Response: {resp.text}")
        return

    bot = resp.json()["result"]
    print(f"Bot name:     {bot.get('first_name', 'N/A')}")
    print(f"Bot username: @{bot.get('username', 'N/A')}")
    print(f"Bot ID:       {bot.get('id', 'N/A')}")
    print()

    # Get recent updates to find chat IDs
    resp = requests.get(f"{base}/getUpdates", timeout=10)
    if resp.status_code != 200 or not resp.json().get("ok"):
        print("Could not fetch updates. Send a message to the bot first.")
        return

    updates = resp.json().get("result", [])
    if not updates:
        print("No recent messages. Send a message to the bot first, then re-run.")
        return

    seen = {}
    for update in updates:
        msg = update.get("message") or update.get("channel_post") or {}
        chat = msg.get("chat", {})
        chat_id = chat.get("id")
        if chat_id and chat_id not in seen:
            chat_type = chat.get("type", "unknown")
            title = chat.get("title") or chat.get("first_name") or "N/A"
            username = chat.get("username") or ""
            seen[chat_id] = (chat_id, chat_type, title, username)

    print("Recent chat IDs (use one for RIDGES_TELEGRAM_CHAT_ID):")
    print("-" * 55)
    for chat_id, chat_type, title, username in seen.values():
        user_str = f" (@{username})" if username else ""
        print(f"  {chat_id}  [{chat_type}]  {title}{user_str}")
    print()
    print("Add to your .env file:")
    first_id = next(iter(seen))
    print(f"  RIDGES_TELEGRAM_CHAT_ID={first_id}")


def fetch_current_agents(limit: int) -> list:
    ensure_playwright_browser()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        context = browser.new_context()
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        page = context.new_page()
        Stealth().apply_stealth_sync(page)
        page.set_default_timeout(10000)

        try:
            agents = extract_agents_from_explore(page, limit=limit)
            return [agent._asdict() for agent in agents]
        finally:
            browser.close()


def run_check():
    logger.info("Starting monitoring check...")

    previous = load_snapshot(SNAPSHOT_PATH)
    is_first_run = previous["timestamp"] is None

    try:
        current_agents = fetch_current_agents(AGENT_LIMIT)
    except Exception as e:
        logger.error("Failed to fetch agents: %s", e)
        send_telegram_message(
            TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
            f"<b>Ridges Monitor Error</b>\nFailed to fetch agents: {e}"
        )
        return

    if not current_agents:
        logger.warning("No agents found -- site may be down")
        send_telegram_message(
            TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
            "<b>Ridges Monitor Warning</b>\nNo agents found. Site may be down."
        )
        return

    logger.info("Fetched %d agents", len(current_agents))

    current = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agents": current_agents,
    }

    if is_first_run:
        logger.info("First run -- saving initial snapshot")
        save_snapshot(SNAPSHOT_PATH, current_agents)
        leader = next((a for a in current_agents if a.get("rank") == "1"), None)
        leader_info = f"\nCurrent #1: {leader['name']} ({leader['score']})" if leader else ""
        send_telegram_message(
            TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
            f"<b>Ridges Monitor Started</b>\nTracking {len(current_agents)} agents.{leader_info}"
        )
        return

    diff = compute_diff(previous, current)

    if diff.changes:
        logger.info("Detected %d changes", len(diff.changes))
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        message = format_changes_message(diff, timestamp)
        if message:
            success = send_telegram_message(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, message)
            if success:
                logger.info("Telegram notification sent")
            else:
                logger.error("Failed to send Telegram notification")
    else:
        logger.info("No changes detected")

    save_snapshot(SNAPSHOT_PATH, current_agents)
    logger.info("Snapshot saved")


def main():
    parser = argparse.ArgumentParser(description="Ridges.AI Monitoring Agent")
    parser.add_argument(
        "--once", action="store_true",
        help="Run a single check and exit",
    )
    parser.add_argument(
        "--interval", type=int, default=3600,
        help="Check interval in seconds (default: 3600 = 1 hour)",
    )
    parser.add_argument(
        "--test-telegram", action="store_true",
        help="Send a test message to Telegram and exit",
    )
    parser.add_argument(
        "--show-id", action="store_true",
        help="Show bot info and chat IDs from recent messages, then exit",
    )

    args = parser.parse_args()

    if args.show_id:
        show_bot_info()
        return

    if args.test_telegram:
        ok = send_telegram_message(
            TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
            "<b>Ridges Monitor Test</b>\nTelegram integration is working."
        )
        print("OK" if ok else "FAILED")
        return

    if args.once:
        run_check()
    else:
        logger.info("Starting monitoring loop (interval=%ds)", args.interval)
        while True:
            try:
                run_check()
            except Exception as e:
                logger.exception("Unhandled error in check cycle: %s", e)
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
