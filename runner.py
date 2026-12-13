"""Safe cross-platform subprocess execution and background daemon engine for DOOM."""

from collections import deque
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


class CommandResult(dict):
    """Dictionary that also supports attribute-style dot access (.stdout, .stderr, etc.)."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'CommandResult' object has no attribute '{name}'")

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value


class CommandRunner:
    """Executes local terminal commands safely across Windows, Linux, and macOS."""

    # Block destructive or system-altering commands
    BLOCKED_PATTERNS = [
        r"\bformat\s+[a-zA-Z]:",       # Formatting disk drives (e.g., format c:)
        r"\brmdir\s+/[sS]",
        r"\bdel\s+/[sS]",
        r"\bdel\s+/[fF]",
        r"\brd\s+/[sS]",
        r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*[fF][a-zA-Z]*\s+/(?:\s|$|\*)",  # rm -rf /
        r"\brm\s+-[a-zA-Z]*[fF][a-zA-Z]*[rR][a-zA-Z]*\s+/(?:\s|$|\*)",  # rm -fr /
        r"\bmkfs\b",
        r"\bdd\s+if=/dev/",
        r"\bshutdown\b",
        r"\brestart-computer\b",
        r"\bdrop\s+database\b",
        r":\(\)\{\s*:\|:&\s*\};:",      # Fork bomb
    ]

    def __init__(self, working_dir: Path | None = None):
        self.working_dir = Path(working_dir).resolve() if working_dir else Path.cwd()
        self.last_error: dict[str, Any] | None = None

    def set_working_dir(self, working_dir: Path) -> None:
        self.working_dir = Path(working_dir).resolve()

    def is_safe(self, command: str) -> tuple[bool, str]:
        """Checks if a command contains known destructive patterns."""
        normalized = command.strip().lower()

        for pattern in self.BLOCKED_PATTERNS:
            if re.search(pattern, normalized, re.IGNORECASE):
                return (
                    False,
                    f"Blocked command: matches destructive pattern '{pattern}'.",
                )

        return True, "Command allowed."

    @staticmethod
    def _build_shell_cmd(command: str) -> list[str]:
        if sys.platform == "win32":
            return ["powershell.exe", "-NoProfile", "-Command", command]
        shell = "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/sh"
        return [shell, "-c", command]

    def execute(self, command: str, timeout: int = 60) -> CommandResult:
        """Executes a command inside the workspace directory using the OS shell.

        Returns a CommandResult supporting both dict indexing and dot attributes.
        """
        start_time = time.time()
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"

        try:
            result = subprocess.run(
                self._build_shell_cmd(command),
                cwd=self.working_dir,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                encoding="utf-8",
                errors="replace",
            )
            elapsed = round(time.time() - start_time, 2)
            stdout = (result.stdout or "").strip()
            stderr = (result.stderr or "").strip()

            cmd_res = CommandResult({
                "returncode": result.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "elapsed": elapsed,
                "timeout": False,
            })

            if result.returncode != 0 or stderr:
                self.last_error = {
                    "command": command,
                    "returncode": result.returncode,
                    "stdout": stdout,
                    "stderr": stderr,
                }
            return cmd_res

        except subprocess.TimeoutExpired:
            stderr = f"Execution timed out after {timeout} seconds."
            self.last_error = {
                "command": command,
                "returncode": -1,
                "stdout": "",
                "stderr": stderr,
            }
            return CommandResult({
                "returncode": -1,
                "stdout": "",
                "stderr": stderr,
                "elapsed": round(time.time() - start_time, 2),
                "timeout": True,
            })
        except Exception as e:
            stderr = f"Execution error: {e}"
            self.last_error = {
                "command": command,
                "returncode": -1,
                "stdout": "",
                "stderr": stderr,
            }
            return CommandResult({
                "returncode": -1,
                "stdout": "",
                "stderr": stderr,
                "elapsed": round(time.time() - start_time, 2),
                "timeout": False,
            })


class BackgroundManager:
    """Manages long-running background dev servers (FastAPI, Flask, Vite, etc.)."""

    def __init__(self, runner: CommandRunner):
        self.runner = runner
        self._lock = threading.RLock()
        self._counter = 0
        self._procs: dict[str, dict[str, Any]] = {}

    def start(self, command: str, name: str = "") -> tuple[bool, str]:
        ok, reason = self.runner.is_safe(command)
        if not ok:
            return False, reason

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"

        try:
            popen_kwargs: dict[str, Any] = {
                "cwd": self.runner.working_dir,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "env": env,
            }
            if sys.platform != "win32":
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(
                self.runner._build_shell_cmd(command),
                **popen_kwargs,
            )
        except Exception as exc:
            return False, f"Failed to start background process: {exc}"

        logs: deque[str] = deque(maxlen=250)

        def _reader() -> None:
            if not proc.stdout:
                return
            try:
                for line in proc.stdout:
                    logs.append(line.rstrip("\r\n"))
            except Exception:
                pass

        t = threading.Thread(target=_reader, daemon=True)
        t.start()

        with self._lock:
            self._counter += 1
            proc_id = name.strip() or f"bg-{self._counter}"
            if proc_id in self._procs:
                proc_id = f"{proc_id}-{self._counter}"
            self._procs[proc_id] = {
                "id": proc_id,
                "command": command,
                "process": proc,
                "logs": logs,
                "started_at": time.time(),
            }
        return True, proc_id

    def list_processes(self) -> list[dict[str, Any]]:
        out = []
        with self._lock:
            for proc_id, entry in self._procs.items():
                proc = entry["process"]
                rc = proc.poll()
                out.append({
                    "id": proc_id,
                    "pid": proc.pid,
                    "command": entry["command"],
                    "status": "running" if rc is None else f"exited ({rc})",
                    "elapsed": round(time.time() - entry["started_at"], 1),
                })
        return out

    def get_logs(self, proc_id: str, tail: int = 40) -> str:
        with self._lock:
            entry = self._procs.get(proc_id)
            if not entry:
                return f"Error: unknown background process '{proc_id}'."
            lines = list(entry["logs"])[-max(1, int(tail)) :]
            return "\n".join(lines) if lines else "(no output captured yet)"

    def stop(self, proc_id: str) -> tuple[bool, str]:
        with self._lock:
            entry = self._procs.get(proc_id)
            if not entry:
                return False, f"Unknown background process '{proc_id}'."
            proc = entry["process"]
        if proc.poll() is None:
            if sys.platform == "win32":
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        timeout=5,
                    )
                except Exception:
                    pass
            else:
                try:
                    import signal
                    os.killpg(proc.pid, signal.SIGTERM)
                except Exception:
                    pass
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        if proc.stdout:
            try:
                proc.stdout.close()
            except Exception:
                pass
        return True, f"Stopped background process '{proc_id}' (pid {proc.pid})."

    def stop_all(self) -> None:
        with self._lock:
            ids = list(self._procs.keys())
        for pid in ids:
            self.stop(pid)
