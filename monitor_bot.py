#!/usr/bin/env python3
"""
Ridges.AI Telegram Bot
Listens for commands and runs periodic monitoring checks.
Commands: /start, /benchmark, /top, /check, /inspect, /help
"""

import csv
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from monitor_config import (
    PROJECT_DIR, SNAPSHOT_PATH, LOG_PATH, DATA_DIR, OUTPUT_DIR,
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

API_BASE = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

# Inspect mode: when ON, send full report every interval even if no changes
# When OFF (default), only notify on actual changes
INSPECT_STATE_PATH = os.path.join(DATA_DIR, "inspect_state.json")


def load_inspect_state() -> dict:
    if os.path.isfile(INSPECT_STATE_PATH):
        with open(INSPECT_STATE_PATH, "r") as f:
            return json.load(f)
    return {}


def save_inspect_state(state: dict):
    with open(INSPECT_STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)


def is_inspect_on(chat_id) -> bool:
    state = load_inspect_state()
    return state.get(str(chat_id), False)


def reply(chat_id, text, parse_mode="HTML"):
    """Send a reply to a specific chat."""
    send_telegram_message(TELEGRAM_BOT_TOKEN, str(chat_id), text, parse_mode)


def fetch_current_agents(limit):
    from ridges_ai_scrapper import extract_agents_from_explore, ensure_playwright_browser
    from playwright.sync_api import sync_playwright
    from playwright_stealth import Stealth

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


def sync_output_folders(current_agents):
    """Rename all output folders to match current rankings.

    - Top 50 agents get ranks 1-50 from the current snapshot.
    - Agents that drop out of the top 50 are preserved with ranks 51+.
    - When new agents push others down, all deprecated ranks shift accordingly.
    """
    from ridges_ai_scrapper import sanitize_name

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Parse all existing folders: name -> old_rank
    existing_by_name = {}  # sanitized_name -> (rank_int, folder_path)
    for entry in os.listdir(OUTPUT_DIR):
        full = os.path.join(OUTPUT_DIR, entry)
        if os.path.isdir(full) and entry.startswith("top"):
            parts = entry.split("_", 1)
            if len(parts) == 2:
                try:
                    old_rank = int(parts[0][3:])  # "top5" -> 5
                except ValueError:
                    continue
                existing_by_name[parts[1]] = (old_rank, full)

    # Build desired ranking: name -> new_rank
    # 1) Current top 50 agents keep their ranks
    current_names = set()
    desired_ranking = {}  # sanitized_name -> new_rank
    for agent in current_agents:
        rank = int(agent.get("rank", "0"))
        name = sanitize_name(agent.get("name", "agent"))
        current_names.add(name)
        desired_ranking[name] = rank

    # 2) Deprecated agents (exist in folders but not in current top 50)
    #    get pushed to 51+, preserving their relative order from before
    deprecated = []
    for name, (old_rank, _) in existing_by_name.items():
        if name not in current_names:
            deprecated.append((old_rank, name))
    deprecated.sort()  # sort by previous rank to preserve relative order

    next_rank = len(current_agents) + 1  # starts at 51
    for _, name in deprecated:
        desired_ranking[name] = next_rank
        next_rank += 1

    # Build full rename plan
    rename_plan = {}  # old_path -> desired_path
    for name, (old_rank, old_path) in existing_by_name.items():
        new_rank = desired_ranking.get(name)
        if new_rank is None:
            continue
        desired = os.path.join(OUTPUT_DIR, f"top{new_rank}_{name}")
        if old_path != desired:
            rename_plan[old_path] = desired

    # Pass 1: rename all to temp names to avoid collisions
    temp_map = {}
    for old_path, desired in rename_plan.items():
        temp = old_path + ".tmp_rename"
        try:
            os.rename(old_path, temp)
            temp_map[temp] = desired
        except OSError as e:
            logger.warning("Failed to temp-rename %s: %s", old_path, e)

    # Pass 2: rename temp to final
    for temp, final in temp_map.items():
        try:
            os.rename(temp, final)
        except OSError as e:
            logger.warning("Failed to rename %s -> %s: %s", temp, final, e)

    renamed_count = len(temp_map)
    deprecated_count = len(deprecated)
    if deprecated_count:
        logger.info("Output folders synced: %d renamed, %d deprecated (ranks %d-%d)",
                     renamed_count, deprecated_count,
                     len(current_agents) + 1, next_rank - 1)
    else:
        logger.info("Output folders synced: %d renamed", renamed_count)


def scrape_new_agents(current_agents, new_agent_ids):
    """Scrape source code and test data for newly detected agents."""
    from ridges_ai_scrapper import (
        scrape_agent, AgentInfo, ensure_playwright_browser,
    )
    from playwright.sync_api import sync_playwright
    from playwright_stealth import Stealth

    new_agents = [a for a in current_agents if a.get("agent_id") in new_agent_ids]
    if not new_agents:
        return 0

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ensure_playwright_browser()

    scraped = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        context = browser.new_context()
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        page = context.new_page()
        Stealth().apply_stealth_sync(page)
        page.set_default_timeout(10000)

        try:
            for agent_dict in new_agents:
                agent = AgentInfo(**agent_dict)
                logger.info("Scraping new agent: %s (rank %s)", agent.name, agent.rank)
                if scrape_agent(page, agent, OUTPUT_DIR):
                    scraped += 1
                else:
                    logger.warning("Failed to scrape agent: %s", agent.name)
        finally:
            browser.close()

    return scraped


def handle_start(chat_id):
    snapshot = load_snapshot(SNAPSHOT_PATH)
    agents = snapshot.get("agents", [])
    ts = snapshot.get("timestamp")

    inspect_status = "ON" if is_inspect_on(chat_id) else "OFF"

    if not agents:
        reply(chat_id,
              "<b>Ridges.AI Monitor Bot</b>\n\n"
              "No data yet. Use /check to run the first scan.\n\n"
              "<b>Commands:</b>\n"
              "/benchmark — View benchmark summary\n"
              "/top — View top 10 agents\n"
              "/check — Run a live leaderboard check\n"
              f"/inspect on|off — Toggle periodic reports ({inspect_status})\n"
              "/help — Show all commands")
        return

    leader = next((a for a in agents if a.get("rank") == "1"), None)
    leader_str = f"\nCurrent #1: <b>{leader['name']}</b> ({leader['score']})" if leader else ""
    time_str = f"\nLast update: <i>{ts[:19]}Z</i>" if ts else ""

    reply(chat_id,
          f"<b>Ridges.AI Monitor Bot</b>\n"
          f"Tracking {len(agents)} agents.{leader_str}{time_str}\n"
          f"Inspect mode: <b>{inspect_status}</b>\n\n"
          f"<b>Commands:</b>\n"
          f"/benchmark — View benchmark summary\n"
          f"/top — View top 10 agents\n"
          f"/check — Run a live leaderboard check\n"
          f"/inspect on|off — Toggle periodic reports\n"
          f"/help — Show all commands")


def handle_top(chat_id):
    snapshot = load_snapshot(SNAPSHOT_PATH)
    agents = snapshot.get("agents", [])

    if not agents:
        reply(chat_id, "No data yet. Use /check to fetch the leaderboard.")
        return

    sorted_agents = sorted(agents, key=lambda a: int(a.get("rank", "999")) if a.get("rank", "").isdigit() else 999)
    top = sorted_agents[:10]

    lines = ["<b>Top 10 Agents on Ridges.AI</b>\n"]
    for a in top:
        lines.append(f"  <b>#{a['rank']}</b> {a['name']} — {a['score']}")

    ts = snapshot.get("timestamp")
    if ts:
        lines.append(f"\n<i>Last updated: {ts[:19]}Z</i>")

    reply(chat_id, "\n".join(lines))


def handle_benchmark(chat_id):
    csv_path = os.path.join(PROJECT_DIR, "benchmark_table.csv")

    if not os.path.isfile(csv_path):
        reply(chat_id, "No benchmark data yet. Run the scraper first, then <code>build_benchmark_table.py</code>.")
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = list(reader)

    if len(rows) < 3:
        reply(chat_id, "Benchmark table is empty.")
        return

    header = rows[0]
    # Skip score row (rows[1]), agent data starts at rows[2]
    agent_rows = rows[2:]

    lines = ["<b>Benchmark Summary</b>\n"]
    for row in agent_rows:
        name = row[0]
        passed = row[1]
        warn = row[2]
        total = len(header) - 3  # total problems
        lines.append(f"  <b>{name}</b>: ✅{passed} ⚠️{warn} ❌{total - int(passed) - int(warn)} / {total}")

    lines.append(f"\n<i>{len(agent_rows)} agents × {len(header) - 3} problems</i>")

    reply(chat_id, "\n".join(lines))


def handle_check(chat_id):
    reply(chat_id, "Fetching live leaderboard... this may take a minute.")

    try:
        previous = load_snapshot(SNAPSHOT_PATH)
        is_first_run = previous["timestamp"] is None

        current_agents = fetch_current_agents(AGENT_LIMIT)
        if not current_agents:
            reply(chat_id, "Failed to fetch agents. Site may be down.")
            return

        current = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agents": current_agents,
        }

        if is_first_run:
            save_snapshot(SNAPSHOT_PATH, current_agents)
            leader = next((a for a in current_agents if a.get("rank") == "1"), None)
            leader_str = f"\nCurrent #1: <b>{leader['name']}</b> ({leader['score']})" if leader else ""
            reply(chat_id,
                  f"<b>First scan complete!</b>\n"
                  f"Now tracking {len(current_agents)} agents.{leader_str}")
            return

        diff = compute_diff(previous, current)
        save_snapshot(SNAPSHOT_PATH, current_agents)

        # Sync output folder names to current rankings
        try:
            sync_output_folders(current_agents)
        except Exception as e:
            logger.warning("Failed to sync output folders: %s", e)

        # Scrape new agents' source code and test data
        prev_ids = {a["agent_id"] for a in previous.get("agents", [])}
        curr_ids = {a["agent_id"] for a in current_agents}
        truly_new = curr_ids - prev_ids
        scraped = 0
        if truly_new:
            reply(chat_id, f"Scraping {len(truly_new)} new agent(s)...")
            try:
                scraped = scrape_new_agents(current_agents, truly_new)
            except Exception as e:
                logger.warning("Failed to scrape new agents: %s", e)
                reply(chat_id, f"Warning: failed to scrape some new agents: {e}")

        if diff.changes:
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            message = format_changes_message(diff, timestamp)
            if scraped:
                message += f"\n\n📥 Scraped {scraped} new agent(s) (source + tests)"
            reply(chat_id, message)
        else:
            reply(chat_id, f"✅ No changes detected. {len(current_agents)} agents tracked.")

    except Exception as e:
        logger.exception("Error during /check: %s", e)
        reply(chat_id, f"Error during check: {e}")


def handle_inspect(chat_id, args_text=""):
    arg = args_text.strip().lower()

    if arg == "on":
        state = load_inspect_state()
        state[str(chat_id)] = True
        save_inspect_state(state)
        reply(chat_id, "🔍 <b>Inspect mode: ON</b>\nYou'll get a full status report every 30 minutes, even if nothing changed.")
    elif arg == "off":
        state = load_inspect_state()
        state[str(chat_id)] = False
        save_inspect_state(state)
        reply(chat_id, "🔕 <b>Inspect mode: OFF</b>\nYou'll only be notified when there are actual changes.")
    else:
        current = "ON" if is_inspect_on(chat_id) else "OFF"
        reply(chat_id,
              f"<b>Inspect mode: {current}</b>\n\n"
              f"/inspect on — Get full report every 30 min\n"
              f"/inspect off — Only notify on changes")


def handle_help(chat_id):
    inspect_status = "ON" if is_inspect_on(chat_id) else "OFF"
    reply(chat_id,
          "<b>Ridges.AI Monitor — Commands</b>\n\n"
          "/start — Bot status and info\n"
          "/top — Top 10 agents with scores\n"
          "/benchmark — Benchmark pass/fail summary\n"
          "/check — Run a live leaderboard scan\n"
          f"/inspect on|off — Toggle periodic reports (currently: {inspect_status})\n"
          "/help — This message")


COMMANDS = {
    "/start": handle_start,
    "/benchmark": handle_benchmark,
    "/top": handle_top,
    "/check": handle_check,
    "/inspect": handle_inspect,
    "/help": handle_help,
}


def periodic_check(chat_id):
    """Run a periodic check. Respects inspect mode per chat."""
    logger.info("Running periodic check for chat %s...", chat_id)
    try:
        previous = load_snapshot(SNAPSHOT_PATH)
        if previous["timestamp"] is None:
            return

        current_agents = fetch_current_agents(AGENT_LIMIT)
        if not current_agents:
            logger.warning("Periodic check: no agents fetched")
            return

        diff = compute_diff(previous, {"agents": current_agents})
        save_snapshot(SNAPSHOT_PATH, current_agents)

        # Sync output folder names to current rankings
        try:
            sync_output_folders(current_agents)
        except Exception as e:
            logger.warning("Failed to sync output folders: %s", e)

        # Scrape new agents' source code and test data
        new_agent_ids = [
            c.agent_name for c in diff.changes if c.change_type == "new_agent"
        ]
        if new_agent_ids:
            # new_agent_ids from diff are agent names, we need agent_ids
            prev_ids = {a["agent_id"] for a in previous.get("agents", [])}
            curr_ids = {a["agent_id"] for a in current_agents}
            truly_new = curr_ids - prev_ids
            if truly_new:
                try:
                    scraped = scrape_new_agents(current_agents, truly_new)
                    logger.info("Scraped %d new agent(s)", scraped)
                except Exception as e:
                    logger.warning("Failed to scrape new agents: %s", e)

        if diff.changes:
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            message = format_changes_message(diff, timestamp)
            reply(chat_id, message)
        elif is_inspect_on(chat_id):
            # Inspect ON: send full report even if no changes
            sorted_agents = sorted(current_agents, key=lambda a: int(a.get("rank", "999")) if a.get("rank", "").isdigit() else 999)
            top = sorted_agents[:10]
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            lines = [f"<b>Periodic Report</b> — <i>{timestamp}</i>\n",
                     "✅ No changes detected.\n",
                     "<b>Current Top 10:</b>"]
            for a in top:
                lines.append(f"  <b>#{a['rank']}</b> {a['name']} — {a['score']}")
            lines.append(f"\n<i>{len(current_agents)} agents tracked</i>")
            reply(chat_id, "\n".join(lines))
        else:
            logger.info("No changes, inspect OFF — skipping notification")

    except Exception as e:
        logger.exception("Periodic check error: %s", e)


def poll_updates(interval_check=1800):
    """Long-poll for Telegram updates and dispatch commands."""
    offset = 0
    last_check = 0

    logger.info("Bot started. Polling for commands (interval=%ds)...", interval_check)

    while True:
        # Periodic auto-check for all chats with inspect ON
        now = time.time()
        if interval_check > 0 and (now - last_check) >= interval_check:
            last_check = now
            inspect_chats = [
                cid for cid, enabled in load_inspect_state().items() if enabled
            ]
            if not inspect_chats and TELEGRAM_CHAT_ID:
                # Fallback: if no inspect state but default chat is configured,
                # still run periodic check for the default chat
                inspect_chats = [TELEGRAM_CHAT_ID]
            for cid in inspect_chats:
                try:
                    t = threading.Thread(target=periodic_check, args=(cid,), daemon=True)
                    t.start()
                except Exception as e:
                    logger.exception("Periodic check error for chat %s: %s", cid, e)

        try:
            resp = requests.get(
                f"{API_BASE}/getUpdates",
                params={"offset": offset, "timeout": 30},
                timeout=40,
            )
            if resp.status_code != 200:
                logger.error("getUpdates error: %s", resp.text)
                time.sleep(5)
                continue

            data = resp.json()
            if not data.get("ok"):
                time.sleep(5)
                continue

            for update in data.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                text = msg.get("text", "").strip()
                chat_id = msg.get("chat", {}).get("id")

                if not chat_id or not text:
                    continue

                # Extract command (handle "/command@botname" format)
                parts = text.split()
                cmd = parts[0].split("@")[0].lower()
                cmd_args = " ".join(parts[1:])

                handler = COMMANDS.get(cmd)
                if handler:
                    logger.info("Command %s from chat %s", cmd, chat_id)
                    # /inspect takes args, others don't
                    if cmd == "/inspect":
                        t = threading.Thread(target=handler, args=(chat_id, cmd_args), daemon=True)
                    else:
                        t = threading.Thread(target=handler, args=(chat_id,), daemon=True)
                    t.start()

        except requests.exceptions.Timeout:
            continue
        except Exception as e:
            logger.exception("Polling error: %s", e)
            time.sleep(5)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Ridges.AI Telegram Bot")
    parser.add_argument(
        "--interval", type=int, default=1800,
        help="Auto-check interval in seconds (default: 1800 = 30 min, 0 to disable)",
    )

    args = parser.parse_args()

    if not TELEGRAM_BOT_TOKEN:
        print("ERROR: RIDGES_TELEGRAM_BOT_TOKEN not set in .env")
        sys.exit(1)

    poll_updates(interval_check=args.interval)


if __name__ == "__main__":
    main()
