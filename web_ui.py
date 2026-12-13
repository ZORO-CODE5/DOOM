"""Zero-dependency local Web Dashboard for DOOM (stdlib HTTP server + HTML/CSS/JS SPA)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse
import webbrowser

from agent_core import DoomAgentCore, build_unified_diff
from doom_status import DoomStatusTracker
from ollama_client import OllamaClient
from storage import DoomStore
from system_tools import get_system_metrics
from tools import DoomToolkit, NEEDS_APPROVAL


WEB_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>DOOM // Sovereign Console</title>
<style>
  :root {
    --bg: #07130c;
    --panel: #0d1f15;
    --card: #122a1d;
    --border: #1e4b32;
    --emerald: #22c55e;
    --gold: #facc15;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --danger: #ef4444;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    height: 100vh;
    display: grid;
    grid-template-columns: 280px 1fr 320px;
    overflow: hidden;
  }
  aside, section {
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  section.right { border-right: none; border-left: 1px solid var(--border); }
  .header {
    padding: 14px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .brand { font-weight: 800; letter-spacing: 2px; color: var(--emerald); }
  .brand span { color: var(--gold); }
  .badge {
    font-size: 11px;
    padding: 3px 8px;
    border-radius: 999px;
    background: rgba(34, 197, 94, 0.14);
    border: 1px solid var(--emerald);
    color: var(--emerald);
  }
  .scroll { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  button, select, input, textarea {
    background: var(--card);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    font-family: inherit;
    font-size: 13px;
  }
  button { cursor: pointer; font-weight: 600; transition: 0.15s; }
  button:hover { border-color: var(--emerald); }
  button.primary { background: #14532d; border-color: var(--emerald); color: #fff; }
  button.gold { background: rgba(250, 204, 21, 0.14); border-color: var(--gold); color: var(--gold); }
  button.danger { background: rgba(239, 68, 68, 0.14); border-color: var(--danger); color: #fca5a5; }
  .task-item {
    padding: 10px;
    border-radius: 8px;
    background: var(--card);
    border: 1px solid transparent;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .task-item.active { border-color: var(--gold); }
  .task-meta { font-size: 11px; color: var(--muted); display: flex; justify-content: space-between; }
  .msg {
    padding: 12px 14px;
    border-radius: 10px;
    background: var(--panel);
    border: 1px solid var(--border);
    white-space: pre-wrap;
    line-height: 1.5;
    font-size: 14px;
  }
  .msg.user { background: #132a1c; border-color: #2c6e49; align-self: flex-end; max-width: 85%; }
  .msg.assistant { align-self: flex-start; max-width: 92%; }
  .composer {
    padding: 12px;
    border-top: 1px solid var(--border);
    background: var(--panel);
    display: flex;
    gap: 8px;
    align-items: flex-end;
  }
  .composer textarea { flex: 1; min-height: 54px; max-height: 160px; resize: vertical; }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
    font-size: 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .card pre {
    background: #040b07;
    padding: 8px;
    border-radius: 6px;
    overflow-x: auto;
    font-family: Consolas, monospace;
    font-size: 11px;
    max-height: 180px;
  }
  .row { display: flex; gap: 6px; align-items: center; }
  .muted { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
  <aside>
    <div class="header">
      <div class="brand"><span>⚜</span> DOOM <span>⚜</span></div>
      <button class="gold" onclick="newTask()">+ Task</button>
    </div>
    <div style="padding:10px 12px; border-bottom:1px solid var(--border); display:flex; flex-direction:column; gap:6px;">
      <input id="wsInput" placeholder="Workspace path..." />
      <div class="row">
        <button style="flex:1" onclick="switchWorkspace()">Set Workspace</button>
      </div>
      <input id="searchInput" placeholder="Search tasks..." oninput="loadTasks()" />
    </div>
    <div class="scroll" id="taskList"></div>
  </aside>

  <main style="display:flex; flex-direction:column; overflow:hidden;">
    <div class="header">
      <div>
        <strong id="activeTaskTitle">Select or create a task</strong>
        <div class="muted" id="activeWorkspace"></div>
      </div>
      <div class="row">
        <select id="modelSelect"></select>
        <button class="gold" onclick="runCouncil()">Council</button>
      </div>
    </div>
    <div class="scroll" id="messages"></div>
    <div class="composer">
      <textarea id="promptInput" placeholder="Issue a decree to DOOM... (Ctrl+Enter to send)"></textarea>
      <button class="primary" onclick="sendPrompt()">Execute</button>
    </div>
  </main>

  <section class="right">
    <div class="header">
      <strong>Status & Approvals</strong>
      <span class="badge" id="doomState">IDLE</span>
    </div>
    <div class="scroll">
      <div class="muted">System Telemetry</div>
      <div id="sysCard" class="card"></div>
      <div class="muted" style="margin-top:8px;">Pending Approvals</div>
      <div id="approvalsList" style="display:flex; flex-direction:column; gap:8px;"></div>
      <div class="muted" style="margin-top:8px;">Activity & Tools</div>
      <div id="activityList" style="display:flex; flex-direction:column; gap:8px;"></div>
      <div class="muted" style="margin-top:8px;">Artifacts</div>
      <div id="artifactsList" style="display:flex; flex-direction:column; gap:8px;"></div>
    </div>
  </section>

<script>
let currentTaskId = null;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts
  });
  return res.json();
}

async function refreshStatus() {
  const s = await api('/api/status');
  document.getElementById('activeWorkspace').textContent = s.workspace;
  document.getElementById('wsInput').value = s.workspace;
  document.getElementById('doomState').textContent = s.status.label;
}

async function loadModels() {
  const data = await api('/api/models');
  const sel = document.getElementById('modelSelect');
  sel.innerHTML = '';
  const autoOpt = document.createElement('option');
  autoOpt.value = 'auto';
  autoOpt.textContent = 'auto (' + (data.current || 'default') + ')';
  sel.appendChild(autoOpt);
  for (const m of (data.models || [])) {
    const o = document.createElement('option');
    o.value = m;
    o.textContent = m;
    if (m === data.current && data.mode !== 'auto') o.selected = true;
    sel.appendChild(o);
  }
}

async function loadTasks() {
  const q = document.getElementById('searchInput').value || '';
  const data = await api('/api/tasks?q=' + encodeURIComponent(q));
  const list = document.getElementById('taskList');
  list.innerHTML = '';
  for (const t of data.tasks || []) {
    const div = document.createElement('div');
    div.className = 'task-item' + (t.id === currentTaskId ? ' active' : '');
    div.onclick = () => selectTask(t.id);
    div.innerHTML = `
      <div>${t.pinned ? '📌 ' : ''}${escapeHtml(t.title)}</div>
      <div class="task-meta">
        <span>${t.status}</span>
        <span>
          <a href="#" onclick="event.stopPropagation(); togglePin('${t.id}', ${t.pinned ? 0 : 1})" style="color:var(--gold)">Pin</a> ·
          <a href="#" onclick="event.stopPropagation(); archiveTask('${t.id}')" style="color:var(--muted)">Archive</a>
        </span>
      </div>`;
    list.appendChild(div);
  }
}

async function newTask() {
  const res = await api('/api/tasks', {
    method: 'POST',
    body: JSON.stringify({ title: 'New Decree', model: document.getElementById('modelSelect').value })
  });
  currentTaskId = res.task.id;
  await loadTasks();
  await selectTask(currentTaskId);
}

async function selectTask(id) {
  currentTaskId = id;
  const data = await api('/api/tasks/' + id);
  document.getElementById('activeTaskTitle').textContent = data.task ? data.task.title : 'Task';
  const msgBox = document.getElementById('messages');
  msgBox.innerHTML = '';
  for (const m of (data.messages || [])) {
    const d = document.createElement('div');
    d.className = 'msg ' + m.role;
    d.textContent = m.content;
    msgBox.appendChild(d);
  }
  msgBox.scrollTop = msgBox.scrollHeight;

  const actBox = document.getElementById('activityList');
  actBox.innerHTML = '';
  for (const a of (data.activities || [])) {
    const c = document.createElement('div');
    c.className = 'card';
    c.innerHTML = `<strong>${escapeHtml(a.title)}</strong><div class="muted">${a.kind} · ${a.status}</div>` +
      (a.detail ? `<pre>${escapeHtml(a.detail)}</pre>` : '');
    actBox.appendChild(c);
  }

  const appBox = document.getElementById('approvalsList');
  appBox.innerHTML = '';
  for (const ap of (data.approvals || []).filter(x => x.decision === 'pending')) {
    const c = document.createElement('div');
    c.className = 'card';
    c.innerHTML = `
      <strong>${escapeHtml(ap.action_type)}: ${escapeHtml(ap.target)}</strong>
      <pre>${escapeHtml(ap.summary || '')}</pre>
      <div class="row">
        <button class="primary" onclick="decideApproval('${ap.id}', 'approved')">Approve</button>
        <button class="danger" onclick="decideApproval('${ap.id}', 'denied')">Deny</button>
      </div>`;
    appBox.appendChild(c);
  }

  const artBox = document.getElementById('artifactsList');
  artBox.innerHTML = '';
  for (const art of (data.artifacts || [])) {
    const c = document.createElement('div');
    c.className = 'card';
    c.innerHTML = `<strong>${escapeHtml(art.title)}</strong><div class="muted">${art.kind}: ${escapeHtml(art.path_or_url)}</div>`;
    artBox.appendChild(c);
  }
  await loadTasks();
}

async function sendPrompt() {
  const input = document.getElementById('promptInput');
  const prompt = input.value.trim();
  if (!prompt) return;
  if (!currentTaskId) await newTask();
  input.value = '';
  await api('/api/chat', {
    method: 'POST',
    body: JSON.stringify({
      task_id: currentTaskId,
      prompt,
      model: document.getElementById('modelSelect').value
    })
  });
  await refreshStatus();
  await selectTask(currentTaskId);
}

async function runCouncil() {
  const prompt = document.getElementById('promptInput').value.trim();
  if (!prompt) return alert('Enter a prompt first.');
  if (!currentTaskId) await newTask();
  document.getElementById('promptInput').value = '';
  await api('/api/council', {
    method: 'POST',
    body: JSON.stringify({ task_id: currentTaskId, prompt })
  });
  await refreshStatus();
  await selectTask(currentTaskId);
}

async function decideApproval(id, decision) {
  await api('/api/approvals/' + id, {
    method: 'POST',
    body: JSON.stringify({ decision })
  });
  if (currentTaskId) await selectTask(currentTaskId);
}

async function togglePin(id, pinned) {
  await api('/api/tasks/' + id + '/pin', { method: 'POST', body: JSON.stringify({ pinned: !!pinned }) });
  await loadTasks();
}

async function archiveTask(id) {
  await api('/api/tasks/' + id + '/archive', { method: 'POST', body: '{}' });
  if (currentTaskId === id) currentTaskId = null;
  await loadTasks();
}

async function switchWorkspace() {
  const path = document.getElementById('wsInput').value.trim();
  if (!path) return;
  const res = await api('/api/workspace', { method: 'POST', body: JSON.stringify({ path }) });
  if (res.error) return alert(res.error);
  currentTaskId = null;
  await refreshStatus();
  await loadTasks();
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

document.getElementById('promptInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) sendPrompt();
});

async function loadSystemTelemetry() {
  try {
    const sys = await api('/api/system');
    const sc = document.getElementById('sysCard');
    sc.innerHTML = `<strong>${escapeHtml(sys.os || '')}</strong><div class="muted">RAM: ${sys.ram_used_pct ?? 'N/A'}% · Disk: ${sys.disk_used_pct ?? 'N/A'}% (${sys.disk_free_gb ?? '?'} GB free)</div>`;
  } catch (e) {}
}

(async () => {
  await refreshStatus();
  await loadModels();
  await loadTasks();
  await loadSystemTelemetry();
})();
</script>
</body>
</html>
"""


class DoomWebContext:
    """Shared server state backing HTTP API handlers."""

    def __init__(
        self,
        store: DoomStore,
        client: OllamaClient,
        agent_core: DoomAgentCore,
        toolkit: DoomToolkit,
        status_tracker: DoomStatusTracker,
    ):
        self.store = store
        self.client = client
        self.agent_core = agent_core
        self.toolkit = toolkit
        self.status_tracker = status_tracker


def create_web_handler(ctx: DoomWebContext):
    """Builds a request handler bound to DoomWebContext."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # silence noisy HTTP access logs

        def _send_json(self, payload: dict[str, Any], code: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
                return data if isinstance(data, dict) else {}
            except json.JSONDecodeError:
                return {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                html = WEB_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/api/status":
                self._send_json({
                    "workspace": str(ctx.toolkit.root),
                    "model": ctx.client.model_name,
                    "ollama_running": ctx.client.is_running(timeout=1.0),
                    "status": ctx.status_tracker.to_dict(),
                })
                return

            if path == "/api/models":
                self._send_json({
                    "models": ctx.client.get_installed_models(),
                    "current": ctx.client.model_name,
                    "mode": ctx.agent_core.config.get("model_mode", "auto"),
                })
                return

            if path == "/api/workspaces":
                self._send_json({"workspaces": ctx.store.workspaces()})
                return

            if path == "/api/tasks":
                q = (qs.get("q") or [""])[0].strip()
                tasks = (
                    ctx.store.search_tasks(ctx.toolkit.root, q)
                    if q
                    else ctx.store.recent_tasks(ctx.toolkit.root)
                )
                self._send_json({"tasks": tasks})
                return

            if path.startswith("/api/tasks/"):
                task_id = path.split("/")[3]
                task = ctx.store.get_task(task_id)
                if not task:
                    self._send_json({"error": "Task not found"}, 404)
                    return
                self._send_json({
                    "task": task,
                    "messages": ctx.store.messages(task_id),
                    "activities": ctx.store.activities(task_id),
                    "approvals": ctx.store.approvals(task_id),
                    "artifacts": ctx.store.artifacts(task_id),
                })
                return

            if path == "/api/approvals":
                task_id = (qs.get("task_id") or [None])[0]
                self._send_json({"approvals": ctx.store.approvals(task_id)})
                return

            if path == "/api/artifacts":
                task_id = (qs.get("task_id") or [None])[0]
                self._send_json({"artifacts": ctx.store.artifacts(task_id)})
                return

            if path == "/api/system":
                self._send_json(get_system_metrics(ctx.toolkit.root))
                return

            self._send_json({"error": "Not found"}, 404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            data = self._read_json()

            if path == "/api/workspace":
                target = Path(str(data.get("path", "")).strip()).expanduser()
                if not target.is_dir():
                    self._send_json({"error": f"Directory not found: {target}"}, 400)
                    return
                resolved = target.resolve()
                ctx.toolkit.set_workspace(resolved)
                ctx.agent_core.set_workspace(resolved)
                ws = ctx.store.workspace(resolved)
                self._send_json({"workspace": ws})
                return

            if path == "/api/tasks":
                title = str(data.get("title") or "New Decree")
                model = str(data.get("model") or "auto")
                task = ctx.store.create_task(ctx.toolkit.root, title, model)
                self._send_json({"task": task})
                return

            if path.startswith("/api/tasks/") and path.endswith("/pin"):
                task_id = path.split("/")[3]
                ctx.store.update_task(task_id, pinned=1 if data.get("pinned") else 0)
                self._send_json({"ok": True})
                return

            if path.startswith("/api/tasks/") and path.endswith("/rename"):
                task_id = path.split("/")[3]
                title = str(data.get("title") or "").strip()
                if title:
                    ctx.store.update_task(task_id, title=title)
                self._send_json({"ok": True})
                return

            if path.startswith("/api/tasks/") and path.endswith("/archive"):
                task_id = path.split("/")[3]
                ctx.store.update_task(task_id, status="archived")
                self._send_json({"ok": True})
                return

            if path.startswith("/api/approvals/"):
                app_id = path.split("/")[3]
                decision = str(data.get("decision", "")).lower()
                feedback = str(data.get("feedback", ""))
                item = ctx.store.approval(app_id)
                if not item:
                    self._send_json({"error": "Approval not found"}, 404)
                    return
                if decision not in {"approved", "denied"}:
                    self._send_json({"error": "decision must be approved or denied"}, 400)
                    return
                ctx.store.decide_approval(app_id, decision, feedback)
                result_text = ""
                if decision == "approved":
                    args = json.loads(item.get("arguments_json") or "{}")
                    result_text = ctx.toolkit.execute(item["action_type"], args)
                    ctx.store.add_activity(
                        item["run_id"],
                        item["action_type"],
                        f"Approved: {item['target']}",
                        result_text,
                        "success" if not result_text.startswith("Error") else "error",
                    )
                    if item["action_type"] in {"write_file", "edit_file"}:
                        ctx.store.add_artifact(
                            item["task_id"], "file", item["target"], item["target"]
                        )
                self._send_json({"ok": True, "result": result_text})
                return

            if path == "/api/council":
                prompt = str(data.get("prompt") or "").strip()
                task_id = str(data.get("task_id") or "")
                if not task_id:
                    task_id = ctx.store.create_task(ctx.toolkit.root, prompt[:80])["id"]
                ctx.store.add_message(task_id, "user", f"/council {prompt}")
                ctx.status_tracker.set_state("council")
                run_id = ctx.store.start_run(task_id, "council")
                from main import DOOM_PALETTES

                answer = ctx.agent_core.run_council(prompt, DOOM_PALETTES["latveria"])
                if not answer:
                    answer = "Council requires at least two installed Ollama models."
                ctx.store.add_message(task_id, "assistant", answer, "council")
                ctx.store.finish_run(run_id, task_id, "ready")
                ctx.status_tracker.record_council()
                ctx.status_tracker.set_state("victorious")
                self._send_json({"task_id": task_id, "response": answer})
                return

            if path == "/api/chat":
                prompt = str(data.get("prompt") or "").strip()
                if not prompt:
                    self._send_json({"error": "prompt is required"}, 400)
                    return
                task_id = str(data.get("task_id") or "")
                if not task_id:
                    task_id = ctx.store.create_task(ctx.toolkit.root, prompt[:80])["id"]
                else:
                    t = ctx.store.get_task(task_id)
                    if t and t.get("title") == "New Decree":
                        ctx.store.update_task(task_id, title=prompt[:80])

                requested_model = str(data.get("model") or "auto")
                if requested_model == "auto":
                    ctx.agent_core.select_model(prompt)
                else:
                    ctx.client.model_name = requested_model

                ctx.store.add_message(task_id, "user", prompt)
                run_id = ctx.store.start_run(task_id, ctx.client.model_name)
                ctx.status_tracker.set_state("reasoning")

                history = [
                    {"role": m["role"], "content": m["content"]}
                    for m in ctx.store.messages(task_id)
                ]
                schemas = DoomToolkit.get_schemas()
                resp = ctx.client.chat_with_tools(history, schemas)
                assistant_text = resp.get("content", "")
                tool_calls = resp.get("tool_calls", [])

                for tc in tool_calls:
                    tname = tc["name"]
                    targs = tc["arguments"]
                    target = str(targs.get("path") or targs.get("command") or targs.get("query") or tname)
                    policy = ctx.agent_core.resolve_policy(tname)
                    if tname in NEEDS_APPROVAL and not ctx.agent_core.yolo and policy != "allow":
                        summary = target
                        if tname == "write_file":
                            summary = build_unified_diff(
                                ctx.toolkit.root / target,
                                str(targs.get("content", "")),
                                target,
                            ) or f"Write {target}"
                        elif tname == "edit_file":
                            summary = f"- {targs.get('old_string', '')}\n+ {targs.get('new_string', '')}"
                        ctx.store.create_approval(run_id, tname, target, summary, targs)
                        ctx.store.add_activity(
                            run_id, tname, f"Pending approval: {target}", summary, "pending"
                        )
                    elif policy != "deny":
                        res = ctx.toolkit.execute(tname, targs)
                        ctx.store.add_activity(
                            run_id,
                            tname,
                            f"{tname}: {target}",
                            res,
                            "success" if not res.startswith("Error") else "error",
                        )

                if not assistant_text and tool_calls:
                    assistant_text = "Proposed tool actions queued for review in the Approvals/Activity panel."
                elif not assistant_text and resp.get("error"):
                    assistant_text = f"Ollama error: {resp['error']}"

                ctx.store.add_message(task_id, "assistant", assistant_text, ctx.client.model_name)
                ctx.store.finish_run(run_id, task_id, "ready")
                ctx.status_tracker.set_state("victorious")
                self._send_json({
                    "task_id": task_id,
                    "response": assistant_text,
                    "model": ctx.client.model_name,
                })
                return

            self._send_json({"error": "Not found"}, 404)

    return Handler


def start_web_server(
    ctx: DoomWebContext,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    block: bool = True,
) -> ThreadingHTTPServer:
    """Starts DOOM's local Web Dashboard HTTP server."""
    server = ThreadingHTTPServer((host, port), create_web_handler(ctx))
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    if block:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    else:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
    return server
