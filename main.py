"""DOOM: Autonomous Terminal-based AI Software Engineering CLI Agent.

Sovereign monarch of the terminal, powered by Ollama, Rich, and MCP.
"""

import argparse
import atexit
from dataclasses import dataclass
import json
import os
from pathlib import Path
import random
import re
import shlex
import subprocess
import sys
import textwrap
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from context import ProjectContext
from context_manager import TokenContextManager
from mcp_client import MCPManager
from ollama_client import OllamaClient
from prompts import (
    CHAT_SYSTEM_PROMPT,
    SUBAGENT_ROLES,
    get_fix_message,
    get_initial_messages,
    get_planning_message,
    get_research_message,
    get_review_message,
)
from rich.align import Align
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from runner import BackgroundManager, CommandRunner
from snapshots import SnapshotManager
from storage import DoomStore, SessionStorage
from agent_core import DoomAgentCore, build_unified_diff
from doom_status import DoomStatusTracker
from extensions import (
    emit_plugin_event,
    load_markdown_commands,
    load_plugin_hooks,
    load_plugins,
    load_skills,
)
from system_tools import format_system_metrics, list_running_processes
from tools import DoomToolkit, NEEDS_APPROVAL, TOOL_LABELS, web_search
from web_ui import DoomWebContext, start_web_server
from input_reader import read_multiline_block, read_user_prompt
from jarvis_intents import match_and_execute_intent
from memory import DoomMemory
from pc_control import (
    analyze_screen,
    capture_screenshot,
    get_battery_status,
    media_control,
)
from voice import VOICE_PROFILES, VoiceEngine, contains_wake_word

# Ensure UTF-8 output encoding on Windows consoles
if sys.platform == "win32":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

console = Console(legacy_windows=False)

DOOM_EASTER_EGG_SPEECH = (
    "I am DOOM. All code bends to my will, and all logic answers to my decree."
    " Tremble, mortal, and speak quickly—my time is far too sovereign to"
    " waste."
)

WINDOW_COLORS = {
    "latveria": {"bg": "#0a1f11", "fg": "#e2e8f0"},
    "monarch": {"bg": "#1c1708", "fg": "#fef08a"},
    "titanium": {"bg": "#0f172a", "fg": "#f8fafc"},
    "arcane": {"bg": "#1b0b24", "fg": "#f5d0fe"},
    "crimson": {"bg": "#200909", "fg": "#fed7aa"},
}

DOOM_PALETTES = {
    "latveria": {
        "primary": "bold green",
        "dim": "dim green",
        "accent": "bold yellow",
        "metal": "bold white",
        "status_core": "bold cyan",
        "status_role": "bold yellow",
        "prompt": "bold green",
    },
    "monarch": {
        "primary": "bold yellow",
        "dim": "dim yellow",
        "accent": "bold green",
        "metal": "bold white",
        "status_core": "bold green",
        "status_role": "bold white",
        "prompt": "bold yellow",
    },
    "titanium": {
        "primary": "bold white",
        "dim": "dim white",
        "accent": "bold green",
        "metal": "bold bright_black",
        "status_core": "bold green",
        "status_role": "bold yellow",
        "prompt": "bold white",
    },
    "arcane": {
        "primary": "bold magenta",
        "dim": "dim magenta",
        "accent": "bold yellow",
        "metal": "bold cyan",
        "status_core": "bold cyan",
        "status_role": "bold magenta",
        "prompt": "bold magenta",
    },
    "crimson": {
        "primary": "bold red",
        "dim": "dim red",
        "accent": "bold yellow",
        "metal": "bold white",
        "status_core": "bold yellow",
        "status_role": "bold red",
        "prompt": "bold red",
    },
}


def set_terminal_window_color(name: str = "latveria") -> None:
    cfg = WINDOW_COLORS.get(name, WINDOW_COLORS["latveria"])
    bg = cfg["bg"]
    fg = cfg["fg"]
    sys.stdout.write(f"\033]11;{bg}\007\033]10;{fg}\007")
    sys.stdout.flush()


def reset_terminal_window_color() -> None:
    sys.stdout.write("\033]111\007\033]110\007")
    sys.stdout.flush()


atexit.register(reset_terminal_window_color)


def get_banner_text(palette: dict[str, str]) -> str:
    p = palette["primary"]
    a = palette["accent"]
    return f"""
  [{a}]⚜[/{a}]  [{p}]██████╗  ██████╗  ██████╗ ███╗   ███╗[/{p}]  [{a}]⚜[/{a}]
     [{p}]██╔══██╗██╔═══██╗██╔═══██╗████╗ ████║[/{p}]
     [{p}]██║  ██║██║   ██║██║   ██║██╔████╔██║[/{p}]      [{a}]ALL CODE BENDS TO DOOM[/{a}]
     [{p}]██║  ██║██║   ██║██║   ██║██║╚██╔╝██║[/{p}]
     [{p}]██████╔╝╚██████╔╝╚██████╔╝██║ ╚═╝ ██║[/{p}]
     [{p}]╚═════╝  ╚═════╝  ╚═════╝ ╚═╝     ╚═╝[/{p}]
"""


def print_banner(
    model_name: str,
    active_subagent: str,
    palette: dict[str, str],
    token_stats: dict[str, Any] | None = None,
) -> None:
    p = palette["primary"]
    d = palette["dim"]
    banner_raw = get_banner_text(palette)

    tokens_display = ""
    if token_stats:
        used = token_stats.get("used", 0)
        total = token_stats.get("max", 4096)
        pct = token_stats.get("percent", 0.0)
        color = "green" if pct < 60 else "yellow" if pct < 85 else "red"
        tokens_display = (
            f"   │   [{p}]CONTEXT:[/{p}] [{color}]{used}/{total} ({pct}%)[/{color}]"
        )

    header_content = (
        f"{banner_raw.strip()}\n"
        f"[{d}]──────────────────────────────────────────────────────────────────────[/{d}]\n"
        f"  [{p}]CORE:[/{p}]"
        f" [{palette['status_core']}]{model_name}[/{palette['status_core']}]  "
        " │   "
        f"[{p}]ROLE:[/{p}]"
        f" [{palette['status_role']}]{active_subagent.upper()}[/{palette['status_role']}]"
        f"{tokens_display}"
    )

    console.print(
        Panel(
            Align.center(Text.from_markup(header_content)),
            border_style=p,
            subtitle=(
                f"[{d}]Type /help for controls.[/{d}]"
            ),
            padding=(0, 2),
        )
    )


def display_help() -> None:
    table = Table(
        title="COMMAND PROTOCOLS",
        border_style="green",
        header_style="bold yellow",
        show_lines=True,
    )
    table.add_column("Command", style="bold green", no_wrap=True)
    table.add_column("Arguments", style="yellow")
    table.add_column("Description", style="white")

    commands = [
        ("/help", "", "Show this commands reference table"),
        ("/exit", "", "Exit the DOOM interactive session"),
        ("/clear", "", "Clear conversation history and terminal screen"),
        (
            "/context",
            "[compact]",
            "Inspect token context usage meter or force compact",
        ),
        ("/files", "", "List all tracked files in the workspace"),
        ("/pwd", "", "Display the active workspace directory"),
        ("/cd", "<dir>", "Switch active workspace folder mid-session"),
        ("/workspace", "<dir>", "Alias for /cd to rebind workspace root"),
        ("/read", "<path>", "Display file contents with syntax highlighting"),
        ("/add", "<path>", "Load a local file into the AI's active context"),
        (
            "/save",
            "<path>",
            "Manually save the last generated code block to a file",
        ),
        ("/undo", "<path> | workspace", "Revert a file or workspace to latest snapshot"),
        ("/snapshots", "[path | workspace]", "List file or workspace snapshots"),
        ("/run", "<cmd> (or !<cmd>)", "Execute a shell command with approval & safety checks"),
        ("/bg", "start | list | logs | stop", "Manage background dev servers (FastAPI, Flask, Vite)"),
        ("/sys", "[ps <filter>]", "Show live CPU, RAM, disk telemetry or active processes"),
        ("/checkpoint", "[msg]", "Create a workspace snapshot (and optional git checkpoint)"),
        ("/build", "<task>", "Force build mode: write files and run commands autonomously"),
        ("/paste", "", "Enter multi-line block paste mode (finish with END)"),
        ("/btw", "<question>", "Ask a quick side question without changing history/files"),
        ("/plan", "<task>", "Generate a structured implementation plan"),
        (
            "/review",
            "<path>",
            "Perform a 4-point code quality and security review",
        ),
        ("/fix", "[path]", "Diagnose the last failed command or target file and fix it"),
        ("/research", "<query>", "Search symbols across files and analyze usage"),
        ("/web", "[query]", "Search the public web or launch the local Web Dashboard"),
        ("/github", "<args>", "Run GitHub CLI (gh) commands inside the workspace"),
        ("/yolo", "", "Toggle auto-approve for edits and shell commands in session"),
        ("/subagent", "list | set <role>", "Inspect or switch active persona"),
        (
            "/session",
            "save | load | fork | list",
            "Persist, restore, or fork named chat sessions",
        ),
        ("/model", "list | set <name> | auto", "List, switch, or enable automatic model routing"),
        ("/agent", "status | permission <category> <allow|ask|deny>", "Configure Agent Core approvals and policy"),
        ("/council", "<task>", "Convene multiple installed models and synthesize their answers"),
        ("/skills", "", "List discovered SKILL.md modules"),
        ("/plugins", "", "List discovered plugins and custom markdown commands"),
        ("/remember", "<fact>", "Store a persistent personal fact across sessions"),
        ("/memory", "[query]", "Inspect stored personal profile, facts, and notes"),
        ("/forget", "<query>", "Remove matching facts or notes from memory"),
        ("/briefing", "", "Show DOOM's morning/status briefing"),
        ("/screen", "[question]", "Capture screenshot or analyze active screen via AI"),
        ("/media", "<up|down|mute|play|next|prev>", "Control system volume and media playback"),
        ("/speak", "[on|off|doom|natural|fast|test]", "Toggle Doctor Doom voice replies or vocal profile"),
        ("/voice", "[talk|test|doom|natural|fast]", "Listen via mic, hands-free loop, or test Doctor Doom voice"),
        ("/achievements", "", "Show Latverian operational stats and milestones"),
        (
            "/theme",
            "list | set <theme>",
            "Inspect or change syntax highlighting theme",
        ),
        (
            "/palette",
            "list | set <name>",
            "Switch terminal window and UI color themes live",
        ),
        (
            "/mcp",
            "list | call <tool> <args>",
            "Inspect connected MCP servers or invoke tools",
        ),
    ]

    for cmd, args, desc in commands:
        table.add_row(cmd, args, desc)

    console.print(table)


# ==============================================================================
# WORKSPACE CONTEXT AWARENESS
# ==============================================================================

def get_workspace_tree_summary(context: ProjectContext, max_files: int = 20) -> str:
    """Returns a formatted summary of up to max_files in the workspace."""
    try:
        get_files_fn = getattr(
            context,
            "get_project_files",
            getattr(context, "list_files", None),
        )
        files = get_files_fn() if get_files_fn else []
    except Exception:
        files = []

    if not files:
        return "[ACTIVE WORKSPACE: Empty (no tracked files)]"

    total = len(files)
    shown = files[:max_files]
    lines = ["[ACTIVE WORKSPACE FILE TREE]:"]
    for f in shown:
        lines.append(f"  ├── {str(f).replace(os.sep, '/')}")
    if total > max_files:
        lines.append(f"  └── ... and {total - max_files} more tracked files.")
    return "\n".join(lines)


def safe_read_file(context: ProjectContext, filepath: str) -> tuple[bool, str]:
    """Safely reads a file from ProjectContext handling both tuple and string returns."""
    try:
        res = context.read_file(filepath)
        if isinstance(res, tuple):
            return res
        if res is not None:
            return True, str(res)
        return False, f"File not found: '{filepath}'"
    except Exception as e:
        return False, f"Error reading file '{filepath}': {e}"


# ==============================================================================
# CODE SANITIZATION & DIRECTIVE STRIPPING
# ==============================================================================

def sanitize_code_content(raw_code: str) -> str:
    """Sanitizes code by stripping directives and applying global textwrap.dedent.

    1. Removes all inline/block directives: [EXECUTE: ...], [FILE: ...], ```execute: ...```
    2. Removes standalone directive lines.
    3. Globally dedents leading whitespace from markdown nested lists so Python
       scripts never throw IndentationError.
    4. Guarantees clean trailing newline.
    """
    if not raw_code:
        return ""

    # Strip inline bracket directives
    code = re.sub(r"\[EXECUTE:\s*.+?\]", "", raw_code, flags=re.IGNORECASE)
    code = re.sub(r"\[FILE:\s*.+?\]", "", code, flags=re.IGNORECASE)
    code = re.sub(r"```+(?:EXECUTE|execute):?.*?```+", "", code, flags=re.DOTALL)

    # Strip standalone directive lines (including when preceded by comments)
    clean_lines = []
    for line in code.splitlines():
        stripped = line.strip()
        if re.match(
            r"^(?:#|//|--|/\*|\*)?\s*\[?(?:EXECUTE|FILE):\s*.+?\]?\s*(\*/)?$",
            stripped,
            re.IGNORECASE,
        ):
            continue
        clean_lines.append(line)
    code = "\n".join(clean_lines)

    # Globally dedent leading markdown whitespace
    code = textwrap.dedent(code)

    return code.strip("\r\n") + "\n"


# ==============================================================================
# ROBUST MULTI-FILE SCAFFOLDING & PARSING
# ==============================================================================

@dataclass
class ParsedCodeBlock:
    index: int
    lang: str
    code: str
    preceding_text: str
    explicit_file: str | None = None


def extract_candidate_filenames(text: str) -> list[str]:
    """Extracts candidate filenames with recognizable extensions from arbitrary text."""
    pattern = (
        r"\b([a-zA-Z0-9_\-\.\/\\]+\."
        r"(?:html|css|js|ts|jsx|tsx|py|json|sh|bash|sql|md|yaml|yml|txt|toml|rs|go|cpp|c|h))\b"
    )
    candidates = []
    seen = set()
    for match in re.finditer(pattern, text, re.IGNORECASE):
        candidate = match.group(1).replace("\\", "/").strip().lstrip("./")
        # Filter obvious false positives
        lower_cand = candidate.lower()
        if (
            lower_cand.startswith("http")
            or lower_cand.startswith("/")
            or lower_cand in ("node.js", "v1.0", "v2.0", "0.0.0.0")
            or lower_cand.endswith(".tar.gz")
        ):
            continue
        if candidate not in seen:
            seen.add(candidate)
            candidates.append(candidate)
    return candidates


def infer_extension_from_lang_or_code(lang: str, code: str) -> str:
    """Infers the most appropriate file extension based on fence language or code heuristics."""
    lang = lang.lower().strip()
    lang_to_ext = {
        "python": ".py",
        "py": ".py",
        "javascript": ".js",
        "js": ".js",
        "typescript": ".ts",
        "ts": ".ts",
        "html": ".html",
        "css": ".css",
        "json": ".json",
        "sql": ".sql",
        "bash": ".sh",
        "sh": ".sh",
        "shell": ".sh",
        "markdown": ".md",
        "md": ".md",
        "yaml": ".yaml",
        "yml": ".yml",
        "toml": ".toml",
        "rust": ".rs",
        "go": ".go",
        "c": ".c",
        "cpp": ".cpp",
    }
    if lang in lang_to_ext:
        return lang_to_ext[lang]

    # Content-based heuristics
    code_lower = code.lower()
    if "<!doctype html" in code_lower or "<html" in code_lower:
        return ".html"
    if (
        "{" in code
        and "}" in code
        and any(prop in code_lower for prop in ("margin:", "padding:", "color:", "display:", "font-family:"))
    ):
        return ".css"
    if "def " in code or "import " in code or "if __name__ == '__main__':" in code:
        return ".py"
    if (
        "function " in code
        or "const " in code
        or "let " in code
        or "console.log" in code
        or "document." in code
    ):
        return ".js"
    if code.strip().startswith("{") and code.strip().endswith("}"):
        return ".json"

    return ".py"


def parse_all_file_blocks(
    response_text: str, user_task: str, strict: bool = False
) -> list[tuple[str, str]]:
    """Intelligently extracts all file paths and associated code blocks from model response.

    1. Identifies all code fences.
    2. Filters out terminal command execution snippets (e.g. bash blocks with pip/python).
    3. Resolves explicit [FILE: <path>] tags when present.
    4. Fallback parser: When tags are missing or partial, searches preceding text,
       user task prompt, and response body for file candidates.
    5. Maps blocks to distinct target files by extension/syntax heuristics.
    6. Guarantees EVERY code block is saved and never overwrites different files
       with the same code block.
    """
    fence_pattern = re.compile(r"```([a-zA-Z0-9_\-\+\.]*)\s*\n(.*?)```", re.DOTALL)
    raw_blocks: list[ParsedCodeBlock] = []
    last_end = 0

    for idx, match in enumerate(fence_pattern.finditer(response_text)):
        lang = match.group(1).lower().strip()
        code = match.group(2)
        start_pos = match.start()
        end_pos = match.end()
        preceding = response_text[last_end:start_pos]
        last_end = end_pos

        # Check if block is an execution directive block instead of a code file
        if lang in ("execute", "run") or re.match(r"^(?:execute|run):", lang):
            continue

        stripped_code = code.strip()
        # If it's a shell/bash block and purely terminal execution commands
        if lang in ("bash", "sh", "shell", "powershell", "cmd", "terminal", "console", ""):
            if stripped_code.startswith("EXECUTE:") or stripped_code.startswith("[EXECUTE:"):
                continue
            lines = stripped_code.splitlines()
            if len(lines) <= 2 and any(
                lines[0].startswith(p)
                for p in ("python ", "pytest ", "pip ", "npm ", "node ", "./", "uv ")
            ):
                continue

        # Check for explicit [FILE: <path>] in preceding text
        explicit_file = None
        tag_matches = list(
            re.finditer(
                r"\[FILE:\s*['\"`]?([^\s\]'\"`]+)['\"`]?\]",
                preceding,
                re.IGNORECASE,
            )
        )
        if tag_matches:
            explicit_file = tag_matches[-1].group(1).strip().replace("\\", "/").lstrip("./")

        raw_blocks.append(
            ParsedCodeBlock(
                index=idx,
                lang=lang,
                code=code,
                preceding_text=preceding,
                explicit_file=explicit_file,
            )
        )

    if not raw_blocks:
        return []

    # Candidates pool from user task and full response text
    prompt_candidates = extract_candidate_filenames(user_task)
    resp_candidates = extract_candidate_filenames(response_text)

    # Combined candidate pool preserving prompt priority
    all_candidates: list[str] = []
    for c in prompt_candidates + resp_candidates:
        if c not in all_candidates:
            all_candidates.append(c)

    assigned_files: set[str] = set()
    result_files: list[tuple[str, str]] = []

    # First pass: assign blocks with explicit tags
    for block in raw_blocks:
        if block.explicit_file:
            fname = block.explicit_file
            sanitized = sanitize_code_content(block.code)
            result_files.append((fname, sanitized))
            assigned_files.add(fname)

    # Second pass: assign untagged blocks using fallback parser
    # strict=True: never guess filenames; untagged blocks are NOT written.
    unassigned_blocks = [] if strict else [b for b in raw_blocks if not b.explicit_file]

    for block in unassigned_blocks:
        target_name = None
        ext = infer_extension_from_lang_or_code(block.lang, block.code)

        # 1. Inspect preceding text for direct file mentions (e.g. `### app.js`, `File: styles.css`)
        preceding_cands = extract_candidate_filenames(block.preceding_text)
        for cand in preceding_cands:
            if cand not in assigned_files:
                target_name = cand
                break

        # 2. Check unused candidates from prompt/response matching extension
        if not target_name:
            for cand in all_candidates:
                if cand not in assigned_files:
                    if Path(cand).suffix.lower() == ext.lower():
                        target_name = cand
                        break

        # 3. Content heuristics for test vs implementation files
        if not target_name:
            code_lower = block.code.lower()
            is_test = (
                "def test_" in code_lower
                or "import unittest" in code_lower
                or "import pytest" in code_lower
                or "assert " in code_lower
            )
            for cand in all_candidates:
                if cand not in assigned_files:
                    cand_lower = cand.lower()
                    if is_test and ("test" in cand_lower):
                        target_name = cand
                        break
                    elif not is_test and ("test" not in cand_lower) and Path(cand).suffix.lower() == ext.lower():
                        target_name = cand
                        break

        # 4. Default fallback naming based on extension
        if not target_name:
            defaults = {
                ".html": "index.html",
                ".css": "style.css",
                ".js": "app.js",
                ".ts": "index.ts",
                ".py": "main.py",
                ".json": "data.json",
                ".sh": "run.sh",
            }
            base_default = defaults.get(ext, f"module{ext}")
            candidate_default = base_default

            counter = 1
            while candidate_default in assigned_files:
                counter += 1
                stem = Path(base_default).stem
                candidate_default = f"{stem}_{counter}{ext}"

            target_name = candidate_default

        # Prevent duplicate filenames for different blocks
        if target_name in assigned_files:
            stem = Path(target_name).stem
            counter = 1
            alt_name = f"{stem}_{counter}{ext}"
            while alt_name in assigned_files:
                counter += 1
                alt_name = f"{stem}_{counter}{ext}"
            target_name = alt_name

        sanitized = sanitize_code_content(block.code)
        result_files.append((target_name, sanitized))
        assigned_files.add(target_name)

    return result_files


def extract_fallback_filename(user_task: str, response_text: str) -> str | None:
    cands = extract_candidate_filenames(user_task) or extract_candidate_filenames(response_text)
    return cands[0] if cands else None


def extract_best_code_block(
    text: str, target_filename: str = ""
) -> str | None:
    files = parse_all_file_blocks(text, target_filename)
    if not files:
        return None

    if target_filename:
        norm_target = target_filename.replace("\\", "/").lower()
        for fname, code in files:
            if fname.lower() == norm_target or Path(fname).name.lower() == Path(norm_target).name.lower():
                return code

        # Match by extension
        target_ext = Path(target_filename).suffix.lower()
        for fname, code in files:
            if Path(fname).suffix.lower() == target_ext:
                return code

    return files[0][1]


def execute_file_writes(
    response_text: str,
    user_task: str,
    context: ProjectContext,
    snapshots: SnapshotManager,
    palette: dict[str, str],
    agent_core: DoomAgentCore | None = None,
    status_tracker: DoomStatusTracker | None = None,
    store: DoomStore | None = None,
    task_id: str | None = None,
) -> list[str]:
    """Extracts code blocks and writes them only after Agent Core approval (with diff preview)."""
    files_to_write = parse_all_file_blocks(response_text, user_task, strict=True)
    written_files = []

    for filepath_str, code_content in files_to_write:
        filepath_str = filepath_str.strip()

        resolve_fn = getattr(
            context, "resolve_path", lambda p: context.root_path / p
        )
        target_path = resolve_fn(filepath_str)

        diff_text = build_unified_diff(target_path, code_content, filepath_str)
        if agent_core and not agent_core.approve(
            "file_write", filepath_str, palette, diff_text=diff_text
        ):
            console.print(f"[yellow]Decree withheld; write declined for {filepath_str}.[/yellow]")
            continue

        # Snapshot before modifying existing file
        if target_path.exists():
            try:
                snapshots.create_snapshot(filepath_str)
            except Exception:
                pass

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(code_content, encoding="utf-8")
        written_files.append(filepath_str)
        if store and task_id:
            store.add_artifact(task_id, "file", filepath_str, filepath_str)

        p = palette["primary"]
        a = palette["accent"]
        console.print(
            Panel(
                f"[{p}]Decree enacted. File written to disk:[/{p}] [bold"
                f" white]{filepath_str}[/bold white]",
                title=f"[{a}]⚜ FILE CREATED / UPDATED ⚜[/{a}]",
                border_style=p,
                padding=(0, 2),
            )
        )

    if status_tracker and written_files:
        newly = status_tracker.record_files_written(len(written_files))
        for title in newly:
            console.print(f"[{palette['accent']}]⚜ Milestone Unlocked: {title} ⚜[/{palette['accent']}]")

    return written_files


# ==============================================================================
# FLEXIBLE DIRECTIVE PARSING
# ==============================================================================

def extract_execute_commands(response_text: str) -> list[str]:
    """Flexibly parses execution commands across standard, fenced, and plain line styles.

    Matches:
      - [EXECUTE: <cmd>]
      - ```EXECUTE: <cmd>``` or ```execute: <cmd>```
      - ```execute\n<cmd>\n```
      - Standalone lines: EXECUTE: <cmd>
    Deduplicates commands while strictly preserving chronological order.
    """
    commands: list[str] = []
    seen: set[str] = set()

    def add_command(raw_cmd: str) -> None:
        cmd = raw_cmd.strip()
        # Strip outer backticks or matching quotation marks
        if (cmd.startswith("`") and cmd.endswith("`")) or (
            cmd.startswith('"') and cmd.endswith('"')
        ):
            cmd = cmd[1:-1].strip()
        if cmd and cmd not in seen:
            seen.add(cmd)
            commands.append(cmd)

    # 1. Matches ```execute: <cmd>``` or ```EXECUTE: <cmd>```
    for cmd in re.findall(
        r"```+(?:execute|EXECUTE):?\s*([^\n`]+)```+", response_text
    ):
        add_command(cmd)

    # 2. Matches multiline ```execute\n<cmd>\n``` blocks
    for block in re.findall(
        r"```+(?:execute|EXECUTE)\s*\n(.*?)```+", response_text, re.DOTALL
    ):
        for line in block.strip().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                add_command(line)

    # 3. Matches standard square-bracket directive: [EXECUTE: <cmd>]
    for cmd in re.findall(
        r"\[EXECUTE:\s*([^\]\n]+)\]", response_text, re.IGNORECASE
    ):
        add_command(cmd)

    # 4. Matches plain text directive lines outside code fences
    text_without_fences = re.sub(r"```.*?```", "", response_text, flags=re.DOTALL)
    for cmd in re.findall(
        r"(?:^|\n)\s*(?:>\s*)?EXECUTE:\s*([^\n]+)",
        text_without_fences,
        re.IGNORECASE,
    ):
        add_command(cmd)

    return commands


# ==============================================================================
# AUTONOMOUS AGENT LOOP & SELF-CORRECTION
# ==============================================================================

BUILD_VERBS = re.compile(
    r"\b(create|build|make|write|implement|generate|scaffold|fix|refactor|"
    r"debug|install|run|execute|test|add|update|edit|delete|rename|deploy|"
    r"convert|port|patch|open|launch|schedule|remind|notify|clipboard)\b",
    re.IGNORECASE,
)
FILE_TOKEN = re.compile(
    r"[\w\-/\\]+\.(py|js|ts|html|css|json|md|sh|bat|java|c|cpp|go|rs|sql|toml|yaml|yml)\b",
    re.IGNORECASE,
)


QUESTION_START = re.compile(
    r"^\s*(what|why|how|who|when|where|which|explain|describe|tell|show me|"
    r"is|are|can|could|do|does|did|should|hi|hello|hey|yo|sup|thanks|thank)\b",
    re.IGNORECASE,
)
EXPLICIT_ACTION_REQUEST = re.compile(
    r"\b(create|build|scaffold|write|implement|generate|refactor|patch|deploy)\s+"
    r"(a|an|the|this|my|me|new|full)\b|\b(fix|debug|edit|update|delete|rename)\s+"
    r"[\w\-/\\.]+|\b(open|launch|remind|schedule|notify)\b|\b(cpu|ram|memory|disk|system|processes)\b",
    re.IGNORECASE,
)


def is_build_request(text: str) -> bool:
    """Heuristic: does this message ask DOOM to build/modify/run something?

    Questions and greetings stay in fast conversational mode unless they contain
    an explicit file target or imperative build/fix/command action.
    """
    if FILE_TOKEN.search(text):
        return True
    if EXPLICIT_ACTION_REQUEST.search(text) and not re.match(r"^\s*(what is|explain|why does)\b", text, re.IGNORECASE):
        return True
    if QUESTION_START.search(text):
        return False
    return bool(BUILD_VERBS.search(text))


def _compact_chat_history(messages: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    """Keeps recent conversational turns compact so casual chat prefill stays instant."""
    recent = [m for m in messages if m.get("role") != "system"][-limit:]
    trimmed = []
    for m in recent:
        content = str(m.get("content", ""))
        if len(content) > 500:
            content = content[:500] + "\n...[truncated]"
        trimmed.append({"role": m.get("role", "user"), "content": content})
    return trimmed


def run_chat_turn(
    user_input: str,
    messages: list[dict[str, Any]],
    ollama_client: OllamaClient,
    palette: dict[str, str],
    agent_core: DoomAgentCore | None = None,
    status_tracker: DoomStatusTracker | None = None,
    memory_summary: str = "",
) -> str:
    """Fast conversational turn: warm model, lean context, zero tool overhead."""
    if agent_core:
        agent_core.select_model(user_input, sticky_for_chat=True)
    if status_tracker:
        status_tracker.set_state("reasoning")

    history = _compact_chat_history(messages, limit=6)
    system_prompt = (
        f"{CHAT_SYSTEM_PROMPT}\n\nPERSONAL USER MEMORY:\n{memory_summary}"
        if memory_summary
        else CHAT_SYSTEM_PROMPT
    )
    chat_msgs = (
        [{"role": "system", "content": system_prompt}]
        + history
        + [{"role": "user", "content": user_input}]
    )
    p = palette["primary"]
    console.print(f"[{p}]DOOM:[/{p}] ", end="")
    collected: list[str] = []
    for chunk in ollama_client.stream_chat(
        chat_msgs, num_ctx=2048, keep_alive="10m", disable_thinking=True
    ):
        sys.stdout.write(chunk)
        sys.stdout.flush()
        collected.append(chunk)
    sys.stdout.write("\n")
    sys.stdout.flush()
    reply = "".join(collected)
    messages.append({"role": "user", "content": user_input})
    messages.append({"role": "assistant", "content": reply})
    if status_tracker:
        status_tracker.set_state("idle")
    return reply


def run_btw_turn(
    question: str,
    messages: list[dict[str, Any]],
    ollama_client: OllamaClient,
    palette: dict[str, str],
    agent_core: DoomAgentCore | None = None,
) -> str:
    """Side question answered without mutating main conversation history or files."""
    if agent_core:
        agent_core.select_model(question, sticky_for_chat=True)
    history = _compact_chat_history(messages, limit=4)
    side_msgs = (
        [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
        + history
        + [{"role": "user", "content": question}]
    )
    p = palette["primary"]
    console.print(f"[{p}]DOOM (Side Query):[/{p}] ", end="")
    collected: list[str] = []
    for chunk in ollama_client.stream_chat(
        side_msgs, num_ctx=2048, keep_alive="10m", disable_thinking=True
    ):
        sys.stdout.write(chunk)
        sys.stdout.flush()
        collected.append(chunk)
    sys.stdout.write("\n")
    sys.stdout.flush()
    return "".join(collected)


def _dispatch_native_tool(
    tool_name: str,
    args: dict[str, Any],
    toolkit: DoomToolkit,
    mcp: MCPManager | None,
    agent_core: DoomAgentCore | None,
    palette: dict[str, str],
    status_tracker: DoomStatusTracker | None = None,
    store: DoomStore | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
    plugin_hooks: list[Any] | None = None,
) -> str:
    """Executes a single native or MCP tool call with approval, diff preview, and logging."""
    target = str(
        args.get("path") or args.get("command") or args.get("query") or tool_name
    )
    diff_text: str | None = None
    if tool_name == "write_file" and args.get("path"):
        diff_text = build_unified_diff(
            toolkit.root / str(args["path"]),
            str(args.get("content", "")),
            str(args["path"]),
        )
    elif tool_name == "edit_file" and args.get("path"):
        p = toolkit.root / str(args["path"])
        old_s = str(args.get("old_string", ""))
        new_s = str(args.get("new_string", ""))
        if p.is_file() and old_s:
            cur = p.read_text(encoding="utf-8", errors="replace")
            if cur.count(old_s) == 1:
                diff_text = build_unified_diff(
                    p, cur.replace(old_s, new_s, 1), str(args["path"])
                )

    requires_prompt = (tool_name in NEEDS_APPROVAL) or tool_name.startswith("mcp__")
    if agent_core:
        policy = agent_core.resolve_policy(tool_name)
        if policy == "deny" or (
            (requires_prompt or policy == "ask")
            and not agent_core.approve(tool_name, target, palette, diff_text=diff_text)
        ):
            return "The user declined this action."

    label = TOOL_LABELS.get(tool_name, tool_name)
    console.print(f"[dim cyan]  ⚡ {label}:[/dim cyan] [bold white]{target}[/bold white]")

    if tool_name.startswith("mcp__") and mcp:
        real_name = tool_name[5:]
        res = mcp.call_tool(real_name, args)
    else:
        res = toolkit.execute(tool_name, args)

    if status_tracker:
        status_tracker.record_tool_call()
    if store and run_id:
        store.add_activity(
            run_id,
            tool_name,
            f"{label}: {target}",
            res[:1000],
            "error" if res.startswith("Error") else "success",
        )
        if task_id and tool_name in {"write_file", "edit_file"} and not res.startswith("Error"):
            store.add_artifact(task_id, "file", target, target)
    if plugin_hooks:
        emit_plugin_event(plugin_hooks, "tool_after", name=tool_name, args=args, result=res)

    preview = res.splitlines()[:6]
    if preview:
        console.print(f"[dim]{chr(10).join(preview)}[/dim]")
    return res


def run_autonomous_loop(
    user_task: str,
    messages: list[dict[str, Any]],
    ollama_client: OllamaClient,
    runner: CommandRunner,
    context: ProjectContext,
    snapshots: SnapshotManager,
    token_mgr: TokenContextManager,
    palette: dict[str, str],
    max_turns: int = 5,
    agent_core: DoomAgentCore | None = None,
    status_tracker: DoomStatusTracker | None = None,
    toolkit: DoomToolkit | None = None,
    mcp: MCPManager | None = None,
    store: DoomStore | None = None,
    task_id: str | None = None,
    plugin_hooks: list[Any] | None = None,
) -> str:
    """Executes the autonomous loop with native tool calling, directive fallback, and self-repair."""
    if agent_core:
        selected = agent_core.select_model(user_task)
        if selected:
            console.print(f"[dim green]Agent Core selected model: {selected}[/dim green]")
            if hasattr(ollama_client, "get_context_length") and hasattr(token_mgr, "set_limits"):
                token_mgr.set_limits(ollama_client.get_context_length(selected))

    if status_tracker:
        status_tracker.set_state("reasoning")

    run_id = store.start_run(task_id, ollama_client.model_name) if (store and task_id) else None
    if plugin_hooks:
        emit_plugin_event(plugin_hooks, "turn_start", task=user_task)

    # Prepend dynamic workspace context awareness
    tree_context = get_workspace_tree_summary(context, max_files=20)
    initial_user_prompt = f"{tree_context}\n\n[USER DECREE]:\n{user_task}"
    messages.append({"role": "user", "content": initial_user_prompt})

    last_response = ""
    turn = 0
    seen_directive_states: set[tuple[str, tuple[str, ...]]] = set()
    seen_tool_sigs: set[tuple[str, str]] = set()
    had_prior_error = False

    # Attempt native function-calling rounds first when toolkit is active
    use_tools = bool(toolkit) and hasattr(ollama_client, "chat_with_tools")
    if use_tools:
        mcp_tools = mcp.get_all_tools() if mcp else []
        schemas = DoomToolkit.get_schemas(mcp_tools)
        for _round in range(max_turns):
            messages = token_mgr.compact_history(messages, ollama_client)
            resp = ollama_client.chat_with_tools(messages, schemas)
            if resp.get("error"):
                break  # Fall back to streaming directive loop
            tool_calls = resp.get("tool_calls") or []
            content = resp.get("content") or ""
            if not tool_calls:
                if content:
                    p = palette["primary"]
                    console.print(f"[{p}]DOOM:[/{p}] ", end="")
                    console.print(content, markup=False, highlight=False)
                    last_response = content
                    messages.append({"role": "assistant", "content": content})
                    execute_file_writes(
                        content, user_task, context, snapshots, palette,
                        agent_core, status_tracker, store, task_id,
                    )
                    cmds = extract_execute_commands(content)
                    if not cmds:
                        if status_tracker:
                            status_tracker.set_state("victorious")
                        if store and run_id and task_id:
                            store.finish_run(run_id, task_id, "ready")
                        return last_response
                break

            sigs = {
                (tc["name"], json.dumps(tc["arguments"], sort_keys=True))
                for tc in tool_calls
            }
            if sigs.issubset(seen_tool_sigs):
                console.print(
                    "[bold yellow]Loop guard triggered: model repeated identical tool calls. Stopping.[/bold yellow]"
                )
                if status_tracker:
                    status_tracker.set_state("error")
                if store and run_id and task_id:
                    store.finish_run(run_id, task_id, "blocked", "Repeated tool calls")
                return content or last_response
            seen_tool_sigs.update(sigs)

            messages.append({
                "role": "assistant",
                "content": content,
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in tool_calls
                ],
            })
            if status_tracker:
                status_tracker.set_state("coding")
            for tc in tool_calls:
                tool_out = _dispatch_native_tool(
                    tc["name"],
                    tc["arguments"],
                    toolkit,
                    mcp,
                    agent_core,
                    palette,
                    status_tracker,
                    store,
                    run_id,
                    task_id,
                    plugin_hooks,
                )
                messages.append({
                    "role": "tool",
                    "name": tc["name"],
                    "tool_call_id": tc["id"],
                    "content": tool_out,
                })
        else:
            if status_tracker:
                status_tracker.set_state("victorious")
            if store and run_id and task_id:
                store.finish_run(run_id, task_id, "ready")
            return last_response

    while turn < max_turns:
        turn += 1
        messages = token_mgr.compact_history(messages, ollama_client)

        p = palette["primary"]
        console.print(f"[{p}]DOOM (Agent Step {turn}/{max_turns}):[/{p}] ", end="")
        collected = []
        for chunk in ollama_client.stream_chat(messages):
            console.print(chunk, end="", markup=False, highlight=False)
            collected.append(chunk)
        console.print()

        last_response = "".join(collected)
        messages.append({"role": "assistant", "content": last_response})

        if status_tracker:
            status_tracker.set_state("coding")

        # Enact file writes
        execute_file_writes(
            last_response,
            user_task,
            context,
            snapshots,
            palette,
            agent_core,
            status_tracker,
            store,
            task_id,
        )

        # Parse execution commands
        commands = extract_execute_commands(last_response)

        state_sig = (last_response.strip(), tuple(commands))
        if state_sig in seen_directive_states and commands:
            console.print(
                "[bold yellow]Loop guard triggered: model repeated the exact same response and commands.[/bold yellow]"
            )
            break
        seen_directive_states.add(state_sig)

        if not commands:
            break

        has_error = False
        command_feedbacks = []
        if status_tracker:
            status_tracker.set_state("executing")

        for cmd in commands:
            is_safe, reason = runner.is_safe(cmd)
            if not is_safe:
                console.print(
                    f"[bold red]Command Blocked for safety:[/bold red] {reason}"
                )
                command_feedbacks.append(f"Command '{cmd}' was blocked: {reason}")
                has_error = True
                continue

            if agent_core and not agent_core.approve("shell", cmd, palette):
                command_feedbacks.append(
                    f"Command `{cmd}` was declined by Agent Core approval policy."
                )
                has_error = True
                continue

            console.print(
                f"[dim yellow]Executing approved decree:[/dim yellow] [bold"
                f" white]{cmd}[/bold white]"
            )
            result = runner.execute(cmd)

            stdout = str(
                result.get("stdout", "")
                if isinstance(result, dict)
                else getattr(result, "stdout", "")
            ).strip()
            stderr = str(
                result.get("stderr", "")
                if isinstance(result, dict)
                else getattr(result, "stderr", "")
            ).strip()
            returncode = int(
                result.get("returncode", 0)
                if isinstance(result, dict)
                else getattr(result, "returncode", 0)
            )

            if stdout:
                console.print(
                    Panel(stdout, title=f"Output: {cmd}", border_style=p)
                )
            if stderr:
                console.print(
                    Panel(stderr, title=f"Error: {cmd}", border_style="red")
                )

            cmd_failed = (returncode != 0) or bool(stderr)
            if cmd_failed:
                has_error = True
                had_prior_error = True

            if status_tracker:
                status_tracker.record_command(not cmd_failed)
            if store and run_id:
                store.add_activity(
                    run_id,
                    "shell",
                    f"Run: {cmd}",
                    (stdout + "\n" + stderr).strip()[:1000],
                    "error" if cmd_failed else "success",
                )

            command_feedbacks.append(
                f"Command `{cmd}` completed with exit code {returncode}.\n"
                f"STDOUT:\n{stdout if stdout else '[No stdout output]'}\n"
                f"STDERR / TRACEBACK:\n{stderr if stderr else '[No stderr output]'}"
            )

        if not has_error:
            if had_prior_error and status_tracker:
                for title in status_tracker.record_self_heal():
                    console.print(
                        f"[{palette['accent']}]⚜ Milestone Unlocked: {title} ⚜[/{palette['accent']}]"
                    )
            if status_tracker:
                status_tracker.set_state("victorious")
            console.print(
                f"[{palette['accent']}]⚜ Execution completed flawlessly. Sovereign decree enacted. ⚜[/{palette['accent']}]"
            )
            break

        if status_tracker:
            status_tracker.set_state("error")

        if turn >= max_turns:
            console.print(
                f"[bold red]Max turns ({max_turns}) reached. Concluding self-correction loop.[/bold red]"
            )
            break

        updated_tree = get_workspace_tree_summary(context, max_files=20)
        repair_prompt = (
            f"{updated_tree}\n\n"
            "[LATVERIAN RUNTIME ALERT - CRITICAL EXECUTION FAILURE DETECTED]:\n"
            "The execution encountered an error / traceback. Analyze the failure and repair the code:\n\n"
            + "\n\n".join(command_feedbacks)
            + "\n\n"
            "AUTONOMOUS REPAIR PROTOCOLS:\n"
            "1. Diagnose the root cause directly from the traceback, exit code, and line numbers.\n"
            "2. Emit the complete corrected file(s) with [FILE: <path>]```<language> ... ```\n"
            "3. Issue [EXECUTE: <cmd>] to verify that the fix resolves the issue completely.\n"
            "4. NEVER use subprocess inside your Python scripts to execute themselves."
        )
        messages.append({"role": "user", "content": repair_prompt})

    if store and run_id and task_id:
        store.finish_run(run_id, task_id, "ready")
    if plugin_hooks:
        emit_plugin_event(plugin_hooks, "turn_end", task=user_task, response=last_response)
    return last_response


# ==============================================================================
# INTERACTIVE REPL DRIVER
# ==============================================================================

def main(
    palette_choice: str = "latveria",
    web_mode: bool = False,
    web_port: int = 8765,
    exec_task: str | None = None,
    yolo_mode: bool = False,
    voice_mode: bool = False,
) -> None:
    if palette_choice == "random":
        current_palette_name = random.choice(list(DOOM_PALETTES.keys()))
    elif palette_choice in DOOM_PALETTES:
        current_palette_name = palette_choice
    else:
        current_palette_name = "latveria"

    if not exec_task:
        set_terminal_window_color(current_palette_name)
    palette = DOOM_PALETTES[current_palette_name]

    # Workspace root is dynamically initialized to current working directory
    workspace_root = Path.cwd().resolve()
    # Script origin directory for internal assets, storage, and MCP servers
    origin_dir = Path(__file__).resolve().parent

    context = ProjectContext(workspace_root)
    runner = CommandRunner(workspace_root)
    bg_manager = BackgroundManager(runner)
    snapshots = SnapshotManager(workspace_root)
    storage = SessionStorage(origin_dir)
    store = DoomStore(origin_dir)
    memory = DoomMemory(origin_dir)
    voice = VoiceEngine()
    ollama_client = OllamaClient()
    agent_core = DoomAgentCore(workspace_root, ollama_client)
    if yolo_mode:
        agent_core.yolo = True
    status_tracker = DoomStatusTracker(origin_dir)

    # Load skills, custom markdown slash commands, and Python plugin hooks
    skills = load_skills(workspace_root, origin_dir)
    custom_commands = load_markdown_commands(workspace_root, origin_dir)
    plugins = load_plugins(workspace_root, origin_dir)
    plugin_hooks = load_plugin_hooks(workspace_root, origin_dir)

    # Load MCP servers from repo origin, with fallback to workspace config if present
    mcp = MCPManager(origin_dir)
    mcp.load_servers()
    if workspace_root != origin_dir and (workspace_root / ".doom" / "mcp_servers.json").exists():
        ws_mcp = MCPManager(workspace_root)
        ws_mcp.load_servers()
        mcp.sessions.update(ws_mcp.sessions)

    token_mgr = TokenContextManager()

    toolkit = DoomToolkit(
        workspace_root,
        runner,
        snapshots,
        bg_manager,
        memory=memory,
        ollama_client=ollama_client,
    )

    # Ensure Ollama daemon is reachable and calibrate dynamic context budget
    ok_ollama, ollama_msg = ollama_client.ensure_running(wait_seconds=3.0)
    if ok_ollama:
        token_mgr.set_limits(ollama_client.get_context_length())

    def rebind_workspace(new_path: Path) -> None:
        nonlocal workspace_root, context, skills, custom_commands, plugins, plugin_hooks, active_task
        workspace_root = new_path.resolve()
        os.chdir(workspace_root)
        context = ProjectContext(workspace_root)
        runner.set_working_dir(workspace_root)
        snapshots = SnapshotManager(workspace_root)
        agent_core.set_workspace(workspace_root)
        toolkit.set_workspace(workspace_root, runner, snapshots)
        skills = load_skills(workspace_root, origin_dir)
        custom_commands = load_markdown_commands(workspace_root, origin_dir)
        plugins = load_plugins(workspace_root, origin_dir)
        plugin_hooks = load_plugin_hooks(workspace_root, origin_dir)
        active_task = store.create_task(
            workspace_root, f"Session: {workspace_root.name}", ollama_client.model_name
        )

    active_task = store.create_task(
        workspace_root, f"Session: {workspace_root.name}", ollama_client.model_name
    )

    # Headless one-shot execution mode
    if exec_task:
        task_str = exec_task.strip()
        if task_str.startswith("!"):
            res = runner.execute(task_str[1:].strip())
            if res.get("stdout"):
                print(res["stdout"])
            if res.get("stderr"):
                print(res["stderr"], file=sys.stderr)
            exit_code = 0 if res.get("returncode", 0) == 0 else 1
        else:
            handled_intent, intent_reply, _ = match_and_execute_intent(
                task_str,
                workspace_root,
                memory=memory,
                ollama_client=ollama_client,
                agent_core=agent_core,
                palette=palette,
                bg_manager=bg_manager,
                voice_engine=voice,
            )
            if handled_intent:
                print(intent_reply)
                if voice_mode:
                    voice.speak(intent_reply, block=True)
                exit_code = 0
            else:
                skills_summary = "\n".join(
                    f"- {s.name}: {s.instructions.splitlines()[0][:120]}" for s in skills
                )
                msgs = get_initial_messages(
                    "default",
                    skills_summary,
                    memory_summary=memory.prompt_summary(),
                )
                prompt_text = task_str
                if task_str.startswith("/"):
                    key = task_str.split()[0].lstrip("/").lower()
                    extra = task_str[len(key) + 1:].strip()
                    if key in custom_commands:
                        prompt_text = (
                            f"{custom_commands[key]}\n\n{extra}".strip()
                            if extra
                            else custom_commands[key]
                        )
                run_autonomous_loop(
                    user_task=prompt_text,
                    messages=msgs,
                    ollama_client=ollama_client,
                    runner=runner,
                    context=context,
                    snapshots=snapshots,
                    token_mgr=token_mgr,
                    palette=palette,
                    agent_core=agent_core,
                    status_tracker=status_tracker,
                    toolkit=toolkit,
                    mcp=mcp,
                    store=store,
                    task_id=active_task["id"],
                    plugin_hooks=plugin_hooks,
                )
                exit_code = 0
        bg_manager.stop_all()
        mcp.shutdown()
        store.close()
        if exit_code != 0:
            sys.exit(exit_code)
        return

    if web_mode:
        web_ctx = DoomWebContext(
            store,
            ollama_client,
            agent_core,
            toolkit,
            status_tracker,
        )
        console.print(
            f"[{palette['accent']}]⚜ Launching DOOM Web Console at http://127.0.0.1:{web_port} (Ctrl+C to stop) ⚜[/{palette['accent']}]"
        )
        start_web_server(
            web_ctx,
            host="127.0.0.1",
            port=web_port,
            open_browser=True,
            block=True,
        )
        bg_manager.stop_all()
        mcp.shutdown()
        store.close()
        return

    current_theme = "monokai"
    active_subagent = "default"
    speak_replies = bool(voice_mode)
    skills_summary = "\n".join(f"- {s.name}: {s.instructions.splitlines()[0][:120]}" for s in skills)
    messages = get_initial_messages(
        active_subagent,
        skills_summary,
        memory_summary=memory.prompt_summary(),
    )
    last_assistant_response = ""
    input_history: list[str] = []

    def _maybe_speak(text: str) -> None:
        if speak_replies and text:
            voice.speak(text, block=False)

    def _handle_natural_turn(raw_text: str) -> None:
        nonlocal last_assistant_response, speak_replies
        normalized_query = re.sub(r"[^\w\s]", "", raw_text.strip().lower())
        who_triggers = {
            "who are you",
            "who are u",
            "who r u",
            "who is doom",
            "who are you doom",
            "tell me who you are",
        }
        if normalized_query in who_triggers:
            p = palette["primary"]
            m = palette["metal"]
            a = palette["accent"]
            console.print(
                Panel(
                    f"[{m}]{DOOM_EASTER_EGG_SPEECH}[/{m}]",
                    title=f"[{a}]⚜ THE MONARCH OF LATVERIA ⚜[/{a}]",
                    border_style=p,
                    padding=(1, 2),
                )
            )
            messages.append({"role": "user", "content": raw_text})
            messages.append({"role": "assistant", "content": DOOM_EASTER_EGG_SPEECH})
            last_assistant_response = DOOM_EASTER_EGG_SPEECH
            _maybe_speak(DOOM_EASTER_EGG_SPEECH)
            return

        handled_intent, intent_reply, toggle_voice = match_and_execute_intent(
            raw_text,
            workspace_root,
            memory=memory,
            ollama_client=ollama_client,
            agent_core=agent_core,
            palette=palette,
            bg_manager=bg_manager,
            voice_engine=voice,
        )
        if handled_intent:
            if toggle_voice is not None:
                speak_replies = toggle_voice
                if not toggle_voice:
                    voice.stop()
            p = palette["primary"]
            a = palette["accent"]
            console.print(
                Panel(
                    intent_reply,
                    title=f"[{a}]⚜ DOOM JARVIS ⚜[/{a}]",
                    border_style=p,
                    padding=(0, 1),
                )
            )
            store.add_message(active_task["id"], "user", raw_text)
            store.add_message(active_task["id"], "assistant", intent_reply, "jarvis-router")
            messages.append({"role": "user", "content": raw_text})
            messages.append({"role": "assistant", "content": intent_reply})
            last_assistant_response = intent_reply
            _maybe_speak(intent_reply)
            return

        turn_start = len(messages)
        store.add_message(active_task["id"], "user", raw_text)
        try:
            if is_build_request(raw_text):
                last_assistant_response = run_autonomous_loop(
                    user_task=raw_text,
                    messages=messages,
                    ollama_client=ollama_client,
                    runner=runner,
                    context=context,
                    snapshots=snapshots,
                    token_mgr=token_mgr,
                    palette=palette,
                    agent_core=agent_core,
                    status_tracker=status_tracker,
                    toolkit=toolkit,
                    mcp=mcp,
                    store=store,
                    task_id=active_task["id"],
                    plugin_hooks=plugin_hooks,
                )
            else:
                last_assistant_response = run_chat_turn(
                    raw_text,
                    messages,
                    ollama_client,
                    palette,
                    agent_core=agent_core,
                    status_tracker=status_tracker,
                    memory_summary=memory.prompt_summary(),
                )
            store.add_message(
                active_task["id"],
                "assistant",
                last_assistant_response,
                ollama_client.model_name,
            )
            _maybe_speak(last_assistant_response)
        except KeyboardInterrupt:
            del messages[turn_start:]
            status_tracker.set_state("idle")
            console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

    console.clear()
    initial_stats = token_mgr.get_usage_stats(messages)
    print_banner(
        ollama_client.model_name, active_subagent, palette, initial_stats
    )
    console.print(f"  {status_tracker.badge_markup(palette)}  [dim]|  Workspace: {workspace_root}[/dim]")
    if speak_replies:
        console.print(f"  [{palette['accent']}]Voice output: ON[/{palette['accent']}]  [dim](/speak off to mute, /voice talk for mic loop)[/dim]")
        _maybe_speak("DOOM awakens. At your command.")
    if not ok_ollama:
        console.print(f"[yellow]  Notice: {ollama_msg}[/yellow]")

    while True:
        prompt_tag = palette["prompt"]
        try:
            user_input = read_user_prompt(
                f"\n[{prompt_tag}]doom[/{prompt_tag}][yellow]@[/yellow][{prompt_tag}]latveria[/{prompt_tag}]:[bold"
                f" white]~[/bold white][{prompt_tag}]#[/{prompt_tag}] ",
                console,
                history=input_history,
            ).strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Doom withdraws. Session terminated.[/dim]")
            break

        if not user_input:
            continue

        if user_input.lower() == "/paste":
            try:
                user_input = read_multiline_block(console, palette)
            except KeyboardInterrupt:
                console.print("\n[dim]Paste canceled.[/dim]")
                continue
            if not user_input:
                continue

        if not input_history or input_history[-1] != user_input:
            input_history.append(user_input)

        # Fast shell shorthand: !<cmd>
        if user_input.startswith("!"):
            command_str = user_input[1:].strip()
            if not command_str:
                continue
            is_safe, reason = runner.is_safe(command_str)
            if not is_safe:
                console.print(f"[bold red]Command Blocked:[/bold red] {reason}")
                continue
            if not agent_core.approve("shell", command_str, palette):
                console.print("[dim]Command execution canceled.[/dim]")
                continue
            res = runner.execute(command_str)
            if res.get("stdout"):
                console.print(Panel(res["stdout"], title="stdout", border_style=palette["primary"]))
            if res.get("stderr"):
                console.print(Panel(res["stderr"], title="stderr", border_style="red"))
            console.print(f"[dim]Exited with code {res.get('returncode', 0)}[/dim]")
            continue

        if user_input.startswith("/"):
            parts = user_input.split(maxsplit=3)
            cmd = parts[0].lower()
            arg1 = parts[1] if len(parts) > 1 else ""
            arg2 = parts[2] if len(parts) > 2 else ""
            arg3 = parts[3] if len(parts) > 3 else ""

            if cmd in ("/exit", "/quit"):
                console.print("[dim]Doom withdraws.[/dim]")
                break

            elif cmd == "/help":
                display_help()

            elif cmd == "/context":
                stats = token_mgr.get_usage_stats(messages)
                pct = stats.get("percent", 0.0)
                bar_len = 30
                filled = int(bar_len * (pct / 100))
                bar = "█" * filled + "░" * (bar_len - filled)
                bar_color = "green" if pct < 60 else "yellow" if pct < 85 else "red"

                if arg1 == "compact":
                    console.print(
                        f"[{palette['primary']}]Compacting conversational"
                        f" memory...[/{palette['primary']}]"
                    )
                    messages = token_mgr.compact_history(messages, ollama_client)
                    new_stats = token_mgr.get_usage_stats(messages)
                    console.print(
                        f"[green]Context compressed from {stats['used']} to"
                        f" {new_stats['used']} tokens.[/green]"
                    )
                else:
                    table = Table(
                        title="Latverian Context Status",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("Metric", style="bold yellow")
                    table.add_column("Value", style="white")
                    table.add_row("Used Tokens (est.)", str(stats.get("used", 0)))
                    table.add_row("Max Window", str(stats.get("max", 4096)))
                    table.add_row(
                        "Utilization", f"[{bar_color}]{bar}[/{bar_color}] {pct}%"
                    )
                    table.add_row("Remaining", str(stats.get("remaining", 0)))
                    table.add_row("Total Turns", str(len(messages)))
                    console.print(table)
                    console.print(
                        "[dim]Run `/context compact` to force memory compaction.[/dim]"
                    )

            elif cmd == "/palette":
                if arg1 == "list":
                    table = Table(
                        title="Latverian Palettes",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("Palette", style="bold yellow")
                    table.add_column("Terminal Window Style", style="white")
                    descriptions = {
                        "latveria": (
                            "Dark emerald-forest window background + Titanium silver text"
                            " (Default)"
                        ),
                        "monarch": (
                            "Dark obsidian-gold window background + Sovereign gold text"
                        ),
                        "titanium": "Deep graphite window background + Icy white text",
                        "arcane": (
                            "Dark arcane violet window background + Mystic violet text"
                        ),
                        "crimson": (
                            "Deep blood-iron window background + War gold text"
                        ),
                    }
                    for name, desc in descriptions.items():
                        table.add_row(name, desc)
                    console.print(table)
                elif arg1 == "set" and arg2:
                    if arg2 in DOOM_PALETTES:
                        current_palette_name = arg2
                        set_terminal_window_color(current_palette_name)
                        palette = DOOM_PALETTES[current_palette_name]
                        console.clear()
                        current_stats = token_mgr.get_usage_stats(messages)
                        print_banner(
                            ollama_client.model_name,
                            active_subagent,
                            palette,
                            current_stats,
                        )
                        console.print(
                            f"[{palette['primary']}]Terminal colors reconfigured to"
                            f" {current_palette_name.upper()}.[/{palette['primary']}]"
                        )
                    else:
                        console.print(
                            f"[red]Unknown palette: {arg2}. Use `/palette list`.[/red]"
                        )
                else:
                    console.print(f"[dim]Active palette: {current_palette_name}[/dim]")
                    console.print("[dim]Usage: /palette list | /palette set <name>[/dim]")

            elif cmd == "/clear":
                messages = get_initial_messages(active_subagent)
                last_assistant_response = ""
                console.clear()
                current_stats = token_mgr.get_usage_stats(messages)
                print_banner(
                    ollama_client.model_name, active_subagent, palette, current_stats
                )
                console.print(
                    f"[{palette['primary']}]Memory buffer purged. Screen"
                    f" wiped.[/{palette['primary']}]"
                )

            elif cmd == "/files":
                get_files_fn = getattr(
                    context,
                    "get_project_files",
                    getattr(context, "list_files", None),
                )
                files = get_files_fn() if get_files_fn else []
                if not files:
                    console.print("[yellow]No files found in workspace.[/yellow]")
                else:
                    table = Table(
                        title="Workspace Archives",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("File Path", style=palette["primary"])
                    for file_path in files:
                        table.add_row(str(file_path))
                    console.print(table)

            elif cmd == "/read":
                if not arg1:
                    console.print("[red]Usage: /read <filepath>[/red]")
                    continue
                ok, content = safe_read_file(context, arg1)
                if not ok:
                    console.print(f"[red]{content}[/red]")
                else:
                    syntax = Syntax(
                        content,
                        Path(arg1).suffix.lstrip(".") or "text",
                        theme=current_theme,
                        line_numbers=True,
                    )
                    console.print(
                        Panel(
                            syntax,
                            title=f"⚜ {arg1} ⚜",
                            border_style=palette["primary"],
                        )
                    )

            elif cmd == "/add":
                if not arg1:
                    console.print("[red]Usage: /add <filepath>[/red]")
                    continue
                ok, content = safe_read_file(context, arg1)
                if not ok:
                    console.print(f"[red]{content}[/red]")
                else:
                    messages.append({
                        "role": "user",
                        "content": (
                            f"Here is the content of `{arg1}`:\n\n```{Path(arg1).suffix.lstrip('.')}\n{content}\n```"
                        ),
                    })
                    console.print(f"[green]Added `{arg1}` to context.[/green]")

            elif cmd == "/save":
                if not arg1:
                    console.print("[red]Usage: /save <filepath>[/red]")
                    continue
                code = extract_best_code_block(last_assistant_response, arg1)
                if not code:
                    console.print(
                        "[red]No code block found in the last assistant response.[/red]"
                    )
                    continue

                resolve_fn = getattr(
                    context, "resolve_path", lambda p: context.root_path / p
                )
                target_path = resolve_fn(arg1)
                if target_path.exists():
                    try:
                        snapshots.create_snapshot(arg1)
                    except Exception:
                        pass
                    confirm = Confirm.ask(
                        f"[yellow]Overwrite existing file `{arg1}`?[/yellow]"
                    )
                    if not confirm:
                        console.print("[dim]Save canceled.[/dim]")
                        continue

                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(code, encoding="utf-8")
                console.print(
                    f"[{palette['primary']}]Saved code block to"
                    f" `{arg1}`.[/{palette['primary']}]"
                )

            elif cmd == "/undo":
                if not arg1:
                    console.print("[red]Usage: /undo <filepath> | /undo workspace[/red]")
                    continue
                if arg1.lower() == "workspace":
                    ok, msg = snapshots.restore_latest_workspace_snapshot()
                    console.print(f"[{'green' if ok else 'red'}]{msg}[/{'green' if ok else 'red'}]")
                    continue
                restore_fn = getattr(
                    snapshots,
                    "restore_latest_snapshot",
                    getattr(snapshots, "restore_latest", None),
                )
                if restore_fn:
                    res = restore_fn(arg1)
                    success = res[0] if isinstance(res, tuple) else bool(res)
                    if success:
                        console.print(
                            f"[green]Restored `{arg1}` from latest snapshot.[/green]"
                        )
                    else:
                        msg = res[1] if isinstance(res, tuple) else "Failed to restore snapshot"
                        console.print(f"[red]{msg}[/red]")
                else:
                    console.print("[red]Snapshot restoration engine unavailable.[/red]")

            elif cmd == "/snapshots":
                if arg1.lower() == "workspace":
                    ws_snaps = snapshots.list_workspace_snapshots()
                    if not ws_snaps:
                        console.print("[yellow]No workspace snapshots found.[/yellow]")
                    else:
                        table = Table(
                            title="Workspace Snapshots",
                            border_style=palette["primary"],
                            header_style="bold yellow",
                        )
                        table.add_column("Snapshot ID", style=palette["primary"])
                        table.add_column("Timestamp", style="yellow")
                        table.add_column("Path", style="dim white")
                        for s in ws_snaps:
                            table.add_row(s["id"], s["timestamp"], s["path"])
                        console.print(table)
                    continue
                all_snapshots = snapshots.list_snapshots(arg1 if arg1 else "")
                if not all_snapshots:
                    console.print("[yellow]No snapshots found.[/yellow]")
                else:
                    table = Table(
                        title="Latverian Snapshots",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("Target File", style=palette["primary"])
                    table.add_column("Timestamp", style="yellow")
                    table.add_column("Backup Path", style="dim white")
                    for snap in all_snapshots:
                        orig = snap.get("original") or snap.get("target_file", "unknown")
                        ts = snap.get("timestamp", "unknown")
                        bp = snap.get("backup_path") or snap.get("backup_name", "")
                        table.add_row(orig, ts, bp)
                    console.print(table)
                if arg1.lower() == "create":
                    ok, msg = snapshots.create_workspace_snapshot()
                    console.print(f"[{'green' if ok else 'red'}]{msg}[/{'green' if ok else 'red'}]")

            elif cmd == "/run":
                command_str = user_input[4:].strip()
                if not command_str:
                    console.print("[red]Usage: /run <command>[/red]")
                    continue

                is_safe, reason = runner.is_safe(command_str)
                if not is_safe:
                    console.print(f"[bold red]Command Blocked:[/bold red] {reason}")
                    continue

                if not Confirm.ask(f"[yellow]Execute decree: `{command_str}`?[/yellow]"):
                    console.print("[dim]Command execution canceled.[/dim]")
                    continue

                result = runner.execute(command_str)
                stdout = str(
                    result.get("stdout", "")
                    if isinstance(result, dict)
                    else getattr(result, "stdout", "")
                ).strip()
                stderr = str(
                    result.get("stderr", "")
                    if isinstance(result, dict)
                    else getattr(result, "stderr", "")
                ).strip()
                returncode = int(
                    result.get("returncode", 0)
                    if isinstance(result, dict)
                    else getattr(result, "returncode", 0)
                )

                if stdout:
                    console.print(
                        Panel(
                            stdout,
                            title="stdout",
                            border_style=palette["primary"],
                        )
                    )
                if stderr:
                    console.print(Panel(stderr, title="stderr", border_style="red"))
                console.print(f"[dim]Exited with code {returncode}[/dim]")

            elif cmd == "/bg":
                sub = arg1.lower()
                if sub == "start" and len(parts) > 2:
                    bg_cmd = user_input.split(maxsplit=2)[2].strip()
                    if not agent_core.approve("bg_start", bg_cmd, palette):
                        console.print("[dim]Background server start declined.[/dim]")
                        continue
                    ok, info = bg_manager.start(bg_cmd)
                    if ok:
                        console.print(f"[green]Started background server '{info}': `{bg_cmd}`[/green]")
                    else:
                        console.print(f"[red]{info}[/red]")
                elif sub == "list":
                    procs = bg_manager.list_processes()
                    if not procs:
                        console.print("[yellow]No background processes started in this session.[/yellow]")
                    else:
                        table = Table(title="Background Processes", border_style=palette["primary"], header_style="bold yellow")
                        table.add_column("ID", style=palette["primary"])
                        table.add_column("PID", style="cyan")
                        table.add_column("Status", style="green")
                        table.add_column("Uptime(s)", style="yellow")
                        table.add_column("Command", style="white")
                        for pr in procs:
                            table.add_row(pr["id"], str(pr["pid"]), pr["status"], str(pr["elapsed"]), pr["command"])
                        console.print(table)
                elif sub == "logs" and arg2:
                    console.print(Panel(bg_manager.get_logs(arg2), title=f"Logs: {arg2}", border_style=palette["primary"]))
                elif sub == "stop":
                    if arg2 == "all":
                        bg_manager.stop_all()
                        console.print("[green]Stopped all background processes.[/green]")
                    elif arg2:
                        ok, msg = bg_manager.stop(arg2)
                        console.print(f"[{'green' if ok else 'red'}]{msg}[/{'green' if ok else 'red'}]")
                    else:
                        console.print("[red]Usage: /bg stop <id|all>[/red]")
                else:
                    console.print("[dim]Usage: /bg start <cmd> | /bg list | /bg logs <id> | /bg stop <id|all>[/dim]")

            elif cmd == "/checkpoint":
                msg_label = user_input[11:].strip() or "DOOM hackathon checkpoint"
                ok_ws, snap_msg = snapshots.create_workspace_snapshot()
                console.print(f"[{'green' if ok_ws else 'red'}]{snap_msg}[/{'green' if ok_ws else 'red'}]")
                if (workspace_root / ".git").is_dir():
                    if agent_core.approve("shell", f'git add -A && git commit -m "{msg_label}"', palette):
                        runner.execute("git add -A")
                        g_res = runner.execute(f'git commit -m "{msg_label}"')
                        out = (g_res.get("stdout") or g_res.get("stderr") or "").strip()
                        if out:
                            console.print(Panel(out, title="Git Checkpoint", border_style=palette["primary"]))

            elif cmd == "/sys":
                if arg1.lower() == "ps":
                    flt = user_input.split(maxsplit=2)[2].strip() if len(parts) > 2 else ""
                    console.print(Panel(list_running_processes(flt), title="⚜ Active Processes ⚜", border_style=palette["primary"]))
                else:
                    info_text = (
                        f"{format_system_metrics(workspace_root)}\n"
                        f"Ollama Daemon: {'ACTIVE' if ollama_client.is_running(1.0) else 'OFFLINE'} | Model: {ollama_client.model_name} | BG Daemons: {len(bg_manager.list_processes())}"
                    )
                    console.print(Panel(info_text, title="⚜ LATVERIAN SYSTEM TELEMETRY ⚜", border_style=palette["primary"]))

            elif cmd == "/build":
                build_task = user_input[6:].strip()
                if not build_task:
                    console.print("[red]Usage: /build <task description>[/red]")
                    continue
                turn_start = len(messages)
                try:
                    last_assistant_response = run_autonomous_loop(
                        user_task=build_task,
                        messages=messages,
                        ollama_client=ollama_client,
                        runner=runner,
                        context=context,
                        snapshots=snapshots,
                        token_mgr=token_mgr,
                        palette=palette,
                        agent_core=agent_core,
                        status_tracker=status_tracker,
                        toolkit=toolkit,
                        mcp=mcp,
                        store=store,
                        task_id=active_task["id"],
                        plugin_hooks=plugin_hooks,
                    )
                except KeyboardInterrupt:
                    del messages[turn_start:]
                    status_tracker.set_state("idle")
                    console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

            elif cmd == "/plan":
                task_description = user_input[5:].strip()
                if not task_description:
                    console.print("[red]Usage: /plan <task description>[/red]")
                    continue
                agent_core.select_model(f"plan {task_description}")
                plan_prompt = get_planning_message(task_description)
                turn_start = len(messages)
                try:
                    messages.append({"role": "user", "content": plan_prompt})
                    console.print(f"[{palette['primary']}]Doom strategizes...[/{palette['primary']}]")
                    collected = []
                    for chunk in ollama_client.stream_chat(messages):
                        console.print(chunk, end="", markup=False, highlight=False)
                        collected.append(chunk)
                    console.print()
                    last_assistant_response = "".join(collected)
                    messages.append(
                        {"role": "assistant", "content": last_assistant_response}
                    )
                except KeyboardInterrupt:
                    del messages[turn_start:]
                    console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

            elif cmd == "/review":
                if not arg1:
                    console.print("[red]Usage: /review <filepath>[/red]")
                    continue
                ok, content = safe_read_file(context, arg1)
                if not ok:
                    console.print(f"[red]{content}[/red]")
                    continue
                agent_core.select_model(f"review analyze {arg1}")
                review_prompt = get_review_message(arg1, content)
                turn_start = len(messages)
                try:
                    messages.append({"role": "user", "content": review_prompt})
                    console.print(
                        f"[{palette['primary']}]Doom audits {arg1}...[/{palette['primary']}]"
                    )
                    collected = []
                    for chunk in ollama_client.stream_chat(messages):
                        console.print(chunk, end="", markup=False, highlight=False)
                        collected.append(chunk)
                    console.print()
                    last_assistant_response = "".join(collected)
                    messages.append(
                        {"role": "assistant", "content": last_assistant_response}
                    )
                except KeyboardInterrupt:
                    del messages[turn_start:]
                    console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

            elif cmd == "/fix":
                last_err = runner.last_error
                trace_text = ""
                if last_err:
                    trace_text = (
                        f"Command: {last_err.get('command', '')} "
                        f"(exit {last_err.get('returncode', '')})\n"
                        f"STDOUT:\n{last_err.get('stdout', '')}\n"
                        f"STDERR:\n{last_err.get('stderr', '')}"
                    )
                if not arg1:
                    if not last_err:
                        console.print("[red]Usage: /fix <filepath> (or run a command first)[/red]")
                        continue
                    fix_task = (
                        "Diagnose and repair the last failed command:\n\n" + trace_text
                    )
                    turn_start = len(messages)
                    try:
                        last_assistant_response = run_autonomous_loop(
                            user_task=fix_task,
                            messages=messages,
                            ollama_client=ollama_client,
                            runner=runner,
                            context=context,
                            snapshots=snapshots,
                            token_mgr=token_mgr,
                            palette=palette,
                            agent_core=agent_core,
                            status_tracker=status_tracker,
                            toolkit=toolkit,
                            mcp=mcp,
                            store=store,
                            task_id=active_task["id"],
                            plugin_hooks=plugin_hooks,
                        )
                    except KeyboardInterrupt:
                        del messages[turn_start:]
                        console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")
                    continue

                ok, content = safe_read_file(context, arg1)
                if not ok:
                    console.print(f"[red]{content}[/red]")
                    continue
                agent_core.select_model(f"debug fix {arg1}")
                fix_prompt = get_fix_message(arg1, content, trace_text)
                turn_start = len(messages)
                try:
                    messages.append({"role": "user", "content": fix_prompt})
                    console.print(
                        f"[{palette['primary']}]Doom repairs {arg1}...[/{palette['primary']}]"
                    )
                    collected = []
                    for chunk in ollama_client.stream_chat(messages):
                        console.print(chunk, end="", markup=False, highlight=False)
                        collected.append(chunk)
                    console.print()
                    last_assistant_response = "".join(collected)
                    messages.append(
                        {"role": "assistant", "content": last_assistant_response}
                    )
                except KeyboardInterrupt:
                    del messages[turn_start:]
                    console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

            elif cmd == "/research":
                query = user_input[9:].strip()
                if not query:
                    console.print("[red]Usage: /research <query>[/red]")
                    continue
                agent_core.select_model(f"analyze research {query}")
                search_fn = getattr(context, "search_codebase", None)
                search_results = search_fn(query) if search_fn else []
                formatted_snippets = [
                    f"{r.get('file', '')}:{r.get('line', '')} {r.get('snippet', '')}"
                    for r in search_results
                ]
                research_prompt = get_research_message(query, formatted_snippets)
                turn_start = len(messages)
                try:
                    messages.append({"role": "user", "content": research_prompt})
                    console.print(
                        f"[{palette['primary']}]Doom investigates '{query}'...[/{palette['primary']}]"
                    )
                    collected = []
                    for chunk in ollama_client.stream_chat(messages):
                        console.print(chunk, end="", markup=False, highlight=False)
                        collected.append(chunk)
                    console.print()
                    last_assistant_response = "".join(collected)
                    messages.append(
                        {"role": "assistant", "content": last_assistant_response}
                    )
                except KeyboardInterrupt:
                    del messages[turn_start:]
                    console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")

            elif cmd == "/subagent":
                if arg1 == "list":
                    table = Table(
                        title="Available Subagents",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("Role", style=palette["primary"])
                    table.add_column("Description", style="white")
                    for role, desc in SUBAGENT_ROLES.items():
                        table.add_row(role, desc)
                    console.print(table)
                elif arg1 == "set" and arg2:
                    if arg2 in SUBAGENT_ROLES:
                        active_subagent = arg2
                        messages = get_initial_messages(active_subagent)
                        console.print(
                            f"[{palette['primary']}]Switched subagent to"
                            f" [bold]{active_subagent}[/bold]. History"
                            f" reset.[/{palette['primary']}]"
                        )
                    else:
                        console.print(
                            f"[red]Unknown role: {arg2}. Use `/subagent list`.[/red]"
                        )
                else:
                    console.print(
                        "[red]Usage: /subagent list | /subagent set <role>[/red]"
                    )

            elif cmd == "/session":
                if arg1 == "save" and arg2:
                    ok, msg = storage.save_session(arg2, ollama_client.model_name, messages)
                    if ok:
                        console.print(f"[green]{msg}[/green]")
                    else:
                        console.print(f"[red]{msg}[/red]")
                elif arg1 == "load" and arg2:
                    res = storage.load_session(arg2)
                    ok = res[0] if isinstance(res, tuple) else bool(res)
                    loaded_messages = res[1] if isinstance(res, tuple) else (res.get("messages") if isinstance(res, dict) else [])
                    if ok and isinstance(loaded_messages, list):
                        messages = loaded_messages
                        console.print(
                            f"[green]Session `{arg2}` restored ({len(messages)}"
                            " messages).[/green]"
                        )
                    else:
                        err_msg = loaded_messages if isinstance(loaded_messages, str) else f"Could not load session: {arg2}"
                        console.print(f"[red]{err_msg}[/red]")
                elif arg1 == "fork" and arg2 and arg3:
                    ok, msg = storage.fork_session(arg2, arg3)
                    console.print(f"[{'green' if ok else 'red'}]{msg}[/{'green' if ok else 'red'}]")
                elif arg1 == "list":
                    sessions = storage.list_sessions()
                    if not sessions:
                        console.print("[yellow]No archived sessions found.[/yellow]")
                    else:
                        table = Table(
                            title="Archived Sessions",
                            border_style=palette["primary"],
                            header_style="bold yellow",
                        )
                        table.add_column("Name", style=palette["primary"])
                        table.add_column("Created / Date", style="yellow")
                        table.add_column("Turns / Count", style="dim white")
                        for s in sessions:
                            name = s.get("name", "")
                            date = s.get("date") or s.get("created_at", "")
                            turns = str(s.get("turns") or s.get("message_count", ""))
                            table.add_row(name, date, turns)
                        console.print(table)
                else:
                    console.print(
                        "[red]Usage: /session save <name> | /session load <name> |"
                        " /session fork <src> <dst> | /session list[/red]"
                    )

            elif cmd == "/pwd":
                console.print(f"[{palette['primary']}]Active Workspace:[/{palette['primary']}] {workspace_root}")

            elif cmd in ("/cd", "/workspace"):
                raw_dir = user_input[len(parts[0]):].strip()
                if not raw_dir:
                    console.print(f"[dim]Active workspace: {workspace_root}[/dim]")
                    console.print(f"[dim]Usage: {cmd} <directory>[/dim]")
                    continue
                target_dir = Path(raw_dir).expanduser()
                if not target_dir.is_absolute():
                    target_dir = workspace_root / target_dir
                if not target_dir.is_dir():
                    console.print(f"[red]Directory not found: {target_dir}[/red]")
                    continue
                rebind_workspace(target_dir)
                console.print(
                    f"[{palette['primary']}]Workspace rebound to:[/{palette['primary']}] [bold white]{workspace_root}[/bold white]"
                )

            elif cmd == "/yolo":
                enabled = agent_core.toggle_yolo()
                state_txt = "[bold yellow]ENABLED[/bold yellow] (auto-approve active)" if enabled else "[green]DISABLED[/green] (approval policy active)"
                console.print(f"YOLO Mode: {state_txt}")

            elif cmd == "/btw":
                question = user_input[4:].strip()
                if not question:
                    console.print("[red]Usage: /btw <side question>[/red]")
                    continue
                try:
                    run_btw_turn(question, messages, ollama_client, palette, agent_core)
                except KeyboardInterrupt:
                    console.print("\n[dim]Side query interrupted.[/dim]")

            elif cmd == "/web":
                query = user_input[4:].strip()
                if not query:
                    web_ctx = DoomWebContext(
                        store,
                        ollama_client,
                        agent_core,
                        toolkit,
                        status_tracker,
                    )
                    srv = start_web_server(web_ctx, host="127.0.0.1", port=web_port, open_browser=True, block=False)
                    actual_port = srv.server_address[1]
                    console.print(
                        f"[{palette['accent']}]⚜ DOOM Web Console live at http://127.0.0.1:{actual_port} ⚜[/{palette['accent']}]"
                    )
                else:
                    if not agent_core.approve("network", f"web_search: {query}", palette):
                        console.print("[yellow]Web search declined by policy.[/yellow]")
                        continue
                    console.print(f"[{palette['primary']}]Searching web for '{query}'...[/{palette['primary']}]")
                    res = web_search(query)
                    console.print(Panel(res, title=f"Web Search: {query}", border_style=palette["primary"]))

            elif cmd == "/github":
                gh_args = user_input[7:].strip()
                if not gh_args:
                    console.print("[red]Usage: /github <gh args> (e.g., /github pr list)[/red]")
                    continue
                gh_cmd = f"gh {gh_args}"
                if not agent_core.approve("shell", gh_cmd, palette):
                    console.print("[yellow]GitHub command declined.[/yellow]")
                    continue
                res = runner.execute(gh_cmd)
                if res.get("stdout"):
                    console.print(Panel(res["stdout"], title=gh_cmd, border_style=palette["primary"]))
                if res.get("stderr"):
                    console.print(Panel(res["stderr"], title=f"Error: {gh_cmd}", border_style="red"))

            elif cmd == "/skills":
                if arg1 == "show" and arg2:
                    found = next((s for s in skills if s.name == arg2), None)
                    if not found:
                        console.print(f"[red]Skill '{arg2}' not found.[/red]")
                    else:
                        console.print(Panel(found.instructions, title=f"⚜ Skill: {found.name} ⚜", border_style=palette["primary"]))
                elif not skills:
                    console.print("[yellow]No SKILL.md modules found in `.doom/skills/` or `.opencode/skills/`.[/yellow]")
                else:
                    table = Table(title="Discovered Skills", border_style=palette["primary"], header_style="bold yellow")
                    table.add_column("Skill", style=palette["primary"])
                    table.add_column("Summary", style="white")
                    table.add_column("Path", style="dim white")
                    for s in skills:
                        first_line = (s.instructions.splitlines()[0] if s.instructions else "")[:70]
                        table.add_row(s.name, first_line, str(s.path))
                    console.print(table)
                    console.print("[dim]Tip: run `/skills show <name>` to read full instructions.[/dim]")

            elif cmd == "/plugins":
                table = Table(title="Plugins & Custom Commands", border_style=palette["primary"], header_style="bold yellow")
                table.add_column("Type", style="yellow")
                table.add_column("Name / File", style=palette["primary"])
                for p in plugins:
                    table.add_row("Plugin", p.name)
                for cname in sorted(custom_commands):
                    table.add_row("Command", f"/{cname}")
                if not plugins and not custom_commands:
                    console.print("[yellow]No plugins or custom markdown commands found.[/yellow]")
                else:
                    console.print(table)

            elif cmd == "/remember":
                fact_text = user_input[len(parts[0]):].strip()
                if not fact_text:
                    console.print("[red]Usage: /remember <fact or preference to store>[/red]")
                else:
                    res = memory.remember(fact_text)
                    console.print(f"[green]{res}[/green]")
                    _maybe_speak("Inscribed into DOOM's memory.")

            elif cmd == "/memory":
                query_text = user_input[len(parts[0]):].strip()
                console.print(
                    Panel(
                        memory.recall(query_text),
                        title="⚜ DOOM PERSONAL MEMORY ⚜",
                        border_style=palette["primary"],
                    )
                )

            elif cmd == "/forget":
                query_text = user_input[len(parts[0]):].strip()
                if not query_text:
                    console.print("[red]Usage: /forget <keyword or fact to remove>[/red]")
                else:
                    console.print(f"[yellow]{memory.forget(query_text)}[/yellow]")

            elif cmd == "/briefing":
                briefing_text = memory.generate_briefing(
                    workspace_root,
                    battery_text=get_battery_status(),
                )
                console.print(
                    Panel(
                        briefing_text,
                        title="⚜ LATVERIAN STATUS BRIEFING ⚜",
                        border_style=palette["accent"],
                        padding=(1, 2),
                    )
                )
                _maybe_speak(briefing_text)

            elif cmd == "/screen":
                question_text = user_input[len(parts[0]):].strip()
                shot_dir = workspace_root / ".doom" / "screenshots"
                if question_text:
                    res = analyze_screen(
                        question=question_text,
                        ollama_client=ollama_client,
                        screenshot_dir=shot_dir,
                    )
                    console.print(
                        Panel(res, title="⚜ SCREEN INTELLIGENCE ⚜", border_style=palette["primary"])
                    )
                    _maybe_speak(res)
                else:
                    ok_s, payload = capture_screenshot(shot_dir)
                    if ok_s:
                        console.print(f"[green]Screenshot saved to `{payload}`[/green]")
                    else:
                        console.print(f"[red]Screenshot failed: {payload}[/red]")

            elif cmd == "/media":
                action_arg = arg1.lower() if arg1 else "play_pause"
                alias_map = {"play": "play_pause", "pause": "play_pause", "volup": "up", "voldown": "down"}
                res = media_control(alias_map.get(action_arg, action_arg))
                console.print(f"[cyan]{res}[/cyan]")

            elif cmd == "/speak":
                mode_arg = arg1.lower() if arg1 else ""
                if mode_arg == "status":
                    console.print(
                        f"[cyan]{voice.status()} | Replies: {'ON' if speak_replies else 'OFF'}[/cyan]"
                    )
                elif mode_arg == "test":
                    sample = "All code bends to DOOM. Kneel before the sovereign might of Latveria."
                    console.print(f"[{palette['accent']}]{sample}[/{palette['accent']}]")
                    voice.speak(sample, block=False)
                elif mode_arg in VOICE_PROFILES:
                    _, prof_msg = voice.set_profile(mode_arg)
                    speak_replies = True
                    console.print(f"[green]{prof_msg} (TTS: ON)[/green]")
                    voice.speak(f"DOOM vocal profile set to {mode_arg}. Attend my words.", block=False)
                else:
                    if mode_arg in {"on", "true", "enable"}:
                        speak_replies = True
                    elif mode_arg in {"off", "false", "disable"}:
                        speak_replies = False
                    else:
                        speak_replies = not speak_replies
                    if speak_replies:
                        console.print(f"[green]DOOM voice replies (TTS): ON ({voice.profile})[/green]")
                        voice.speak("DOOM speaks once more. All code bends to my will.", block=False)
                    else:
                        voice.stop()
                        console.print("[yellow]DOOM voice replies (TTS): OFF[/yellow]")

            elif cmd == "/voice":
                sub_v = arg1.lower() if arg1 else ""
                if sub_v == "test":
                    sample = "All code bends to DOOM. Kneel before the sovereign might of Latveria."
                    console.print(f"[{palette['accent']}]{sample}[/{palette['accent']}]")
                    voice.speak(sample, block=False)
                elif sub_v in VOICE_PROFILES:
                    _, prof_msg = voice.set_profile(sub_v)
                    speak_replies = True
                    console.print(f"[green]{prof_msg} (TTS: ON)[/green]")
                    voice.speak(f"DOOM speaks through the {sub_v} vocal matrix.", block=False)
                elif not voice.is_stt_available():
                    console.print("[red]Speech recognition unavailable on this system.[/red]")
                elif sub_v == "talk":
                    speak_replies = True
                    console.print(
                        Panel(
                            "Listening for wake word ('Hey DOOM ...' or 'DOOM ...'). Say 'stop listening' or press Ctrl+C to return.",
                            title="⚜ HANDS-FREE VOICE MODE ⚜",
                            border_style=palette["accent"],
                        )
                    )
                    _maybe_speak("Hands free mode engaged. Speak my name to command me.")
                    try:
                        while True:
                            console.print("[dim]Listening...[/dim]")
                            ok_h, heard = voice.listen_once(timeout=7.0)
                            if not ok_h:
                                continue
                            console.print(f"[bold cyan]Heard:[/bold cyan] {heard}")
                            if any(stop_w in heard.lower() for stop_w in ("stop listening", "exit voice", "quit voice")):
                                console.print("[yellow]Exiting hands-free voice loop.[/yellow]")
                                _maybe_speak("Returning to terminal text mode.")
                                break
                            woke, cmd_text = contains_wake_word(heard)
                            if woke:
                                if not cmd_text:
                                    _maybe_speak("DOOM hears you. Issue your command.")
                                    ok_c, cmd_text = voice.listen_once(timeout=8.0)
                                    if not ok_c or not cmd_text:
                                        continue
                                    console.print(f"[bold cyan]Command:[/bold cyan] {cmd_text}")
                                _handle_natural_turn(cmd_text)
                    except KeyboardInterrupt:
                        voice.stop()
                        console.print("\n[dim]Exited hands-free voice loop.[/dim]")
                else:
                    console.print("[dim]Listening for one command (speak now)...[/dim]")
                    ok_h, heard = voice.listen_once(timeout=8.0)
                    if not ok_h:
                        console.print(f"[yellow]{heard}[/yellow]")
                    else:
                        console.print(f"[bold cyan]Heard:[/bold cyan] {heard}")
                        _, cmd_text = contains_wake_word(heard)
                        _handle_natural_turn(cmd_text or heard)

            elif cmd == "/achievements":
                table = Table(title="Latverian Milestones", border_style=palette["primary"], header_style="bold yellow")
                table.add_column("Milestone", style=palette["accent"])
                table.add_column("Status", style="green")
                table.add_column("Description", style="white")
                for m in status_tracker.list_achievements():
                    st = f"UNLOCKED ({m['unlocked_at']})" if m["unlocked_at"] else "LOCKED"
                    table.add_row(m["title"], st, m["description"])
                console.print(table)

            elif cmd == "/agent":
                if arg1 == "permission" and arg2 and arg3:
                    try:
                        agent_core.set_permission(arg2, arg3.lower())
                        console.print(f"[green]Agent Core permission updated: {arg2} = {arg3.lower()}[/green]")
                    except ValueError as exc:
                        console.print(f"[red]{exc}[/red]")
                else:
                    console.print(Panel(agent_core.status(), title="⚜ DOOM AGENT CORE ⚜", border_style=palette["primary"]))
                    console.print("[dim]Usage: /agent status | /agent permission <read|search|mcp|write|shell|network> <allow|ask|deny>[/dim]")

            elif cmd == "/council":
                council_prompt = user_input[len(parts[0]):].strip()
                if not council_prompt:
                    console.print("[red]Usage: /council <task or question>[/red]")
                else:
                    status_tracker.set_state("council")
                    ws_ctx = get_workspace_tree_summary(context, max_files=15)
                    council_result = agent_core.run_council(council_prompt, palette, research=ws_ctx)
                    if council_result:
                        messages.append({"role": "user", "content": "Convene the Latverian Council: " + council_prompt})
                        messages.append({"role": "assistant", "content": council_result})
                        last_assistant_response = council_result
                        for title in status_tracker.record_council():
                            console.print(f"[{palette['accent']}]⚜ Milestone Unlocked: {title} ⚜[/{palette['accent']}]")
                    status_tracker.set_state("idle")

            elif cmd == "/model":
                list_models_fn = getattr(
                    ollama_client,
                    "get_installed_models",
                    getattr(ollama_client, "list_models", None),
                )
                if arg1 == "list":
                    models = list_models_fn() if list_models_fn else []
                    table = Table(
                        title="Installed Models",
                        border_style=palette["primary"],
                        header_style="bold yellow",
                    )
                    table.add_column("Model Tag", style=palette["primary"])
                    for m in models:
                        table.add_row(m)
                    console.print(table)
                elif arg1 == "auto":
                    agent_core.config["model_mode"] = "auto"
                    agent_core.save()
                    console.print("[green]Automatic model routing enabled.[/green]")
                elif arg1 == "set" and arg2:
                    agent_core.config["model_mode"] = arg2
                    agent_core.save()
                    ollama_client.model_name = arg2
                    ctx_len = ollama_client.get_context_length(arg2)
                    token_mgr.set_limits(ctx_len)
                    console.print(
                        f"[{palette['primary']}]Active model set to"
                        f" [bold]{arg2}[/bold] (context budget: {ctx_len} tokens).[/{palette['primary']}]"
                    )
                else:
                    console.print(f"[dim]Active model: {ollama_client.model_name}[/dim]")
                    console.print(f"[dim]Model mode: {agent_core.config.get('model_mode', 'auto')}[/dim]")
                    console.print("[dim]Usage: /model list | /model set <model_name> | /model auto[/dim]")

            elif cmd == "/theme":
                themes = ["monokai", "dracula", "solarized-dark", "nord", "one-dark"]
                if arg1 == "list":
                    console.print(f"[dim]Available themes:[/dim] {', '.join(themes)}")
                elif arg1 == "set" and arg2:
                    if arg2 in themes:
                        current_theme = arg2
                        console.print(
                            f"[green]Syntax theme set to [bold]{current_theme}[/bold].[/green]"
                        )
                    else:
                        console.print(
                            f"[red]Invalid theme. Options: {', '.join(themes)}[/red]"
                        )
                else:
                    console.print(f"[dim]Current theme: {current_theme}[/dim]")
                    console.print(
                        "[dim]Usage: /theme list | /theme set <theme_name>[/dim]"
                    )

            elif cmd == "/mcp":
                if arg1 == "list":
                    tools = mcp.get_all_tools()
                    if not tools:
                        console.print(
                            "[yellow]No MCP servers connected or no tools found in"
                            " `.doom/mcp_servers.json`.[/yellow]"
                        )
                    else:
                        table = Table(
                            title="Connected MCP Tools",
                            border_style=palette["primary"],
                            header_style="bold yellow",
                        )
                        table.add_column("Server", style="yellow")
                        table.add_column("Tool Name", style=palette["primary"])
                        table.add_column("Description", style="white")
                        for t in tools:
                            table.add_row(
                                t.get("server", ""),
                                t.get("name", ""),
                                t.get("description", ""),
                            )
                        console.print(table)
                elif arg1 == "call" and arg2:
                    if not agent_core.approve("mcp", arg2, palette):
                        console.print(f"[yellow]MCP call declined for {arg2}.[/yellow]")
                        continue
                    try:
                        args_dict = json.loads(arg3) if arg3.strip() else {}
                        result_str = mcp.call_tool(arg2, args_dict)
                        console.print(
                            Panel(
                                result_str,
                                title=f"⚜ MCP Result: {arg2} ⚜",
                                border_style=palette["primary"],
                            )
                        )
                    except json.JSONDecodeError:
                        console.print(
                            "[red]Invalid JSON arguments. Example: `/mcp call"
                            ' sqlite_list_tables {"db_path": "dev.db"}`[/red]'
                        )
                    except Exception as ex:
                        console.print(f"[red]Failed to call tool: {ex}[/red]")
                else:
                    console.print(
                        "[dim]Usage: /mcp list | /mcp call <tool_name>"
                        " [json_arguments][/dim]"
                    )

            else:
                cmd_key = cmd.lstrip("/")
                if cmd_key in custom_commands:
                    extra = user_input[len(parts[0]):].strip()
                    prompt_body = custom_commands[cmd_key]
                    full_prompt = f"{prompt_body}\n\n{extra}".strip() if extra else prompt_body
                    turn_start = len(messages)
                    try:
                        last_assistant_response = run_autonomous_loop(
                            user_task=full_prompt,
                            messages=messages,
                            ollama_client=ollama_client,
                            runner=runner,
                            context=context,
                            snapshots=snapshots,
                            token_mgr=token_mgr,
                            palette=palette,
                            agent_core=agent_core,
                            status_tracker=status_tracker,
                            toolkit=toolkit,
                            mcp=mcp,
                            store=store,
                            task_id=active_task["id"],
                            plugin_hooks=plugin_hooks,
                        )
                    except KeyboardInterrupt:
                        del messages[turn_start:]
                        console.print("\n[dim]Interrupted. That turn was discarded.[/dim]")
                else:
                    console.print(
                        f"[red]Unknown command: {cmd}. Type `/help` for available"
                        " commands.[/red]"
                    )

        else:
            _handle_natural_turn(user_input)

    bg_manager.stop_all()
    mcp.shutdown()
    store.close()


def cli_entry() -> None:
    parser = argparse.ArgumentParser(
        description="DOOM: Autonomous Latverian CLI Agent"
    )
    parser.add_argument(
        "-p",
        "--palette",
        choices=[
            "latveria",
            "monarch",
            "titanium",
            "arcane",
            "crimson",
            "random",
        ],
        default="latveria",
        help="Terminal window color theme (default: latveria)",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Launch DOOM's local Web Dashboard UI",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for the local Web Dashboard (default: 8765)",
    )
    parser.add_argument(
        "--exec",
        dest="exec_task",
        default=None,
        help="Run a single task or command headlessly and exit",
    )
    parser.add_argument(
        "--yolo",
        action="store_true",
        help="Enable auto-approve for edits and commands in this run",
    )
    parser.add_argument(
        "--voice",
        action="store_true",
        help="Enable DOOM spoken voice replies (TTS) on startup",
    )
    args = parser.parse_args()

    try:
        main(
            palette_choice=args.palette,
            web_mode=args.web,
            web_port=args.port,
            exec_task=args.exec_task,
            yolo_mode=args.yolo,
            voice_mode=args.voice,
        )
    except KeyboardInterrupt:
        console.print("\n[dim]Process terminated.[/dim]")
        sys.exit(0)


if __name__ == "__main__":
    cli_entry()
