#!/usr/bin/env python3
"""
Ridges.AI Agent Scraper
Fetches agent source code and validator test results from https://www.ridges.ai
"""

import argparse
import logging
import os
import re
from typing import List, NamedTuple, Optional, Tuple

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from playwright_stealth import Stealth

BASE_URL = "https://www.ridges.ai"
EXPLORE_URL = f"{BASE_URL}/explore"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


class AgentInfo(NamedTuple):
    agent_id: str
    name: str
    rank: str
    score: str
    submitted: str
    url: str


def sanitize_name(name: str) -> str:
    """Remove chars invalid for folder names."""
    return re.sub(r'[\\/:*?"<>|]', "", name).strip() or "agent"


def _safe_text(locator, default: str = "") -> str:
    """Get inner text with short timeout; return default on failure."""
    try:
        return locator.inner_text(timeout=2000).strip()
    except Exception:
        return default


def extract_agents_from_explore(page, limit: int = 50) -> List[AgentInfo]:
    """Extract agent list from explore page."""
    page.goto(EXPLORE_URL, wait_until="domcontentloaded", timeout=60000)
    # Wait for Vercel challenge to resolve, then wait for actual content
    page.wait_for_selector('a[href^="/agent/"]', timeout=90000)

    # Scroll all overflow containers to load content
    for container in page.locator("div.overflow-y-auto").all():
        try:
            for _ in range(3):
                container.evaluate("el => { el.scrollTop = el.scrollHeight }")
                page.wait_for_timeout(200)
        except Exception:
            pass

    # Top Agents cards have "Submitted"; Benchmarks have "Released" - filter for Top Agents only
    all_links = page.locator('a[href^="/agent/"]')
    agents: List[AgentInfo] = []

    for i in range(all_links.count()):
        if len(agents) >= limit:
            break
        try:
            link = all_links.nth(i)
            # Only Top Agents (contain "Submitted"); skip Benchmarks (contain "Released")
            try:
                text = link.inner_text(timeout=1000)
                if "Submitted" not in text or "Released" in text:
                    continue
            except Exception:
                continue
            href = link.get_attribute("href")
            if not href or "/agent/" not in href:
                continue

            agent_id = href.split("/")[-1].strip()
            full_url = f"{BASE_URL}{href}"

            # Use short timeouts and fallbacks; rank = position in Top Agents list (1-based)
            rank = _safe_text(link.locator("div[class*='green'] span").first, str(len(agents) + 1))
            if not rank.isdigit():
                rank = str(len(agents) + 1)

            base = _safe_text(link.locator("span[class*='font-semibold']").first)
            version = _safe_text(link.locator("span[class*='muted-foreground']").first)
            name = (base + version).strip() or agent_id[:8]

            score = _safe_text(link.locator('span:has-text("%")').first)
            submitted = _safe_text(link.locator('span:has-text("Submitted")').first)

            agents.append(
                AgentInfo(
                    agent_id=agent_id,
                    name=name,
                    rank=rank,
                    score=score,
                    submitted=submitted,
                    url=full_url,
                )
            )
        except Exception as e:
            logger.warning("Failed to extract agent %d: %s", i + 1, e)

    return agents


def copy_source_code(page) -> Optional[str]:
    """Copy agent source code using the copy button and return it."""
    # Target copy button inside Agent Source Code section (not Miner Hotkey copy)
    agent_code_section = page.locator('div:has(span.font-bold:has-text("Agent Source Code"))').first
    copy_btn = agent_code_section.locator('button[title="Copy text"]').first

    if not copy_btn.count():
        return None

    for attempt in range(2):
        try:
            agent_code_section.scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            # Click inside Monaco editor to focus, select all (Ctrl+A), then copy
            monaco = agent_code_section.locator(".monaco-editor, textarea.inputarea").first
            if monaco.count():
                monaco.click()
                page.keyboard.press("Control+a")
                page.wait_for_timeout(100)
                page.keyboard.press("Control+c")
                page.wait_for_timeout(500)
                code = page.evaluate("() => navigator.clipboard.readText()")
            else:
                copy_btn.click()
                page.wait_for_timeout(800)
                code = page.evaluate("() => navigator.clipboard.readText()")
            # Reject if clipboard looks like agent ID (UUID) not code
            if code and code.strip() and not re.match(r'^[a-f0-9-]{36}$', code.strip()) and "import" in code:
                return code
        except Exception as e:
            logger.debug("Copy attempt %d failed: %s", attempt + 1, e)

    return None


def scrape_validator_tests(page) -> List[Tuple[int, List[Tuple[str, str, str]]]]:
    """
    Scrape test results for each validator.
    Returns list of (validator_index, [(problem_name, status, runtime), ...])
    """
    validator_links = page.locator(
        'div.flex.items-center.gap-2 a[href^="?evaluation="]'
    )
    results: List[Tuple[int, List[Tuple[str, str, str]]]] = []

    for i in range(validator_links.count()):
        try:
            link = validator_links.nth(i)
            link.click()
            page.wait_for_timeout(600)

            rows = page.locator("div.overflow-auto table tbody tr")
            tests: List[Tuple[str, str, str]] = []

            for j in range(rows.count()):
                row = rows.nth(j)
                problem_elem = row.locator('a[href^="/evaluation-run/"]').first
                problem_name = (
                    problem_elem.inner_text().strip() if problem_elem else ""
                )
                status_elem = row.locator(
                    "span.bg-green-500\\/10, span.bg-red-500\\/10"
                ).first
                status = (
                    status_elem.inner_text().strip() if status_elem else ""
                )
                last_td = row.locator("td").last
                runtime = last_td.inner_text().strip() if last_td else ""
                tests.append((problem_name, status, runtime))

            results.append((i + 1, tests))
        except Exception as e:
            logger.warning("Failed to scrape validator %d: %s", i + 1, e)
            results.append((i + 1, []))

    return results


def save_validator_tests(
    agent_folder: str, results: List[Tuple[int, List[Tuple[str, str, str]]]]
) -> None:
    """Save validator test results to test1.txt, test2.txt, test3.txt."""
    for idx, tests in results:
        path = os.path.join(agent_folder, f"test{idx}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("Problem Name\tStatus\tRuntime\n")
            for name, status, runtime in tests:
                f.write(f"{name}\t{status}\t{runtime}\n")
        logger.info("Saved %s (%d tests)", path, len(tests))


def scrape_agent(
    page, agent: AgentInfo, output_dir: str
) -> bool:
    """Scrape one agent: source code + validator tests. Returns True on success."""
    rank_num = agent.rank if agent.rank.isdigit() else "0"
    folder_name = f"top{rank_num}_{sanitize_name(agent.name)}"
    agent_folder = os.path.join(output_dir, folder_name)
    os.makedirs(agent_folder, exist_ok=True)

    try:
        page.goto(agent.url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)

        # Source code
        code = copy_source_code(page)
        if code:
            source_path = os.path.join(agent_folder, "source.py")
            with open(source_path, "w", encoding="utf-8") as f:
                f.write(code)
            logger.info("Saved source: %s", source_path)
        else:
            logger.warning("Could not copy source for %s", agent.name)
            open(os.path.join(agent_folder, "source.py"), "w").close()

        # Validator tests
        results = scrape_validator_tests(page)
        if results:
            save_validator_tests(agent_folder, results)
        else:
            logger.warning("No validator tests for %s", agent.name)

        return True
    except PlaywrightTimeoutError:
        logger.error("Timeout scraping %s", agent.name)
        return False
    except Exception as e:
        logger.error("Error scraping %s: %s", agent.name, e)
        return False


def ensure_playwright_browser() -> None:
    """Ensure Chromium is installed; install it if missing."""
    import subprocess
    import sys
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch()
    except Exception:
        logger.info("Installing Playwright Chromium browser (one-time)...")
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrape Ridges.AI agent source code and test results"
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        help="Start from agent rank N (1-based, default: 1)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Max agents to scrape (default: 50)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="output",
        help="Output base directory (default: output)",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=True,
        help="Run browser headless (default: True)",
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="Show browser window",
    )

    args = parser.parse_args()
    headless = args.headless and not args.no_headless
    output_dir = os.path.abspath(args.output)

    logger.info("Starting scraper (limit=%d, output=%s)", args.limit, output_dir)

    ensure_playwright_browser()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        page = context.new_page()
        Stealth().apply_stealth_sync(page)
        page.set_default_timeout(10000)

        try:
            all_agents = extract_agents_from_explore(page, limit=args.start + args.limit - 1)
            agents = all_agents[args.start - 1 : args.start - 1 + args.limit]
            logger.info("Scraping %d agent(s) (ranks %d-%d)", len(agents), args.start, args.start + len(agents) - 1)

            success = 0
            for i, agent in enumerate(agents, args.start):
                logger.info("[%d/%d] Scraping %s (%s)", i, len(agents), agent.name, agent.agent_id[:8])
                if scrape_agent(page, agent, output_dir):
                    success += 1

            logger.info("Done. %d/%d agents scraped to %s", success, len(agents), output_dir)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
