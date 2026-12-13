"""Persistent personal memory, notes, and JARVIS-style briefings for DOOM."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from system_tools import format_system_metrics


class DoomMemory:
    """Stores user facts, preferences, and notes across sessions in .doom/memory.json."""

    def __init__(self, origin_root: Path):
        self.origin_root = Path(origin_root).resolve()
        self.path = self.origin_root / ".doom" / "memory.json"
        self.fallback_path = Path.home() / ".doom" / "memory.json"
        self.data: dict[str, Any] = {
            "profile": {},
            "facts": [],
            "notes": [],
        }
        self._load()

    def _load(self) -> None:
        for candidate in (self.path, self.fallback_path):
            try:
                if candidate.exists():
                    raw = json.loads(candidate.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        self.data["profile"] = raw.get("profile") or {}
                        self.data["facts"] = raw.get("facts") or []
                        self.data["notes"] = raw.get("notes") or []
                        self.path = candidate
                        return
            except Exception:
                continue

    def _save(self) -> None:
        payload = json.dumps(self.data, indent=2)
        for candidate in (self.path, self.fallback_path):
            try:
                candidate.parent.mkdir(parents=True, exist_ok=True)
                candidate.write_text(payload, encoding="utf-8")
                self.path = candidate
                return
            except Exception:
                continue

    def set_profile(self, key: str, value: str) -> str:
        k = key.strip().lower()
        v = value.strip()
        if not k or not v:
            return "Error: key and value are required."
        self.data["profile"][k] = v
        self._save()
        return f"Remembered {k} = {v}."

    def remember(self, text: str) -> str:
        fact = text.strip()
        if not fact:
            return "Error: nothing provided to remember."
        lower = fact.lower()
        # Extract common profile attributes automatically
        if lower.startswith(("my name is ", "i am ", "call me ")):
            for prefix in ("my name is ", "i am ", "call me "):
                if lower.startswith(prefix):
                    name = fact[len(prefix):].strip().strip(".")
                    if name:
                        self.data["profile"]["name"] = name
        existing = [f.get("text", "").lower() for f in self.data["facts"]]
        if fact.lower() not in existing:
            self.data["facts"].append({
                "text": fact,
                "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            })
            self._save()
        return f"Stored in DOOM's memory: {fact}"

    def add_note(self, text: str) -> str:
        note = text.strip()
        if not note:
            return "Error: note cannot be empty."
        self.data["notes"].append({
            "text": note,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
        self._save()
        return f"Note recorded: {note}"

    def forget(self, query: str) -> str:
        q = query.strip().lower()
        if not q:
            return "Error: specify what to forget."
        if q in self.data["profile"]:
            del self.data["profile"][q]
            self._save()
            return f"Forgotten profile field '{q}'."
        before_f = len(self.data["facts"])
        before_n = len(self.data["notes"])
        self.data["facts"] = [f for f in self.data["facts"] if q not in f.get("text", "").lower()]
        self.data["notes"] = [n for n in self.data["notes"] if q not in n.get("text", "").lower()]
        removed = (before_f - len(self.data["facts"])) + (before_n - len(self.data["notes"]))
        if removed:
            self._save()
            return f"Purged {removed} memory item(s) matching '{query}'."
        return f"No memory items matched '{query}'."

    def recall(self, query: str = "") -> str:
        q = query.strip().lower()
        lines: list[str] = []
        for k, v in self.data.get("profile", {}).items():
            if not q or q in k.lower() or q in str(v).lower():
                lines.append(f"[Profile] {k}: {v}")
        for f in self.data.get("facts", []):
            txt = f.get("text", "")
            if not q or q in txt.lower():
                lines.append(f"[Fact] {txt} ({f.get('saved_at', '')})")
        for n in self.data.get("notes", []):
            txt = n.get("text", "")
            if not q or q in txt.lower():
                lines.append(f"[Note] {txt} ({n.get('saved_at', '')})")
        return "\n".join(lines) or "DOOM's personal memory archive is currently empty."

    def prompt_summary(self, max_items: int = 8) -> str:
        parts: list[str] = []
        prof = self.data.get("profile") or {}
        if prof:
            parts.append("User Profile: " + ", ".join(f"{k}={v}" for k, v in prof.items()))
        facts = self.data.get("facts") or []
        for f in facts[-max_items:]:
            parts.append(f"- {f.get('text', '')}")
        return "\n".join(parts)

    def generate_briefing(
        self,
        workspace_root: Path,
        battery_text: str = "",
    ) -> str:
        now = datetime.now()
        hour = now.hour
        salutation = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        name = (self.data.get("profile") or {}).get("name")
        who = name if name else "Mortal"
        lines = [
            f"{salutation}, {who}. It is {now.strftime('%A, %B %d, %Y at %I:%M %p')}.",
            f"Active Workspace: {workspace_root}",
            format_system_metrics(workspace_root),
        ]
        if battery_text:
            lines.append(battery_text)
        notes = self.data.get("notes") or []
        if notes:
            lines.append("Recent Notes:")
            for n in notes[-3:]:
                lines.append(f"  - {n.get('text', '')}")
        facts = self.data.get("facts") or []
        if facts:
            lines.append(f"Stored Personal Facts: {len(facts)} remembered.")
        return "\n".join(lines)
