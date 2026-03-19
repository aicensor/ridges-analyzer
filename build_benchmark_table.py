#!/usr/bin/env python3
"""
Build a table of each agent vs benchmark problem: ✅, ❌, or ⚠️
(⚠️ = different results across the 3 validator tests).
"""

import csv
import os
import re
from collections import defaultdict

OUTPUT_DIR = "output"
TABLE_CSV = "benchmark_table.csv"
TABLE_MD = "benchmark_table.md"


def get_agent_folders(output_dir: str):
    """List topN_* folders sorted by rank N."""
    if not os.path.isdir(output_dir):
        return []
    folders = []
    for name in os.listdir(output_dir):
        path = os.path.join(output_dir, name)
        if not os.path.isdir(path):
            continue
        m = re.match(r"top(\d+)_(.+)", name)
        if m:
            rank = int(m.group(1))
            folders.append((rank, name, path))
    folders.sort(key=lambda x: x[0])
    return folders


def load_agent_tests(agent_path: str):
    """
    Load test1.txt, test2.txt, test3.txt for an agent.
    Returns dict: problem_name -> list of 3 statuses ("Passed" or "Failed").
    """
    results = defaultdict(list)
    for i in range(1, 4):
        path = os.path.join(agent_path, f"test{i}.txt")
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                name = row.get("Problem Name", "").strip()
                status = row.get("Status", "").strip()
                if name:
                    results[name].append(status)
    return dict(results)


def status_summary(statuses):
    """
    Given 1–3 statuses (Passed/Failed), return:
    - "✅" if all Passed
    - "❌" if all Failed
    - "⚠️" if mixed or only some results
    """
    if not statuses:
        return ""
    passed = sum(1 for s in statuses if s and s.lower() == "passed")
    failed = sum(1 for s in statuses if s and s.lower() == "failed")
    if passed == len(statuses):
        return "✅"
    if failed == len(statuses):
        return "❌"
    return "⚠️"


def main():
    output_dir = os.path.join(os.path.dirname(__file__), OUTPUT_DIR)
    agents = get_agent_folders(output_dir)
    if not agents:
        print("No agent folders found in", output_dir)
        return

    # Collect all problems and build agent -> problem -> summary
    all_problems = set()
    agent_data = {}  # agent_folder_name -> { problem -> "✅"|"❌"|"⚠️" }
    problem_scores = defaultdict(float)

    for rank, folder_name, path in agents:
        problem_statuses = load_agent_tests(path)
        all_problems.update(problem_statuses.keys())
        agent_data[folder_name] = {
            p: status_summary(problem_statuses[p]) for p in problem_statuses
        }
        # Calculate score based on pass ratio
        for p, statuses in problem_statuses.items():
            if not statuses:
                continue
            passed = sum(1 for s in statuses if s and s.lower() == "passed")
            problem_scores[p] += (passed / len(statuses))

    agents_sorted = [name for _, name, _ in agents]

    # Calculate counts
    agent_stats = {}
    for agent in agents_sorted:
        pass_count = 0
        warn_count = 0
        for p in all_problems:
            status = agent_data.get(agent, {}).get(p, "")
            if status == "✅":
                pass_count += 1
            elif status == "⚠️":
                warn_count += 1
        agent_stats[agent] = (pass_count, warn_count)

    # Sort problems by score (descending), then by name
    problems_sorted = sorted(all_problems, key=lambda p: (-problem_scores[p], p))

    # Write CSV
    csv_path = os.path.join(os.path.dirname(__file__), TABLE_CSV)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Agent", "Pass", "Warn"] + problems_sorted)
        # Add score row to CSV
        writer.writerow(["**Score**", "", ""] + [f"{problem_scores[p]:.2f}" for p in problems_sorted])
        for agent in agents_sorted:
            p_count, w_count = agent_stats[agent]
            row = [agent, p_count, w_count]
            for p in problems_sorted:
                row.append(agent_data.get(agent, {}).get(p, ""))
            writer.writerow(row)
    print("Wrote", csv_path)

    # Write Markdown table (compact: first 20 problems + note, or full)
    md_path = os.path.join(os.path.dirname(__file__), TABLE_MD)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Benchmark: Agent × Problem\n\n")
        f.write("- ✅ **Pass**: all 3 validators passed.\n")
        f.write("- ❌ **Fail**: all 3 validators failed.\n")
        f.write("- ⚠️ **Sometimes**: mixed pass/fail across validators.\n\n")
        # Full table (can be wide)
        header = "| Agent | ✅ | ⚠️ | " + " | ".join(problems_sorted) + " |\n"
        sep = "| --- | --- | --- | " + " | ".join("---" for _ in problems_sorted) + " |\n"
        f.write(header)
        f.write(sep)
        
        # Add score row
        score_row = "| **Score** | | | " + " | ".join(f"{problem_scores[p]:.2f}" for p in problems_sorted) + " |\n"
        f.write(score_row)

        for agent in agents_sorted:
            p_count, w_count = agent_stats[agent]
            cells = [agent, str(p_count), str(w_count)] + [agent_data.get(agent, {}).get(p, "") for p in problems_sorted]
            f.write("| " + " | ".join(cells) + " |\n")
    print("Wrote", md_path)


if __name__ == "__main__":
    main()
