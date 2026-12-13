"""Latverian operational status tracker and milestone achievements for DOOM."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any


MILESTONES: dict[str, tuple[str, str]] = {
    "first_decree": ("First Decree Enacted", "Created or updated your first workspace file."),
    "polyglot_builder": ("Architect of Latveria", "Scaffolded 3 or more files in a single build."),
    "self_healer": ("Latverian Phoenix", "Autonomously repaired a failing script from traceback."),
    "shell_master": ("Iron Gauntlet", "Executed 10 verified terminal commands."),
    "council_convener": ("Sovereign Council", "Convened multi-model deliberation via /council."),
    "tool_smith": ("Arcane Toolsmith", "Executed native or MCP tools autonomously."),
}

STATE_DISPLAY: dict[str, tuple[str, str]] = {
    "idle": ("IDLE", "Standing watch over Latveria"),
    "reasoning": ("REASONING", "Calculating optimal architecture"),
    "coding": ("FORGING", "Writing and patching decrees"),
    "executing": ("EXECUTING", "Testing commands in workspace"),
    "error": ("ALERT", "Analyzing runtime traceback"),
    "victorious": ("VICTORIOUS", "Decree fulfilled without flaw"),
    "council": ("COUNCIL", "Consulting assembled models"),
}


class DoomStatusTracker:
    """Tracks live operational state and persisted coding milestones under .doom/."""

    def __init__(self, origin_root: Path):
        self.origin_root = Path(origin_root).resolve()
        self.path = self.origin_root / ".doom" / "achievements.json"
        self.state = "idle"
        self.detail = STATE_DISPLAY["idle"][1]
        self.data: dict[str, Any] = {
            "stats": {
                "files_written": 0,
                "commands_run": 0,
                "self_heals": 0,
                "councils": 0,
                "tools_called": 0,
            },
            "unlocked": {},
        }
        self._load()

    def _load(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if isinstance(raw.get("stats"), dict):
                        self.data["stats"].update(raw["stats"])
                    if isinstance(raw.get("unlocked"), dict):
                        self.data["unlocked"].update(raw["unlocked"])
        except Exception:
            pass

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def set_state(self, state: str, detail: str | None = None) -> None:
        self.state = state if state in STATE_DISPLAY else "idle"
        self.detail = detail or STATE_DISPLAY[self.state][1]

    def unlock(self, milestone_id: str) -> bool:
        if milestone_id not in MILESTONES or milestone_id in self.data["unlocked"]:
            return False
        self.data["unlocked"][milestone_id] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._save()
        return True

    def record_files_written(self, count: int) -> list[str]:
        newly = []
        if count <= 0:
            return newly
        self.data["stats"]["files_written"] += count
        if self.unlock("first_decree"):
            newly.append(MILESTONES["first_decree"][0])
        if count >= 3 and self.unlock("polyglot_builder"):
            newly.append(MILESTONES["polyglot_builder"][0])
        self._save()
        return newly

    def record_command(self, success: bool) -> list[str]:
        newly = []
        self.data["stats"]["commands_run"] += 1
        if success and self.data["stats"]["commands_run"] >= 10:
            if self.unlock("shell_master"):
                newly.append(MILESTONES["shell_master"][0])
        self._save()
        return newly

    def record_self_heal(self) -> list[str]:
        self.data["stats"]["self_heals"] += 1
        newly = []
        if self.unlock("self_healer"):
            newly.append(MILESTONES["self_healer"][0])
        self._save()
        return newly

    def record_council(self) -> list[str]:
        self.data["stats"]["councils"] += 1
        newly = []
        if self.unlock("council_convener"):
            newly.append(MILESTONES["council_convener"][0])
        self._save()
        return newly

    def record_tool_call(self) -> list[str]:
        self.data["stats"]["tools_called"] += 1
        newly = []
        if self.unlock("tool_smith"):
            newly.append(MILESTONES["tool_smith"][0])
        self._save()
        return newly

    def badge_markup(self, palette: dict[str, str]) -> str:
        label, desc = STATE_DISPLAY.get(self.state, STATE_DISPLAY["idle"])
        a = palette["accent"]
        p = palette["primary"]
        d = palette["dim"]
        return f"[{a}]⚜ DOOMBOT [{label}][/{a}] [{d}]·[/{d}] [{p}]{desc}[/{p}]"

    def list_achievements(self) -> list[dict[str, str]]:
        out = []
        for mid, (title, desc) in MILESTONES.items():
            unlocked_at = self.data["unlocked"].get(mid, "")
            out.append({
                "id": mid,
                "title": title,
                "description": desc,
                "unlocked_at": unlocked_at,
                "status": "UNLOCKED" if unlocked_at else "LOCKED",
            })
        return out

    def to_dict(self) -> dict[str, Any]:
        label, desc = STATE_DISPLAY.get(self.state, STATE_DISPLAY["idle"])
        return {
            "state": self.state,
            "label": label,
            "detail": self.detail or desc,
            "stats": dict(self.data["stats"]),
            "achievements": self.list_achievements(),
        }
