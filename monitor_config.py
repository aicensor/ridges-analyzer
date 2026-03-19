import os

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(PROJECT_DIR, "data")
OUTPUT_DIR = os.path.join(PROJECT_DIR, "output")
SNAPSHOT_PATH = os.path.join(DATA_DIR, "snapshot.json")
LOG_PATH = os.path.join(DATA_DIR, "monitor.log")

# Load .env file if it exists
_env_path = os.path.join(PROJECT_DIR, ".env")
if os.path.isfile(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _key, _val = _line.split("=", 1)
                os.environ.setdefault(_key.strip(), _val.strip())

# Telegram config -- set via environment variables or .env file
TELEGRAM_BOT_TOKEN = os.environ.get("RIDGES_TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("RIDGES_TELEGRAM_CHAT_ID", "")

# Scraping config
AGENT_LIMIT = int(os.environ.get("RIDGES_AGENT_LIMIT", "50"))
HEADLESS = True

# Monitoring thresholds
SCORE_CHANGE_THRESHOLD = 0.5  # Minimum % change to report
