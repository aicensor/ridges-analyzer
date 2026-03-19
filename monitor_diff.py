import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from monitor_config import SCORE_CHANGE_THRESHOLD


@dataclass
class ChangeEvent:
    change_type: str  # "new_agent", "dropped_agent", "rank_change", "score_change", "new_leader", "version_update"
    agent_name: str
    agent_url: str
    details: str
    priority: int  # 1=critical, 2=high, 3=medium


@dataclass
class DiffResult:
    changes: List[ChangeEvent]
    current_leader: Optional[dict]
    previous_leader: Optional[dict]
    total_agents_current: int
    total_agents_previous: int


def parse_score(score_str: str) -> float:
    try:
        return float(score_str.replace("%", "").strip())
    except (ValueError, AttributeError):
        return 0.0


def compute_diff(previous: dict, current: dict) -> DiffResult:
    prev_agents = {a["agent_id"]: a for a in previous.get("agents", [])}
    curr_agents = {a["agent_id"]: a for a in current.get("agents", [])}

    changes = []

    prev_leader = next((a for a in previous.get("agents", []) if a["rank"] == "1"), None)
    curr_leader = next((a for a in current.get("agents", []) if a["rank"] == "1"), None)

    # New #1 agent
    if curr_leader and (not prev_leader or prev_leader["agent_id"] != curr_leader["agent_id"]):
        changes.append(ChangeEvent(
            change_type="new_leader",
            agent_name=curr_leader["name"],
            agent_url=curr_leader["url"],
            details=f"New #1 agent: {curr_leader['name']} ({curr_leader['score']})",
            priority=1,
        ))

    # New agents entering the leaderboard
    for aid, agent in curr_agents.items():
        if aid not in prev_agents:
            changes.append(ChangeEvent(
                change_type="new_agent",
                agent_name=agent["name"],
                agent_url=agent["url"],
                details=f"New in top {len(curr_agents)}: {agent['name']} at rank {agent['rank']} ({agent['score']})",
                priority=2,
            ))

    # Agents that dropped out
    for aid, agent in prev_agents.items():
        if aid not in curr_agents:
            changes.append(ChangeEvent(
                change_type="dropped_agent",
                agent_name=agent["name"],
                agent_url=agent["url"],
                details=f"Dropped out: {agent['name']} (was rank {agent['rank']})",
                priority=3,
            ))

    # Changes for agents present in both snapshots
    for aid in set(prev_agents) & set(curr_agents):
        prev = prev_agents[aid]
        curr = curr_agents[aid]

        # Rank change
        try:
            prev_rank = int(prev["rank"])
            curr_rank = int(curr["rank"])
            if prev_rank != curr_rank:
                arrow = "\u2b06\ufe0f" if curr_rank < prev_rank else "\u2b07\ufe0f"
                changes.append(ChangeEvent(
                    change_type="rank_change",
                    agent_name=curr["name"],
                    agent_url=curr["url"],
                    details=f"{curr['name']}: rank {prev_rank} -> {curr_rank} {arrow}{abs(curr_rank - prev_rank)}",
                    priority=2,
                ))
        except ValueError:
            pass

        # Score change
        prev_score = parse_score(prev["score"])
        curr_score = parse_score(curr["score"])
        if abs(curr_score - prev_score) >= SCORE_CHANGE_THRESHOLD:
            diff_str = f"+{curr_score - prev_score:.1f}%" if curr_score > prev_score else f"{curr_score - prev_score:.1f}%"
            changes.append(ChangeEvent(
                change_type="score_change",
                agent_name=curr["name"],
                agent_url=curr["url"],
                details=f"{curr['name']}: score {prev['score']} -> {curr['score']} ({diff_str})",
                priority=2,
            ))

        # Version/name update
        if prev["name"] != curr["name"]:
            changes.append(ChangeEvent(
                change_type="version_update",
                agent_name=curr["name"],
                agent_url=curr["url"],
                details=f"Version update: {prev['name']} -> {curr['name']} (rank {curr['rank']})",
                priority=3,
            ))

    changes.sort(key=lambda c: c.priority)

    return DiffResult(
        changes=changes,
        current_leader=curr_leader,
        previous_leader=prev_leader,
        total_agents_current=len(curr_agents),
        total_agents_previous=len(prev_agents),
    )


def load_snapshot(path: str) -> dict:
    if not os.path.exists(path):
        return {"timestamp": None, "agents": []}
    with open(path, "r") as f:
        return json.load(f)


def save_snapshot(path: str, agents_list: list) -> dict:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    snapshot = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agents": agents_list,
    }
    with open(path, "w") as f:
        json.dump(snapshot, f, indent=2)
    return snapshot
