# ⚜ DOOM

```
  ⚜  ██████╗  ██████╗  ██████╗ ███╗   ███╗  ⚜
     ██╔══██╗██╔═══██╗██╔═══██╗████╗ ████║      ALL CODE BENDS TO DOOM
     ██║  ██║██║   ██║██║   ██║██╔████╔██║
     ██║  ██║██║   ██║██║   ██║██║╚██╔╝██║
     ██████╔╝╚██████╔╝╚██████╔╝██║ ╚═╝ ██║
     ╚═════╝  ╚═════╝  ╚═════╝ ╚═╝     ╚═╝

```

> **A sovereign, local-first AI coding companion powered by Ollama and MCP.**

**DOOM** is a terminal-based AI assistant built for privacy, zero cloud reliance, and complete local execution. Powered by local LLMs (like `qwen2.5-coder:3b`) via Ollama and extensible through the Model Context Protocol (MCP), DOOM operates directly inside your workspace with a Doctor Doom-themed CLI interface.

---

## ⚡ Features

* **100% Local Inference**: Runs entirely offline via [Ollama](https://ollama.com/), keeping your private source code strictly on your machine.
* **Model Context Protocol (MCP)**: Autonomous multi-step tool execution over JSON-RPC (e.g., SQLite query engines, external local tools) with robust fallback JSON parsing.
* **Doctor Doom Latverian CLI**: Customized terminal UX built with `rich`, featuring royal Latverian banners, styled diagnostics, syntax highlighting, and custom prompts (`doom@latveria:~#`).
* **Safety Snapshots & Undo**: Automatic file snapshots before applying modifications, allowing instant reverts via `/undo`.
* **Visual Diff Viewer**: Unified line-by-line colored diff inspection before saving or overwriting any code block.
* **Sandboxed Command Execution**: Built-in safety-checked command runner with user confirmation safeguards.
* **Session Persistence**: Save and restore complete chat sessions across tasks.

---

## 🛠️ Architecture

```
nexus/
├── main.py              # CLI loop, decree router, and autonomous MCP agent
├── ollama_client.py     # Ollama API streaming & tool-calling client
├── mcp_client.py        # Model Context Protocol (MCP) server manager
├── diff_viewer.py       # Syntax-highlighted unified diff generator
├── runner.py            # Guarded shell command execution engine
├── context.py           # Workspace indexing, file reading, and AST search
├── snapshots.py         # Versioning and snapshot rollback engine
├── storage.py           # Session serialization and persistent history
└── prompts.py           # System prompts and subagent persona definitions

```

---

## 🚀 Installation & Setup

### Prerequisites

1. **Python 3.10+** installed and available in PATH.
2. **[Ollama](https://ollama.com/)** running locally:
```bash
ollama pull qwen2.5-coder:3b
ollama run qwen2.5-coder:3b
```

---

### ⚡ One-Click Automated Quick Install

Clone the repository once to your machine, run the automated installer for your operating system, and the `doom` command will be globally available across all directories:

#### Windows (One-Click)
```cmd
git clone https://github.com/ZORO-CODE5/NEXUS.git doom
cd doom
install.bat
```
> Automatically verifies Python 3.10+, provisions `.venv`, installs all dependencies from `requirements.txt`, and registers the global `doom.cmd` launcher in `%LOCALAPPDATA%\Microsoft\WindowsApps` (in user PATH by default).

#### Linux & macOS (One-Click)
```bash
git clone https://github.com/ZORO-CODE5/NEXUS.git doom
cd doom
chmod +x install.sh
./install.sh
```
> Automatically creates `.venv`, installs requirements, links the global wrapper script to `~/.local/bin/doom`, and ensures `~/.local/bin` is exported in your shell configuration (`~/.bashrc` or `~/.zshrc`).

---

### 💻 Running DOOM Anywhere

Once installed, open any terminal inside any project folder on your machine and launch DOOM:

```bash
doom
```

To launch DOOM's local Web Dashboard (`http://127.0.0.1:8765`), enable voice replies, or run headless commands:

```bash
doom --web
doom --voice
doom --exec "!pytest -q" --yolo
```

### JARVIS Mode (Natural Language, Voice, Screen, Memory)

Speak or type everyday requests without special syntax:
- `"open youtube"`, `"search google for python asyncio"`, `"play synthwave on youtube"`
- `"volume up"`, `"mute"`, `"pause music"`, `"next track"`
- `"check battery"`, `"take a screenshot"`, `"what's on my screen"`
- `"remember I prefer dark mode"`, `"my name is Tony"`, `"what do you remember"`
- `"good morning"` / `/briefing`
- Launch `/voice talk` for continuous `"Hey DOOM ..."` wake-word voice control.

### Prompt & Decrees

```text
doom@latveria:~# /help

```

### Operational Commands

| Command | Arguments | Description |
| --- | --- | --- |
| `/help` | — | Display the full command protocol index |
| `/files` | — | List all tracked source files in current workspace |
| `/pwd` | — | Show the active workspace directory |
| `/cd` / `/workspace` | `<dir>` | Switch active workspace directory mid-session |
| `/read` | `<path>` | Render file contents with syntax highlighting |
| `/add` | `<path>` | Inject file contents into the active conversation buffer |
| `/save` | `<path>` | Preview diff and save the last generated code block |
| `/undo` | `<path> \| workspace` | Revert a file or whole workspace to its latest snapshot |
| `/snapshots` | `[path \| workspace]` | List file or workspace snapshots and timestamps |
| `/run` / `!<cmd>` | `<cmd>` | Execute a local shell command with approval & safety checks |
| `/bg` | `start \| list \| logs \| stop` | Manage background dev servers (`FastAPI`, `Flask`, `Vite`) |
| `/sys` | `[ps <filter>]` | Show live CPU, RAM, disk telemetry or processes |
| `/checkpoint` | `[msg]` | Save a full workspace snapshot (and optional git commit) |
| `/build` | `<task>` | Force autonomous build/edit/test mode |
| `/paste` | — | Enter multi-line block paste mode (`END` to submit) |
| `/btw` | `<question>` | Ask a side question without modifying history or files |
| `/plan` | `<task>` | Formulate a structured step-by-step implementation strategy |
| `/review` | `<path>` | Execute a 4-point security and quality code audit |
| `/fix` | `[path]` | Diagnose the last failed command or target file and repair it |
| `/research` | `<query>` | Search workspace symbols and analyze usage patterns |
| `/web` | `[query]` | Search the public web or launch the local Web UI (`--web`) |
| `/github` | `<args>` | Run GitHub CLI (`gh`) workflows in the active workspace |
| `/yolo` | — | Toggle session auto-approve for edits and shell commands |
| `/agent` | `status \| permission` | Inspect or set Agent Core approval policies |
| `/council` | `<task>` | Consult multiple installed models and synthesize |
| `/skills` / `/plugins` | — | List discovered skills, plugins, and custom commands |
| `/achievements` | — | View Latverian operational stats and unlocked milestones |
| `/subagent` | `list \| set <role>` | Switch agent persona (`default`, `architect`, `reviewer`, `debugger`) |
| `/model` | `list \| set \| auto` | List, pin, or enable task-aware automatic model routing |
| `/theme` / `/palette` | `list \| set <name>` | Change syntax theme or Latverian terminal palette |
| `/session` | `save \| load \| fork \| list` | Archive, restore, or fork named chat sessions |
| `/mcp` | `list \| call <tool> <args>` | Inspect active MCP servers or invoke tools manually |
| `/clear` | — | Purge conversational memory buffer and reset terminal |
| `/remember` | `<fact>` | Store a persistent personal fact across sessions |
| `/memory` | `[query]` | View stored user profile, facts, and notes |
| `/forget` | `<query>` | Delete matching personal facts or notes |
| `/briefing` | — | Generate DOOM's personal, system, git, and schedule briefing |
| `/screen` | `[question]` | Capture a screenshot or analyze your screen with AI vision |
| `/media` | `<up\|down\|mute\|play\|next\|prev>` | Control system volume and media playback |
| `/speak` | `[on\|off\|doom\|natural\|fast\|test]` | Toggle spoken Doctor Doom voice replies or vocal profile |
| `/voice` | `[talk\|test\|doom\|natural\|fast]` | Listen once via mic, run hands-free loop, or test Doctor Doom voice |
| `/exit` | — | Terminate active DOOM session |

---

## 🔌 MCP Server Configuration

To wire external tool servers into DOOM, configure `.doom/mcp_servers.json` in your project or home directory:

```json
{
  "mcpServers": {
    "sqlite": {
      "command": "python",
      "args": ["-m", "mcp_server_sqlite", "--db-path", "dev.db"]
    }
  }
}

```

Once defined, DOOM automatically detects available functions and can call them autonomously during chat turns.

## DOOM Agent Core

DOOM includes a Latverian Agent Core for autonomous task-to-model routing,
action approvals, and multi-model deliberation while preserving DOOM's terminal UI,
prompts, snapshots, MCP configuration, and streaming/directive execution model.

- `/model auto` enables task-aware model routing; `/model set <tag>` pins a model.
- `/agent status` displays policy; `/agent permission <read|search|mcp|write|shell|network> <allow|ask|deny>` changes a policy.
- `/council <prompt>` asks multiple installed Ollama models and synthesizes their answers.
- File writes, shell directives, and manually invoked MCP tools use the configured approval policy.
- Settings persist in `.doom/agent_core.json`.

The Council defaults to the first three installed Ollama models. To choose specific
models, set `council_models` in `.doom/agent_core.json` to an array of installed tags.

---

## 🏆 Hackathon Weapon Pack (Built-in Skills & Commands)

DOOM ships with global hackathon engineering skills in `.doom/skills/` and workflow slash commands in `.doom/commands/`:

- `/mvp <idea>` — Scaffold an entire working full-stack MVP (backend + SQLite seed data + polished frontend + `README.md`) and smoke-test endpoints.
- `/ui <request>` — Build or upgrade a sleek, responsive, offline-safe frontend UI.
- `/smoke` — Run syntax checks, tests, `bg_start` + `http_probe` live endpoint checks, and auto-repair failures.
- `/polish` — Audit and patch UX rough edges, missing error/empty states, and crash risks like a hackathon judge.
- `/pitch` — Generate a judge-ready `README.md` + timed 2-minute live demo script (`PITCH.md`).
- `/bg start <cmd>` / `/bg list` / `/bg logs <id>` / `/bg stop <id|all>` — Run and inspect local dev servers without blocking DOOM.