"""DOOM Agent Core: Autonomous model routing, diff approvals, yolo mode, and council orchestration."""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

from doom_council import deliberate
from extensions import PermissionSet, ProjectExtensionsConfig


def build_unified_diff(target_path: Path, new_content: str, label: str) -> str:
    """Builds a unified diff string comparing existing file text against new_content."""
    new_lines = new_content.splitlines(keepends=True)
    if target_path.exists() and target_path.is_file():
        old_lines = target_path.read_text(encoding="utf-8", errors="replace").splitlines(
            keepends=True
        )
        diff = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{label}",
                tofile=f"b/{label}",
                n=3,
            )
        )
        return "".join(diff)
    # Brand-new file preview
    diff = list(
        difflib.unified_diff(
            [],
            new_lines[:60],
            fromfile="/dev/null",
            tofile=f"b/{label}",
            n=3,
        )
    )
    if len(new_lines) > 60:
        diff.append(f"... ({len(new_lines) - 60} more lines)\n")
    return "".join(diff)


class DoomAgentCore:
    DEFAULTS: dict[str, Any] = {
        "model_mode": "auto",
        "permissions": {
            "read": "allow",
            "search": "allow",
            "mcp": "ask",
            "write": "ask",
            "shell": "ask",
            "network": "ask",
        },
        "always_allow": [],
        "council_models": [],
        "council_synthesizer": "",
        "base_url": "http://localhost:11434/v1",
    }

    def __init__(self, root: Path, client: Any):
        self.root = Path(root).resolve()
        self.client = client
        self.yolo: bool = False
        self.path = self.root / ".doom" / "agent_core.json"
        self.config = self._load()
        self.always_allow = set(self.config.get("always_allow", []))
        self.ext_config = ProjectExtensionsConfig.load(self.root)
        self.ext_permissions: PermissionSet = self.ext_config.permissions

    def set_workspace(self, new_root: Path) -> None:
        self.root = Path(new_root).resolve()
        self.path = self.root / ".doom" / "agent_core.json"
        self.config = self._load()
        self.always_allow = set(self.config.get("always_allow", []))
        self.ext_config = ProjectExtensionsConfig.load(self.root)
        self.ext_permissions = self.ext_config.permissions

    def _load(self) -> dict[str, Any]:
        cfg = json.loads(json.dumps(self.DEFAULTS))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    cfg.update({k: v for k, v in saved.items() if k in cfg})
                    if isinstance(saved.get("permissions"), dict):
                        cfg["permissions"].update(saved["permissions"])
        except (OSError, ValueError, TypeError):
            pass
        return cfg

    def save(self) -> None:
        self.config["always_allow"] = sorted(self.always_allow)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def toggle_yolo(self) -> bool:
        self.yolo = not self.yolo
        return self.yolo

    @staticmethod
    def choose_model(prompt: str, available: list[str]) -> str:
        """Task-aware model routing, constrained to models actually installed."""
        names = [m for m in available if m]
        if not names:
            return ""
        text = prompt.lower()
        coding = any(
            w in text
            for w in (
                "code",
                "bug",
                "debug",
                "function",
                "python",
                "javascript",
                "typescript",
                "implement",
                "refactor",
                "stack trace",
                "compile",
                "test",
                "api",
                "build",
                "fix",
                "file",
                "create",
            )
        )
        reasoning = any(
            w in text
            for w in (
                "prove",
                "derive",
                "compare",
                "analyze",
                "reason",
                "tradeoff",
                "architecture",
                "step by step",
                "design decision",
                "plan",
                "review",
                "research",
            )
        )
        preferences = (
            ("qwen2.5-coder:7b", "qwen2.5-coder:3b", "qwen3-coder", "qwen3:8b")
            if coding
            else ("qwen3.5:9b", "qwen3:8b", "deepseek-r1", "llama3.2:3b")
            if reasoning
            else ("llama3.2:3b", "qwen3:8b", "qwen3.5:9b")
        )
        for pref in preferences:
            match = next(
                (m for m in names if m == pref or m.startswith(pref + "-")), None
            )
            if match:
                return match
        return names[0]

    def select_model(self, prompt: str, sticky_for_chat: bool = False) -> str:
        mode = self.config.get("model_mode", "auto")
        if mode != "auto":
            return mode
        available = self.client.get_installed_models()
        if not available:
            return ""
        if sticky_for_chat:
            current = getattr(self.client, "model_name", "")
            # Avoid cold-unloading/reloading models on casual chat if a fast model is already warm
            is_heavy = any(tag in current.lower() for tag in (":8b", ":9b", ":14b", ":32b", "deepseek-r1"))
            if current in available and not is_heavy:
                return current
            fast = next(
                (m for m in available if any(t in m.lower() for t in ("3b", "1.5b", "2b", "mini"))),
                None,
            )
            if fast:
                self.client.model_name = fast
                return fast
            if current in available:
                return current
        selected = self.choose_model(prompt, available)
        if selected:
            self.client.model_name = selected
        return selected

    def resolve_policy(self, action: str) -> str:
        category = {
            "file_write": "write",
            "write_file": "write",
            "edit_file": "write",
            "shell": "shell",
            "run_shell": "shell",
            "run_bash": "shell",
            "bg_start": "shell",
            "bg_stop": "shell",
            "bg_logs": "read",
            "open_target": "shell",
            "clipboard_read": "read",
            "clipboard_write": "write",
            "system_info": "read",
            "notify": "read",
            "list_processes": "read",
            "media_control": "shell",
            "battery_status": "read",
            "capture_screen": "read",
            "read_screen": "read",
            "remember_fact": "write",
            "recall_memory": "read",
            "morning_briefing": "read",
            "read_file": "read",
            "list_dir": "read",
            "grep": "search",
            "web_search": "network",
            "fetch_url": "network",
            "http_probe": "network",
        }.get(action, action)
        if action.startswith("mcp__"):
            category = "mcp"

        # Project extension wildcard rules take precedence if non-default
        if self.ext_config.permissions.rules != {"*": "ask"}:
            ext_pol = self.ext_permissions.resolve(action)
            if ext_pol in {"allow", "deny"}:
                return ext_pol

        return self.config.get("permissions", {}).get(category, "ask")

    def approve(
        self,
        action: str,
        target: str,
        palette: dict[str, str],
        always: bool = False,
        diff_text: str | None = None,
    ) -> bool:
        category = {
            "file_write": "write",
            "write_file": "write",
            "edit_file": "write",
            "shell": "shell",
            "run_shell": "shell",
            "run_bash": "shell",
            "bg_start": "shell",
            "bg_stop": "shell",
        }.get(action, "mcp" if action.startswith("mcp__") else action)

        policy = self.resolve_policy(action)
        if policy == "deny":
            from rich.console import Console

            Console(legacy_windows=False).print(
                f"[bold red]Permission denied by Agent Core policy:[/bold red] {category}"
            )
            return False

        if self.yolo or policy == "allow" or category in self.always_allow:
            return True

        from rich.console import Console
        from rich.panel import Panel
        from rich.prompt import Prompt
        from rich.syntax import Syntax

        c = Console(legacy_windows=False)
        c.print(f"[{palette['accent']}]⚜ AGENT CORE APPROVAL ⚜[/{palette['accent']}]")
        c.print(f"[bold]Action:[/bold] {category}\n[bold]Target:[/bold] {target}")

        if diff_text and diff_text.strip():
            preview_lines = diff_text.splitlines()
            snippet = "\n".join(preview_lines[:50])
            if len(preview_lines) > 50:
                snippet += f"\n... ({len(preview_lines) - 50} more diff lines)"
            c.print(
                Panel(
                    Syntax(snippet, "diff", theme="monokai", line_numbers=False),
                    title=f"Proposed Diff: {target}",
                    border_style=palette["dim"],
                    padding=(0, 1),
                )
            )

        answer = Prompt.ask(
            "Allow? [y]es / [a]lways / [n]o", choices=["y", "a", "n"], default="n"
        ).lower()
        if answer == "a":
            self.always_allow.add(category)
            self.save()
            return True
        return answer == "y"

    def set_permission(self, category: str, value: str) -> None:
        if category not in {"read", "search", "mcp", "write", "shell", "network"}:
            raise ValueError("Unknown permission category")
        if value not in {"allow", "ask", "deny"}:
            raise ValueError("Permission must be allow, ask, or deny")
        self.config.setdefault("permissions", {})[category] = value
        self.save()

    def run_council(
        self, prompt: str, palette: dict[str, str], research: str = ""
    ) -> str:
        available = self.client.get_installed_models()
        chosen = self.config.get("council_models") or available[:3]
        models = [m for m in chosen if m in available]
        if len(models) < 2:
            from rich.console import Console

            Console(legacy_windows=False).print(
                "[yellow]Council requires at least two installed models. Install more models or configure council_models.[/yellow]"
            )
            return ""
        from rich.console import Console
        from rich.panel import Panel

        console = Console(legacy_windows=False)
        console.print(
            f"[{palette['accent']}]⚜ THE LATVERIAN COUNCIL CONVENES ⚜[/{palette['accent']}]"
        )

        def progress(model: str, answer: str) -> None:
            console.print(f"[dim green]Council consulted:[/dim green] {model}")

        base_url = self.config.get("base_url") or "http://localhost:11434/v1"
        synthesizer = self.config.get("council_synthesizer") or None
        final, _answers = deliberate(
            base_url,
            "ollama",
            models,
            prompt,
            research=research,
            on_progress=progress,
            synthesizer_model=synthesizer,
        )
        console.print(
            Panel(final, title="COUNCIL SYNTHESIS", border_style=palette["primary"])
        )
        return final

    def status(self) -> str:
        rows = [
            f"Workspace: {self.root}",
            f"Model mode: {self.config.get('model_mode', 'auto')}",
            f"YOLO auto-approve: {'ON' if self.yolo else 'OFF'}",
        ]
        rows += [
            f"Permission {k}: {v}"
            for k, v in self.config.get("permissions", {}).items()
        ]
        rows += [
            f"Always allowed: {', '.join(sorted(self.always_allow)) or 'none'}",
            f"Council models: {', '.join(self.config.get('council_models') or ['auto-select'])}",
            f"Council synthesizer: {self.config.get('council_synthesizer') or 'auto'}",
        ]
        return "\n".join(rows)
