"""Skills, custom markdown slash commands, Python plugin hooks, and wildcard permissions for DOOM."""

from __future__ import annotations

import fnmatch
import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Skill:
    name: str
    path: Path
    instructions: str


@dataclass
class PermissionSet:
    """Resolve wildcard allow/ask/deny rules for a tool or action name."""

    rules: dict[str, str] = field(default_factory=lambda: {"*": "ask"})

    def resolve(self, tool: str) -> str:
        ordered = sorted(
            self.rules.items(),
            key=lambda item: (item[0] == "*", item[0].count("*")),
        )
        aliases = {
            "read": ("read_file", "list_dir", "grep", "read"),
            "edit": ("write_file", "edit_file", "write"),
            "write": ("write_file", "edit_file", "write"),
            "bash": ("run_shell", "run_bash", "shell"),
            "shell": ("run_shell", "run_bash", "shell"),
            "list": ("list_dir",),
            "mcp": ("mcp__*", "mcp"),
        }
        for pattern, action in ordered:
            matches = aliases.get(pattern, (pattern,))
            if any(fnmatch.fnmatch(tool, candidate) for candidate in matches):
                return action if action in {"allow", "ask", "deny"} else "ask"
        return "ask"

    @classmethod
    def from_config(cls, value: Any) -> "PermissionSet":
        if value == "allow":
            return cls({"*": "allow"})
        if value == "deny":
            return cls({"*": "deny"})
        if isinstance(value, dict):
            return cls({str(k): str(v) for k, v in value.items()})
        return cls()


@dataclass
class ProjectExtensionsConfig:
    root: Path
    permissions: PermissionSet = field(default_factory=PermissionSet)
    commands: dict[str, str] = field(default_factory=dict)
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    model: str | None = None

    @classmethod
    def load(cls, root: Path) -> "ProjectExtensionsConfig":
        candidates = [
            root / "doom.json",
            root / ".doom" / "config.json",
            root / "opencode.json",
            root / ".opencode" / "config.json",
        ]
        for path in candidates:
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return cls(
                    root=root,
                    permissions=PermissionSet.from_config(
                        data.get("permission", data.get("permissions"))
                    ),
                    commands={str(k): str(v) for k, v in data.get("command", {}).items()},
                    agents=data.get("agent", {})
                    if isinstance(data.get("agent", {}), dict)
                    else {},
                    model=data.get("model") if isinstance(data.get("model"), str) else None,
                )
            except (OSError, json.JSONDecodeError):
                continue
        return cls(root=root)


def load_skills(root: Path, origin_root: Path | None = None) -> list[Skill]:
    """Discovers SKILL.md modules from .doom/skills, .opencode/skills, and user config."""
    search_roots = [
        root / ".doom" / "skills",
        root / ".opencode" / "skills",
        Path.home() / ".config" / "opencode" / "skills",
    ]
    if origin_root and origin_root != root:
        search_roots.append(origin_root / ".doom" / "skills")

    found: list[Skill] = []
    seen_names: set[str] = set()
    for folder in search_roots:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*/SKILL.md")):
            try:
                name = path.parent.name
                if name in seen_names:
                    continue
                seen_names.add(name)
                found.append(
                    Skill(name=name, path=path, instructions=path.read_text(encoding="utf-8"))
                )
            except OSError:
                continue
    return found


def load_markdown_commands(
    root: Path, origin_root: Path | None = None
) -> dict[str, str]:
    """Loads custom slash commands from .doom/commands/*.md or .opencode/commands/*.md."""
    result: dict[str, str] = {}
    search_dirs = [
        root / ".doom" / "commands",
        root / ".opencode" / "commands",
    ]
    if origin_root and origin_root != root:
        search_dirs.append(origin_root / ".doom" / "commands")

    for cmd_dir in search_dirs:
        if not cmd_dir.is_dir():
            continue
        for path in sorted(cmd_dir.glob("*.md")):
            try:
                if path.stem not in result:
                    result[path.stem] = path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
    return result


def load_plugins(root: Path, origin_root: Path | None = None) -> list[Path]:
    """Discovers plugin scripts/manifests under .doom/plugins and .opencode/plugins."""
    folders = [
        root / ".doom" / "plugins",
        root / ".opencode" / "plugins",
        Path.home() / ".config" / "opencode" / "plugins",
    ]
    if origin_root and origin_root != root:
        folders.append(origin_root / ".doom" / "plugins")

    plugins: list[Path] = []
    seen: set[Path] = set()
    for folder in folders:
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            if p.suffix in {".py", ".json", ".js"} and p.resolve() not in seen:
                seen.add(p.resolve())
                plugins.append(p)
    return plugins


def load_plugin_hooks(
    root: Path, origin_root: Path | None = None
) -> list[Any]:
    """Loads Python plugin `on_event(event, **kwargs)` callables."""
    hooks = []
    for path in load_plugins(root, origin_root):
        if path.suffix != ".py":
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                f"doom_plugin_{path.stem}", path
            )
            module = importlib.util.module_from_spec(spec)
            if spec and spec.loader:
                spec.loader.exec_module(module)
                fn = getattr(module, "on_event", None)
                if callable(fn):
                    hooks.append(fn)
        except Exception:
            continue
    return hooks


def emit_plugin_event(hooks: list[Any], event: str, **payload: Any) -> None:
    """Safely invokes loaded plugin hooks for lifecycle events."""
    for hook in hooks:
        try:
            hook(event, **payload)
        except Exception:
            continue
