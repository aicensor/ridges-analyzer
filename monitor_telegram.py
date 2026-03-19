import logging
from typing import List

import requests

from monitor_diff import DiffResult

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


def format_changes_message(diff: DiffResult, timestamp: str) -> str:
    if not diff.changes:
        return ""

    lines = [f"<b>Ridges.AI Leaderboard Update</b>", f"<i>{timestamp}</i>", ""]

    critical = [c for c in diff.changes if c.priority == 1]
    high = [c for c in diff.changes if c.priority == 2]
    medium = [c for c in diff.changes if c.priority == 3]

    if critical:
        lines.append("<b>--- CRITICAL ---</b>")
        for c in critical:
            lines.append(f"  {c.details}")
        lines.append("")

    if high:
        lines.append("<b>Changes:</b>")
        for c in high:
            lines.append(f"  {c.details}")
        lines.append("")

    if medium:
        lines.append("<b>Other:</b>")
        for c in medium:
            lines.append(f"  {c.details}")
        lines.append("")

    lines.append(f"Total agents tracked: {diff.total_agents_current}")
    return "\n".join(lines)


def send_telegram_message(token: str, chat_id: str, text: str, parse_mode: str = "HTML") -> bool:
    if not token or not chat_id:
        logger.error("Telegram token or chat_id not configured")
        return False

    chunks = _split_message(text, max_len=4000)

    for chunk in chunks:
        try:
            resp = requests.post(
                TELEGRAM_API.format(token=token),
                json={
                    "chat_id": chat_id,
                    "text": chunk,
                    "parse_mode": parse_mode,
                    "disable_web_page_preview": True,
                },
                timeout=30,
            )
            if resp.status_code != 200:
                logger.error("Telegram API error %d: %s", resp.status_code, resp.text)
                return False
        except requests.RequestException as e:
            logger.error("Telegram send failed: %s", e)
            return False
    return True


def _split_message(text: str, max_len: int = 4000) -> List[str]:
    if len(text) <= max_len:
        return [text]
    chunks = []
    current = ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > max_len:
            chunks.append(current)
            current = line
        else:
            current = current + "\n" + line if current else line
    if current:
        chunks.append(current)
    return chunks
