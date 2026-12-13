"""Session persistence, fork support, and SQLite task/activity store for DOOM."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
import uuid
from typing import Any

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    """Schema for individual conversation turns."""

    role: str
    content: str


class SessionData(BaseModel):
    """Schema for a saved DOOM session."""

    session_name: str
    created_at: str = Field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    model: str
    messages: list[ChatMessage]


class SessionStorage:
    """Manages reading, writing, and forking saved session files in .doom/sessions/."""

    def __init__(self, workspace_root: Path):
        self.sessions_dir = Path(workspace_root) / ".doom" / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _clean_name(name: str) -> str:
        return "".join(c for c in name if c.isalnum() or c in ("-", "_")).strip()

    def save_session(
        self,
        name: str,
        model_name: str,
        history: list[dict[str, str]],
    ) -> tuple[bool, str]:
        """Serializes active conversation history to a JSON file."""
        try:
            clean_name = self._clean_name(name)
            if not clean_name:
                return False, "Invalid session name. Use letters, numbers, hyphens, or underscores."

            session_file = self.sessions_dir / f"{clean_name}.json"

            pydantic_messages = [
                ChatMessage(role=msg.get("role", "user"), content=str(msg.get("content", "")))
                for msg in history
            ]

            session = SessionData(
                session_name=clean_name,
                model=model_name,
                messages=pydantic_messages,
            )

            session_file.write_text(
                session.model_dump_json(indent=2), encoding="utf-8"
            )
            return True, f"Session saved to '.doom/sessions/{clean_name}.json'."

        except Exception as e:
            return False, f"Failed to save session: {e}"

    def load_session(
        self, name: str
    ) -> tuple[bool, list[dict[str, str]] | str]:
        """Loads a session from JSON and returns the messages list."""
        try:
            clean_name = name.strip()
            session_file = self.sessions_dir / f"{clean_name}.json"

            if not session_file.exists():
                return False, f"Session '{clean_name}' does not exist."

            data = json.loads(session_file.read_text(encoding="utf-8"))
            session = SessionData(**data)

            restored_messages = [
                {"role": m.role, "content": m.content} for m in session.messages
            ]
            return True, restored_messages

        except Exception as e:
            return False, f"Failed to load session: {e}"

    def fork_session(self, source: str, target: str) -> tuple[bool, str]:
        """Forks an existing named session into a new session checkpoint."""
        ok, data = self.load_session(source)
        if not ok or not isinstance(data, list):
            return False, str(data)
        src_file = self.sessions_dir / f"{source.strip()}.json"
        model_name = "auto"
        try:
            raw = json.loads(src_file.read_text(encoding="utf-8"))
            model_name = raw.get("model", "auto")
        except Exception:
            pass
        return self.save_session(target, model_name, data)

    def list_sessions(self) -> list[dict[str, str]]:
        """Returns metadata for all saved sessions."""
        sessions = []
        for file in sorted(
            self.sessions_dir.glob("*.json"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        ):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                sessions.append({
                    "name": file.stem,
                    "date": data.get("created_at", "Unknown"),
                    "turns": str(len(data.get("messages", []))),
                })
            except Exception:
                continue
        return sessions


DOOM_SQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    pinned INTEGER NOT NULL DEFAULT 0,
    selected_model TEXT NOT NULL DEFAULT 'auto',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id)
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES tasks(id)
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    model TEXT NOT NULL DEFAULT 'auto',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error TEXT,
    FOREIGN KEY(task_id) REFERENCES tasks(id)
);

CREATE TABLE IF NOT EXISTS activity_items (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'success',
    created_at TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES agent_runs(id)
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    target TEXT NOT NULL,
    summary TEXT NOT NULL,
    arguments_json TEXT NOT NULL DEFAULT '{}',
    decision TEXT NOT NULL DEFAULT 'pending',
    feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT,
    FOREIGN KEY(run_id) REFERENCES agent_runs(id)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    path_or_url TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES tasks(id)
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DoomStore:
    """Thread-safe local SQLite store for workspaces, tasks, runs, approvals, and artifacts."""

    def __init__(self, origin_root: Path | None = None):
        root = Path(origin_root or Path.cwd()).resolve()
        candidates = [
            root / ".doom" / "doom.db",
            Path.home() / ".doom" / "doom.db",
        ]
        self._lock = threading.RLock()
        self.db_path = candidates[0]
        self.db = None

        for candidate in candidates:
            try:
                candidate.parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(candidate, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.executescript(DOOM_SQL_SCHEMA)
                conn.commit()
                self.db_path = candidate
                self.db = conn
                self.cleanup_stale_runs()
                break
            except (sqlite3.OperationalError, OSError):
                try:
                    conn.close()
                except Exception:
                    pass
                self.db = None
                continue

        if self.db is None:
            self.db_path = Path(":memory:")
            self.db = sqlite3.connect(":memory:", check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.executescript(DOOM_SQL_SCHEMA)
            self.db.commit()
            self.cleanup_stale_runs()

    def cleanup_stale_runs(self) -> int:
        """Marks any abandoned 'running' agent runs and tasks as 'interrupted' on startup."""
        stamp = _utc_now()
        with self._lock:
            cur = self.db.execute(
                "UPDATE agent_runs SET status='interrupted', finished_at=?, error='Session interrupted' WHERE status='running'",
                (stamp,),
            )
            self.db.execute(
                "UPDATE tasks SET status='interrupted', updated_at=? WHERE status='running'",
                (stamp,),
            )
            self.db.commit()
            return cur.rowcount

    def workspace(self, path: str | Path) -> dict[str, Any]:
        resolved = str(Path(path).resolve())
        with self._lock:
            row = self.db.execute(
                "SELECT * FROM workspaces WHERE path=?", (resolved,)
            ).fetchone()
            if row:
                return dict(row)
            ws_id = str(uuid.uuid4())
            stamp = _utc_now()
            name = Path(resolved).name or "Workspace"
            self.db.execute(
                "INSERT INTO workspaces(id,name,path,created_at,updated_at) VALUES(?,?,?,?,?)",
                (ws_id, name, resolved, stamp, stamp),
            )
            self.db.commit()
            row = self.db.execute("SELECT * FROM workspaces WHERE id=?", (ws_id,)).fetchone()
            return dict(row)

    def workspaces(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(x)
                for x in self.db.execute(
                    "SELECT * FROM workspaces ORDER BY updated_at DESC"
                ).fetchall()
            ]

    def create_task(
        self, workspace_path: str | Path, title: str, model: str = "auto"
    ) -> dict[str, Any]:
        ws = self.workspace(workspace_path)
        task_id = str(uuid.uuid4())
        stamp = _utc_now()
        with self._lock:
            self.db.execute(
                "INSERT INTO tasks(id,workspace_id,title,selected_model,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (task_id, ws["id"], (title or "New Decree")[:120], model, stamp, stamp),
            )
            self.db.commit()
            return dict(
                self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            return dict(row) if row else None

    def recent_tasks(
        self, workspace_path: str | Path, limit: int = 30
    ) -> list[dict[str, Any]]:
        ws = self.workspace(workspace_path)
        with self._lock:
            return [
                dict(x)
                for x in self.db.execute(
                    "SELECT * FROM tasks WHERE workspace_id=? AND status!='archived' "
                    "ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                    (ws["id"], limit),
                ).fetchall()
            ]

    def search_tasks(
        self, workspace_path: str | Path, query: str
    ) -> list[dict[str, Any]]:
        ws = self.workspace(workspace_path)
        q = f"%{query}%"
        with self._lock:
            return [
                dict(x)
                for x in self.db.execute(
                    "SELECT * FROM tasks WHERE workspace_id=? AND status!='archived' "
                    "AND title LIKE ? ORDER BY pinned DESC, updated_at DESC",
                    (ws["id"], q),
                ).fetchall()
            ]

    def update_task(self, task_id: str, **fields: Any) -> None:
        allowed = {
            k: v
            for k, v in fields.items()
            if k in {"title", "status", "pinned", "selected_model"}
        }
        if not allowed:
            return
        with self._lock:
            set_clause = ", ".join(f"{k}=?" for k in allowed) + ", updated_at=?"
            self.db.execute(
                f"UPDATE tasks SET {set_clause} WHERE id=?",
                (*allowed.values(), _utc_now(), task_id),
            )
            self.db.commit()

    def add_message(
        self, task_id: str, role: str, content: str, model: str | None = None
    ) -> str:
        msg_id = str(uuid.uuid4())
        stamp = _utc_now()
        with self._lock:
            self.db.execute(
                "INSERT INTO messages(id,task_id,role,content,model,created_at) VALUES(?,?,?,?,?,?)",
                (msg_id, task_id, role, content, model, stamp),
            )
            self.db.execute(
                "UPDATE tasks SET updated_at=? WHERE id=?", (stamp, task_id)
            )
            self.db.commit()
        return msg_id

    def messages(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(x)
                for x in self.db.execute(
                    "SELECT * FROM messages WHERE task_id=? ORDER BY created_at",
                    (task_id,),
                ).fetchall()
            ]

    def start_run(self, task_id: str, model: str = "auto") -> str:
        run_id = str(uuid.uuid4())
        stamp = _utc_now()
        with self._lock:
            self.db.execute(
                "INSERT INTO agent_runs(id,task_id,status,model,started_at) VALUES(?,?,?,?,?)",
                (run_id, task_id, "running", model, stamp),
            )
            self.db.execute(
                "UPDATE tasks SET status='running', updated_at=? WHERE id=?",
                (stamp, task_id),
            )
            self.db.commit()
        return run_id

    def finish_run(
        self,
        run_id: str,
        task_id: str,
        status: str = "ready",
        error: str | None = None,
    ) -> None:
        stamp = _utc_now()
        with self._lock:
            self.db.execute(
                "UPDATE agent_runs SET status=?, finished_at=?, error=? WHERE id=?",
                (status, stamp, error, run_id),
            )
            self.db.execute(
                "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                (status, stamp, task_id),
            )
            self.db.commit()

    def add_activity(
        self,
        run_id: str,
        kind: str,
        title: str,
        detail: str = "",
        status: str = "success",
    ) -> str:
        item_id = str(uuid.uuid4())
        with self._lock:
            self.db.execute(
                "INSERT INTO activity_items(id,run_id,kind,title,detail,status,created_at) VALUES(?,?,?,?,?,?,?)",
                (item_id, run_id, kind, title, detail, status, _utc_now()),
            )
            self.db.commit()
        return item_id

    def activities(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(x)
                for x in self.db.execute(
                    "SELECT a.* FROM activity_items a JOIN agent_runs r ON r.id=a.run_id "
                    "WHERE r.task_id=? ORDER BY a.created_at",
                    (task_id,),
                ).fetchall()
            ]

    def create_approval(
        self,
        run_id: str,
        action_type: str,
        target: str,
        summary: str,
        arguments: dict[str, Any] | None = None,
    ) -> str:
        approval_id = str(uuid.uuid4())
        with self._lock:
            self.db.execute(
                "INSERT INTO approvals(id,run_id,action_type,target,summary,arguments_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    approval_id,
                    run_id,
                    action_type,
                    target,
                    summary,
                    json.dumps(arguments or {}),
                    _utc_now(),
                ),
            )
            self.db.commit()
        return approval_id

    def approvals(self, task_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if task_id:
                rows = self.db.execute(
                    "SELECT a.* FROM approvals a JOIN agent_runs r ON r.id=a.run_id "
                    "WHERE r.task_id=? ORDER BY a.created_at DESC",
                    (task_id,),
                ).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT * FROM approvals ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            return [dict(x) for x in rows]

    def approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.db.execute(
                "SELECT a.*, r.task_id, r.id AS run_id FROM approvals a "
                "JOIN agent_runs r ON r.id=a.run_id WHERE a.id=?",
                (approval_id,),
            ).fetchone()
            return dict(row) if row else None

    def decide_approval(
        self, approval_id: str, decision: str, feedback: str = ""
    ) -> None:
        with self._lock:
            self.db.execute(
                "UPDATE approvals SET decision=?, feedback=?, decided_at=? WHERE id=?",
                (decision, feedback, _utc_now(), approval_id),
            )
            self.db.commit()

    def retry_approval(self, approval_id: str, feedback: str = "") -> str | None:
        item = self.approval(approval_id)
        if not item:
            return None
        self.decide_approval(approval_id, "denied", feedback)
        return self.create_approval(
            item["run_id"],
            item["action_type"],
            item["target"],
            item["summary"],
            json.loads(item.get("arguments_json") or "{}"),
        )

    def add_artifact(
        self, task_id: str, kind: str, title: str, path_or_url: str
    ) -> str:
        item_id = str(uuid.uuid4())
        with self._lock:
            self.db.execute(
                "INSERT INTO artifacts(id,task_id,kind,title,path_or_url,created_at) VALUES(?,?,?,?,?,?)",
                (item_id, task_id, kind, title, path_or_url, _utc_now()),
            )
            self.db.commit()
        return item_id

    def artifacts(self, task_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if task_id:
                rows = self.db.execute(
                    "SELECT * FROM artifacts WHERE task_id=? ORDER BY created_at DESC",
                    (task_id,),
                ).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT * FROM artifacts ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
            return [dict(x) for x in rows]

    def close(self) -> None:
        with self._lock:
            self.db.close()
