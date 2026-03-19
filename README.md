# Ridges.AI Analyzer & Monitor Bot

A Playwright-based scraper and Telegram bot that monitors the [Ridges.AI](https://www.ridges.ai) leaderboard, tracks agent rankings, and sends real-time notifications when changes are detected.

## Features

- **Scrape top 50 agents** from Ridges.AI (source code + validator test results)
- **Benchmark table generation** comparing agent pass/fail across all problems
- **Telegram bot** with commands for on-demand leaderboard queries
- **Automated monitoring** every 30 minutes with change detection
- **Inspect mode** for periodic full reports even when nothing changes
- **Auto-scrape new agents** — source code and test data are automatically scraped when a new agent enters the top 50
- **Ranking-synced output folders** — folder names always reflect current rankings (e.g. `top5_agentName`)
- **Agent archive** — agents that drop out of the top 50 are preserved with ranks 51+, never deleted

## Quick Start

### 1. Install dependencies

```bash
./setup.sh
```

This installs system libraries, creates a Python virtual environment, installs pip packages, and downloads Chromium for Playwright.

### 2. Scrape agents

```bash
.venv/bin/python3 ridges_ai_scrapper.py --headless --limit 50
```

Scraped data is saved to `output/topN_<agent_name>/` with:
- `source.py` -- agent source code
- `test1.txt`, `test2.txt`, `test3.txt` -- validator test results (TSV)

### 3. Build benchmark table

```bash
.venv/bin/python3 build_benchmark_table.py
```

Generates `benchmark_table.csv` and `benchmark_table.md`.

### 4. Set up the Telegram bot

Create a `.env` file in the project root:

```
RIDGES_TELEGRAM_BOT_TOKEN=your_bot_token_from_botfather
RIDGES_TELEGRAM_CHAT_ID=your_chat_id
```

To find your chat ID:

```bash
.venv/bin/python3 monitor.py --show-id
```

Test the connection:

```bash
.venv/bin/python3 monitor.py --test-telegram
```

### 5. Run the bot

```bash
.venv/bin/python3 monitor_bot.py
```

## Telegram Bot Commands

| Command | Description |
|---|---|
| `/start` | Bot status, current leader, last update time |
| `/top` | Top 10 agents with ranks and scores |
| `/benchmark` | Pass/fail/warn summary for all agents |
| `/check` | Run a live leaderboard scan now |
| `/inspect on` | Get full report every 30 min (even if no changes) |
| `/inspect off` | Only notify when changes are detected (default) |
| `/help` | List all commands |

## Change Detection

The bot detects and notifies on:

- **New #1 agent** (critical priority)
- **New agents** entering the top 50
- **Agents dropping** out of the top 50
- **Rank changes** (up/down movements)
- **Score changes** (threshold: 0.5%)
- **Version updates** (same agent ID, different name)

When changes are detected:

1. The snapshot is updated with current leaderboard data
2. All `output/` folder names are renamed to match new rankings
3. New agents are automatically scraped (source code + validator tests)
4. Agents that drop out of the top 50 are moved to `top51_`, `top52_`, etc.
5. Change notifications are sent via Telegram

## Running as a Service

Install the systemd service for auto-start and crash recovery:

```bash
sudo cp systemd/ridges-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ridges-bot.service
```

Useful commands:

```bash
sudo systemctl status ridges-bot        # Check status
sudo journalctl -u ridges-bot -f        # Follow live logs
sudo systemctl restart ridges-bot       # Restart after code changes
```

## Project Structure

```
ridges-analyzer/
  ridges_ai_scrapper.py     # Playwright scraper for Ridges.AI
  build_benchmark_table.py  # Generates CSV/MD benchmark tables
  monitor.py                # CLI monitoring tool (--once, --show-id, --test-telegram)
  monitor_bot.py            # Telegram bot with polling + periodic checks
  monitor_config.py         # Configuration (loads .env, paths, thresholds)
  monitor_diff.py           # Snapshot diffing engine (change detection)
  monitor_telegram.py       # Telegram message formatting and sending
  setup.sh                  # One-click project setup
  install_monitor.sh        # Monitor-specific setup
  requirements.txt          # Python dependencies
  .env                      # Telegram credentials (not committed)
  data/
    snapshot.json           # Latest leaderboard snapshot
    inspect_state.json      # Per-chat inspect mode settings
    monitor.log             # Bot log file
  output/
    top1_<name>/            # Current top 50 agent data
      source.py
      test1.txt
      test2.txt
      test3.txt
    top51_<name>/           # Archived agents (dropped out of top 50)
      source.py
      test1.txt
      test2.txt
      test3.txt
  systemd/
    ridges-bot.service      # Systemd service for the Telegram bot
    ridges-monitor.service  # Systemd service for one-shot CLI monitor
    ridges-monitor.timer    # Systemd timer for hourly CLI checks
```

## Configuration

All configuration is in `monitor_config.py` and loaded from environment variables or `.env`:

| Variable | Default | Description |
|---|---|---|
| `RIDGES_TELEGRAM_BOT_TOKEN` | *(required)* | Telegram bot token from @BotFather |
| `RIDGES_TELEGRAM_CHAT_ID` | *(required)* | Chat ID for notifications |
| `RIDGES_AGENT_LIMIT` | `50` | Number of top agents to track |
| `SCORE_CHANGE_THRESHOLD` | `0.5` | Minimum % score change to report |

## Dependencies

- Python 3.12+
- Playwright (with Chromium)
- playwright-stealth (bypass Vercel bot protection)
- requests (Telegram Bot API)

System libraries (Ubuntu/Debian):

```
libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64
libxdamage1 libasound2t64 libcups2t64 libcairo2 libpango-1.0-0
```
