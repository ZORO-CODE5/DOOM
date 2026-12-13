"""Workspace-safe native tool suite for DOOM (read, write, edit, list, grep, shell, web_search)."""

from __future__ import annotations

import os
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pc_control import (
    analyze_screen,
    capture_screenshot,
    get_battery_status,
    media_control,
    smart_open,
)
from runner import BackgroundManager, CommandRunner
from snapshots import SnapshotManager
from system_tools import (
    clipboard_read,
    clipboard_write,
    format_system_metrics,
    list_running_processes,
    notify_user,
)

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".doom",
    "dist",
    "build",
    ".pytest_cache",
}
MAX_TOOL_OUTPUT = 12000

NEEDS_APPROVAL = {"write_file", "edit_file", "run_shell", "bg_start", "open_target"}
TOOL_LABELS = {
    "read_file": "Read",
    "write_file": "Write",
    "edit_file": "Edit",
    "list_dir": "List",
    "grep": "Search",
    "run_shell": "Shell",
    "web_search": "Web",
    "fetch_url": "Fetch",
    "http_probe": "Probe",
    "bg_start": "Daemon",
    "bg_logs": "Logs",
    "bg_stop": "Stop",
    "open_target": "Open",
    "clipboard_read": "ClipRead",
    "clipboard_write": "ClipWrite",
    "system_info": "System",
    "notify": "Notify",
    "list_processes": "Processes",
    "media_control": "Media",
    "battery_status": "Battery",
    "capture_screen": "Screenshot",
    "read_screen": "ScreenAI",
    "remember_fact": "Remember",
    "recall_memory": "Recall",
    "morning_briefing": "Briefing",
}


class _CleanTextExtractor(HTMLParser):
    """Strips script/style tags and extracts readable text from HTML."""

    def __init__(self):
        super().__init__()
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self._skip += 1
        elif tag.lower() in {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr", "pre"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"} and self._skip > 0:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and data.strip():
            self.parts.append(data.strip() + " ")

    def text(self) -> str:
        raw = "".join(self.parts)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", raw)).strip()


def fetch_url(url: str, max_chars: int = 8000) -> str:
    """Fetches a webpage or raw text file and returns clean readable text."""
    target = str(url).strip()
    if not target.startswith(("http://", "https://")):
        return "Error: URL must start with http:// or https://."
    try:
        req = urllib.request.Request(
            target, headers={"User-Agent": "Mozilla/5.0 DOOM/2.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(250_000).decode("utf-8", "replace")
        if "html" in ctype or "<html" in raw[:500].lower():
            parser = _CleanTextExtractor()
            parser.feed(raw)
            text = parser.text()
        else:
            text = raw.strip()
        limit = max(200, min(int(max_chars), 20000))
        if len(text) > limit:
            text = text[:limit] + f"\n... (truncated, {len(text) - limit} more chars)"
        return text or "(empty response)"
    except Exception as exc:
        return f"Error fetching '{target}': {exc}"


def http_probe(url: str, method: str = "GET", body: str = "") -> str:
    """Probes a local or remote HTTP endpoint and returns status + body preview."""
    target = str(url).strip()
    if not target.startswith(("http://", "https://")):
        return "Error: URL must start with http:// or https://."
    req_method = method.strip().upper() or "GET"
    data_bytes = body.encode("utf-8") if body else None
    headers = {"User-Agent": "DOOM-Probe/1.0"}
    if data_bytes and body.lstrip().startswith("{"):
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(
            target, data=data_bytes, headers=headers, method=req_method
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            snippet = resp.read(4000).decode("utf-8", "replace").strip()
            return f"HTTP {resp.status} {resp.reason}\n{snippet}"
    except urllib.error.HTTPError as err:
        err_body = err.read(2000).decode("utf-8", "replace").strip()
        return f"HTTP {err.code} {err.reason}\n{err_body}"
    except Exception as exc:
        return f"Error probing '{target}': {exc}"


class _BingSearchParser(HTMLParser):
    """Lightweight HTML parser extracting search results without external packages."""

    def __init__(self):
        super().__init__()
        self.results: list[dict[str, str]] = []
        self.current: dict[str, str] | None = None
        self.field: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = (attr_map.get("class") or "").split()
        if tag == "li" and "b_algo" in classes:
            self.current = {"title": "", "url": "", "snippet": ""}
        elif self.current and tag == "a" and not self.current["title"]:
            self.current["url"] = attr_map.get("href") or ""
            self.field = "title"
        elif self.current and tag == "p":
            self.field = "snippet"

    def handle_data(self, data: str) -> None:
        if self.current and self.field:
            self.current[self.field] += data

    def handle_endtag(self, tag: str) -> None:
        if self.current and tag == "li":
            cleaned = {k: re.sub(r"\s+", " ", v).strip() for k, v in self.current.items()}
            if cleaned["title"] and cleaned["url"]:
                self.results.append(cleaned)
            self.current = None
            self.field = None


def web_search(query: str, max_results: int = 5) -> str:
    """Queries public web search results via stdlib HTTP + HTML parsing."""
    q = str(query).strip()
    if not q:
        return "Error: query is required."
    try:
        url = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(q)
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 DOOM/2.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", "replace")
        parser = _BingSearchParser()
        parser.feed(html)
    except Exception as exc:
        return f"Error: web search failed ({exc})."

    limit = max(1, min(int(max_results), 10))
    hits = parser.results[:limit]
    if not hits:
        return "No web results found."
    lines = [f"Web search results for: {q}"]
    for i, item in enumerate(hits, 1):
        lines.append(
            f"[{i}] {item.get('title', '(untitled)')}\n"
            f"URL: {item.get('url', '')}\n"
            f"{item.get('snippet', '')}"
        )
    return "\n\n".join(lines)


class DoomToolkit:
    """Executes workspace-scoped file, search, shell, and web tools."""

    def __init__(
        self,
        workspace_root: Path,
        runner: CommandRunner | None = None,
        snapshots: SnapshotManager | None = None,
        bg_manager: BackgroundManager | None = None,
        memory: Any | None = None,
        ollama_client: Any | None = None,
    ):
        self.root = Path(workspace_root).resolve()
        self.runner = runner or CommandRunner(self.root)
        self.snapshots = snapshots or SnapshotManager(self.root)
        self.bg_manager = bg_manager or BackgroundManager(self.runner)
        self.memory = memory
        self.ollama_client = ollama_client

    def set_workspace(
        self,
        workspace_root: Path,
        runner: CommandRunner | None = None,
        snapshots: SnapshotManager | None = None,
    ) -> None:
        self.root = Path(workspace_root).resolve()
        if runner:
            self.runner = runner
        if snapshots:
            self.snapshots = snapshots

    def resolve_safe(self, rel_path: str) -> Path:
        target = (self.root / rel_path).resolve()
        if not target.is_relative_to(self.root):
            raise PermissionError(f"Access denied: '{rel_path}' is outside workspace.")
        return target

    def read_file(self, path: str, offset: int = 1, limit: int = 2000) -> str:
        try:
            p = self.resolve_safe(path)
        except PermissionError as exc:
            return f"Error: {exc}"
        if not p.is_file():
            return f"Error: {path} is not a file."
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(int(offset), 1)
        count = max(int(limit), 1)
        chunk = lines[start - 1 : start - 1 + count]
        out = "\n".join(f"{i:>5}\t{line}" for i, line in enumerate(chunk, start))
        remaining = len(lines) - (start - 1 + len(chunk))
        if remaining > 0:
            out += f"\n... {remaining} more lines (use offset/limit)"
        return out or "(empty file)"

    def write_file(self, path: str, content: str) -> str:
        try:
            p = self.resolve_safe(path)
        except PermissionError as exc:
            return f"Error: {exc}"
        if p.exists():
            try:
                rel = str(p.relative_to(self.root)).replace("\\", "/")
                self.snapshots.create_snapshot(rel)
            except Exception:
                pass
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Wrote {len(content.splitlines())} lines to {path}."

    def edit_file(self, path: str, old_string: str, new_string: str) -> str:
        try:
            p = self.resolve_safe(path)
        except PermissionError as exc:
            return f"Error: {exc}"
        if not p.is_file():
            return f"Error: {path} is not a file."
        text = p.read_text(encoding="utf-8", errors="replace")
        occurrences = text.count(old_string)
        if occurrences == 0:
            return "Error: old_string not found. Re-read the file and copy the exact text."
        if occurrences > 1:
            return (
                f"Error: old_string appears {occurrences} times. "
                "Include more surrounding context so it matches uniquely."
            )
        try:
            rel = str(p.relative_to(self.root)).replace("\\", "/")
            self.snapshots.create_snapshot(rel)
        except Exception:
            pass
        updated = text.replace(old_string, new_string, 1)
        p.write_text(updated, encoding="utf-8")
        return (
            f"Edited {path}: "
            f"-{len(old_string.splitlines())} +{len(new_string.splitlines())} lines."
        )

    def list_dir(self, path: str = ".") -> str:
        try:
            p = self.resolve_safe(path)
        except PermissionError as exc:
            return f"Error: {exc}"
        if not p.is_dir():
            if p.is_file():
                return f"{path} is a file; showing preview:\n{self.read_file(path, 1, 120)}"
            hint = ""
            if p.parent.is_dir():
                names = sorted(x.name for x in p.parent.iterdir())
                close = [n for n in names if n.lower().startswith(p.name.lower()[:2])]
                if close:
                    hint = f" Nearby entries: {', '.join(close[:8])}."
            return f"Error: {path} does not exist.{hint}"
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        lines = [
            f"{i.name}/" if i.is_dir() else i.name
            for i in items
            if i.name not in SKIP_DIRS
        ]
        if not lines:
            return "(empty)"
        summary = "\n".join(lines[:200])
        if len(lines) > 200:
            summary += f"\n... {len(lines) - 200} more entries"
        return summary

    def grep(self, pattern: str, path: str = ".", include: str | None = None) -> str:
        try:
            rx = re.compile(pattern)
        except re.error as exc:
            return f"Error: invalid regex '{pattern}': {exc}"
        try:
            root = self.resolve_safe(path)
        except PermissionError as exc:
            return f"Error: {exc}"

        files: list[Path] = [root] if root.is_file() else []
        if root.is_dir():
            for dp, dns, fns in os.walk(root):
                dns[:] = [d for d in dns if d not in SKIP_DIRS]
                for fn in fns:
                    if include and not Path(fn).match(include):
                        continue
                    files.append(Path(dp) / fn)

        hits: list[str] = []
        for f in files:
            try:
                for line_no, line in enumerate(
                    f.read_text(encoding="utf-8", errors="replace").splitlines(), 1
                ):
                    if rx.search(line):
                        try:
                            rel = str(f.relative_to(self.root)).replace("\\", "/")
                        except ValueError:
                            rel = str(f)
                        hits.append(f"{rel}:{line_no}: {line.strip()[:200]}")
                        if len(hits) >= 100:
                            return "\n".join(hits) + "\n... (stopped at 100 matches)"
            except OSError:
                continue
        return "\n".join(hits) or "No matches."

    def run_shell(self, command: str, timeout: int = 120) -> str:
        ok, reason = self.runner.is_safe(command)
        if not ok:
            return f"Error: {reason}"
        res = self.runner.execute(command, timeout=int(timeout))
        rc = res.get("returncode", 0)
        stdout = res.get("stdout", "")
        stderr = res.get("stderr", "")
        parts = [f"exit code {rc}"]
        if stdout:
            parts.append(stdout)
        if stderr:
            parts.append(f"[stderr]\n{stderr}")
        return "\n".join(parts).strip()

    def bg_start(self, command: str, name: str = "") -> str:
        ok, info = self.bg_manager.start(command, name)
        if not ok:
            return f"Error: {info}"
        return f"Started background process '{info}' for `{command}`. Use http_probe or bg_logs to verify."

    def bg_logs(self, proc_id: str, tail: int = 40) -> str:
        return self.bg_manager.get_logs(proc_id, tail=int(tail))

    def bg_stop(self, proc_id: str) -> str:
        ok, msg = self.bg_manager.stop(proc_id)
        return msg if ok else f"Error: {msg}"

    def open_app_or_url(self, target: str) -> str:
        return smart_open(target, workspace_root=self.root)

    def media_action(self, action: str, steps: int = 2) -> str:
        return media_control(action, steps=int(steps))

    def battery_status(self) -> str:
        return get_battery_status()

    def capture_screen(self) -> str:
        ok, payload = capture_screenshot(self.root / ".doom" / "screenshots")
        return f"Screenshot saved to {payload}" if ok else f"Error: {payload}"

    def read_screen(self, question: str = "Describe what is currently visible on the screen.") -> str:
        return analyze_screen(
            question=question,
            ollama_client=self.ollama_client,
            screenshot_dir=self.root / ".doom" / "screenshots",
        )

    def remember_fact(self, fact: str, kind: str = "fact") -> str:
        if not self.memory:
            return "Error: personal memory unavailable."
        return self.memory.add_note(fact) if kind == "note" else self.memory.remember(fact)

    def recall_memory(self, query: str = "") -> str:
        if not self.memory:
            return "Error: personal memory unavailable."
        return self.memory.recall(query)

    def morning_briefing(self) -> str:
        battery_text = get_battery_status()
        if not self.memory:
            return f"{battery_text}\n{format_system_metrics(self.root)}"
        return self.memory.generate_briefing(
            self.root,
            battery_text=battery_text,
        )

    def system_info(self) -> str:
        return format_system_metrics(self.root)

    def execute(self, name: str, args: dict[str, Any]) -> str:
        handlers = {
            "read_file": self.read_file,
            "write_file": self.write_file,
            "edit_file": self.edit_file,
            "list_dir": self.list_dir,
            "grep": self.grep,
            "run_shell": self.run_shell,
            "web_search": web_search,
            "fetch_url": fetch_url,
            "http_probe": http_probe,
            "bg_start": self.bg_start,
            "bg_logs": self.bg_logs,
            "bg_stop": self.bg_stop,
            "open_target": self.open_app_or_url,
            "clipboard_read": clipboard_read,
            "clipboard_write": clipboard_write,
            "system_info": self.system_info,
            "notify": notify_user,
            "list_processes": list_running_processes,
            "media_control": self.media_action,
            "battery_status": self.battery_status,
            "capture_screen": self.capture_screen,
            "read_screen": self.read_screen,
            "remember_fact": self.remember_fact,
            "recall_memory": self.recall_memory,
            "morning_briefing": self.morning_briefing,
        }
        fn = handlers.get(name)
        if not fn:
            return f"Error: unknown tool '{name}'."
        try:
            res = str(fn(**args))
        except TypeError as exc:
            res = f"Error: invalid arguments for {name} ({exc})."
        except Exception as exc:
            res = f"Error executing {name}: {exc}"
        if len(res) > MAX_TOOL_OUTPUT:
            res = res[:MAX_TOOL_OUTPUT] + f"\n... (truncated, {len(res) - MAX_TOOL_OUTPUT} more chars)"
        return res

    @staticmethod
    def get_schemas(extra_mcp_tools: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        def _schema(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
            return {
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc,
                    "parameters": {
                        "type": "object",
                        "properties": props,
                        "required": required,
                    },
                },
            }

        schemas = [
            _schema(
                "read_file",
                "Read lines from a workspace file with line numbers.",
                {
                    "path": {"type": "string", "description": "Relative file path"},
                    "offset": {"type": "integer", "description": "1-based start line"},
                    "limit": {"type": "integer", "description": "Maximum lines to return"},
                },
                ["path"],
            ),
            _schema(
                "write_file",
                "Create or completely overwrite a file inside the workspace.",
                {
                    "path": {"type": "string", "description": "Relative file path"},
                    "content": {"type": "string", "description": "Full file contents"},
                },
                ["path", "content"],
            ),
            _schema(
                "edit_file",
                "Surgically replace an exact unique snippet inside an existing file.",
                {
                    "path": {"type": "string", "description": "Relative file path"},
                    "old_string": {"type": "string", "description": "Exact existing text to match"},
                    "new_string": {"type": "string", "description": "Replacement text"},
                },
                ["path", "old_string", "new_string"],
            ),
            _schema(
                "list_dir",
                "List files and directories inside a workspace path.",
                {"path": {"type": "string", "description": "Relative directory path"}},
                [],
            ),
            _schema(
                "grep",
                "Search workspace files using a regex pattern.",
                {
                    "pattern": {"type": "string", "description": "Regular expression pattern"},
                    "path": {"type": "string", "description": "File or directory to search"},
                    "include": {"type": "string", "description": "Optional filename glob filter"},
                },
                ["pattern"],
            ),
            _schema(
                "run_shell",
                "Execute a terminal command inside the workspace.",
                {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "timeout": {"type": "integer", "description": "Timeout in seconds"},
                },
                ["command"],
            ),
            _schema(
                "web_search",
                "Search the public web for documentation, APIs, or error solutions.",
                {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Max results (1-10)"},
                },
                ["query"],
            ),
            _schema(
                "fetch_url",
                "Fetch and extract readable text from a URL (docs, API reference, raw files).",
                {
                    "url": {"type": "string", "description": "http:// or https:// URL"},
                    "max_chars": {"type": "integer", "description": "Max characters to return"},
                },
                ["url"],
            ),
            _schema(
                "http_probe",
                "Send an HTTP GET or POST request to verify a running local or remote server endpoint.",
                {
                    "url": {"type": "string", "description": "Target URL (e.g. http://127.0.0.1:8000/health)"},
                    "method": {"type": "string", "description": "HTTP method (GET or POST)"},
                    "body": {"type": "string", "description": "Optional JSON or text body"},
                },
                ["url"],
            ),
            _schema(
                "bg_start",
                "Launch a long-running background dev server (FastAPI, Flask, Vite, etc.).",
                {
                    "command": {"type": "string", "description": "Server launch command"},
                    "name": {"type": "string", "description": "Optional short server label"},
                },
                ["command"],
            ),
            _schema(
                "bg_logs",
                "Read recent stdout/stderr log lines from a background process.",
                {
                    "proc_id": {"type": "string", "description": "Process ID (e.g. bg-1)"},
                    "tail": {"type": "integer", "description": "Number of recent lines"},
                },
                ["proc_id"],
            ),
            _schema(
                "bg_stop",
                "Terminate a running background dev server.",
                {"proc_id": {"type": "string", "description": "Process ID to stop"}},
                ["proc_id"],
            ),
            _schema(
                "open_target",
                "Open a URL in the browser, open a file/folder, or launch a desktop application.",
                {"target": {"type": "string", "description": "URL, path, or application name"}},
                ["target"],
            ),
            _schema(
                "clipboard_read",
                "Read current text from the OS clipboard.",
                {},
                [],
            ),
            _schema(
                "clipboard_write",
                "Copy text to the OS clipboard.",
                {"text": {"type": "string", "description": "Text to copy"}},
                ["text"],
            ),
            _schema(
                "system_info",
                "Inspect live OS, CPU, RAM, and disk metrics.",
                {},
                [],
            ),
            _schema(
                "notify",
                "Send a native desktop toast notification to the user.",
                {
                    "title": {"type": "string", "description": "Notification title"},
                    "message": {"type": "string", "description": "Notification body"},
                },
                ["title", "message"],
            ),
            _schema(
                "list_processes",
                "List active OS processes optionally filtered by name.",
                {
                    "filter_name": {"type": "string", "description": "Optional process name substring"},
                    "limit": {"type": "integer", "description": "Max processes to return"},
                },
                [],
            ),
            _schema(
                "media_control",
                "Control desktop volume or media playback.",
                {
                    "action": {
                        "type": "string",
                        "description": "One of: up, down, mute, unmute, play_pause, next, prev",
                    },
                    "steps": {"type": "integer", "description": "Volume steps (for up/down)"},
                },
                ["action"],
            ),
            _schema(
                "battery_status",
                "Check laptop battery charge percentage and AC power status.",
                {},
                [],
            ),
            _schema(
                "capture_screen",
                "Capture a screenshot of the primary monitor.",
                {},
                [],
            ),
            _schema(
                "read_screen",
                "Capture a screenshot and inspect active window or screen contents using vision AI.",
                {"question": {"type": "string", "description": "Question about the screen contents"}},
                [],
            ),
            _schema(
                "remember_fact",
                "Persist a personal user fact or note across sessions.",
                {
                    "fact": {"type": "string", "description": "Fact or note to store"},
                    "kind": {"type": "string", "description": "'fact' or 'note'"},
                },
                ["fact"],
            ),
            _schema(
                "recall_memory",
                "Search or list stored personal user profile, facts, and notes.",
                {"query": {"type": "string", "description": "Optional search filter"}},
                [],
            ),
            _schema(
                "morning_briefing",
                "Generate a JARVIS-style personal, system, and battery briefing.",
                {},
                [],
            ),
        ]

        if extra_mcp_tools:
            for tool in extra_mcp_tools:
                tname = tool.get("name")
                if not tname:
                    continue
                schemas.append({
                    "type": "function",
                    "function": {
                        "name": f"mcp__{tname}",
                        "description": tool.get("description") or f"MCP tool {tname}",
                        "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
                    },
                })
        return schemas
