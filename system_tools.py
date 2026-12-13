"""Cross-platform OS, desktop, clipboard, notification, and telemetry tools for DOOM."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any


def clipboard_read() -> str:
    """Reads text from the OS clipboard cleanly on Windows, macOS, and Linux."""
    if sys.platform == "win32":
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.GetClipboardData.restype = ctypes.c_void_p
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        opened = False
        ptr = None
        handle = None
        try:
            opened = bool(u32.OpenClipboard(None))
            if not opened:
                return "Error: could not open Windows clipboard."
            handle = u32.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle:
                return ""
            ptr = k32.GlobalLock(handle)
            if not ptr:
                return ""
            return ctypes.wstring_at(ptr)
        except Exception as exc:
            return f"Error reading clipboard: {exc}"
        finally:
            if ptr and handle:
                try:
                    k32.GlobalUnlock(handle)
                except Exception:
                    pass
            if opened:
                try:
                    u32.CloseClipboard()
                except Exception:
                    pass

    if sys.platform == "darwin":
        try:
            res = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
            return res.stdout
        except Exception as exc:
            return f"Error reading clipboard: {exc}"

    for cmd in (["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"], ["wl-paste"]):
        if shutil.which(cmd[0]):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if res.returncode == 0:
                    return res.stdout
            except Exception:
                continue
    return "Error: no clipboard utility found (install xclip, xsel, or wl-clipboard)."


def clipboard_write(text: str) -> str:
    """Copies text to the OS clipboard cleanly on Windows, macOS, and Linux."""
    content = str(text)
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["clip.exe"],
                input=content,
                text=True,
                encoding="utf-16le",
                timeout=5,
                check=True,
            )
            return f"Copied {len(content)} chars to clipboard."
        except Exception:
            try:
                subprocess.run(["clip.exe"], input=content, text=True, timeout=5, check=True)
                return f"Copied {len(content)} chars to clipboard."
            except Exception as exc:
                return f"Error writing clipboard: {exc}"

    if sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=content, text=True, timeout=5, check=True)
            return f"Copied {len(content)} chars to clipboard."
        except Exception as exc:
            return f"Error writing clipboard: {exc}"

    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"], ["wl-copy"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=content, text=True, timeout=5, check=True)
                return f"Copied {len(content)} chars to clipboard."
            except Exception:
                continue
    return "Error: no clipboard utility found (install xclip, xsel, or wl-clipboard)."


def open_target(target: str, workspace_root: Path | None = None) -> str:
    """Opens a URL, local file, folder, or desktop application."""
    raw = str(target).strip()
    if not raw:
        return "Error: target is required."

    if raw.startswith(("http://", "https://")):
        try:
            webbrowser.open(raw)
            return f"Opened URL in browser: {raw}"
        except Exception as exc:
            return f"Error opening URL '{raw}': {exc}"

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute() and workspace_root:
        ws_path = (workspace_root / raw).resolve()
        if ws_path.exists():
            candidate = ws_path

    try:
        if sys.platform == "win32":
            if candidate.exists():
                os.startfile(str(candidate))
                return f"Opened path: {candidate}"
            # Launch named desktop app via cmd start (e.g. notepad, calc, code)
            subprocess.Popen(
                ["cmd", "/c", "start", "", raw],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"Launched application/target: {raw}"
        if sys.platform == "darwin":
            subprocess.Popen(
                ["open", str(candidate) if candidate.exists() else raw],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"Opened: {raw}"
        subprocess.Popen(
            ["xdg-open", str(candidate) if candidate.exists() else raw],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return f"Opened: {raw}"
    except Exception as exc:
        return f"Error opening '{raw}': {exc}"


def notify_user(title: str, message: str) -> str:
    """Sends a native desktop notification (best-effort, non-blocking)."""
    t = str(title or "DOOM").replace("'", " ").replace('"', " ")[:80]
    m = str(message or "").replace("'", " ").replace('"', " ")[:220]

    try:
        if sys.platform == "win32":
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                f"$n.BalloonTipTitle = '{t}'; "
                f"$n.BalloonTipText = '{m}'; "
                "$n.Visible = $true; "
                "$n.ShowBalloonTip(4000); "
                "Start-Sleep -Milliseconds 1200; "
                "$n.Dispose()"
            )
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return f"Notification dispatched: {title} — {message}"
        if sys.platform == "darwin":
            subprocess.Popen(
                ["osascript", "-e", f'display notification "{m}" with title "{t}"'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"Notification dispatched: {title} — {message}"
        if shutil.which("notify-send"):
            subprocess.Popen(
                ["notify-send", t, m],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return f"Notification dispatched: {title} — {message}"
    except Exception:
        pass
    return f"[ALERT] {title}: {message}"


def _windows_memory_stats() -> tuple[int, int]:
    """Returns (total_mb, avail_mb) on Windows via GlobalMemoryStatusEx."""
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    mb = 1024 * 1024
    return int(stat.ullTotalPhys // mb), int(stat.ullAvailPhys // mb)


def get_system_metrics(workspace_root: Path | None = None) -> dict[str, Any]:
    """Collects cross-platform OS, CPU, memory, and disk telemetry with zero extra packages."""
    root = Path(workspace_root or Path.cwd()).resolve()
    disk = shutil.disk_usage(root)
    gb = 1024 ** 3
    info: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_cores": os.cpu_count() or 1,
        "disk_total_gb": round(disk.total / gb, 1),
        "disk_free_gb": round(disk.free / gb, 1),
        "disk_used_pct": round((disk.used / disk.total) * 100, 1) if disk.total else 0.0,
        "ram_total_mb": None,
        "ram_used_pct": None,
        "cpu_load": None,
    }

    if sys.platform == "win32":
        try:
            total_mb, avail_mb = _windows_memory_stats()
            used_mb = max(0, total_mb - avail_mb)
            info["ram_total_mb"] = total_mb
            info["ram_free_mb"] = avail_mb
            info["ram_used_pct"] = round((used_mb / total_mb) * 100, 1) if total_mb else 0.0
        except Exception:
            pass
    else:
        try:
            if hasattr(os, "getloadavg"):
                info["cpu_load"] = round(os.getloadavg()[0], 2)
        except Exception:
            pass
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            try:
                vals: dict[str, int] = {}
                for line in meminfo.read_text().splitlines():
                    parts = line.split(":")
                    if len(parts) == 2:
                        num = parts[1].strip().split()[0]
                        if num.isdigit():
                            vals[parts[0]] = int(num)
                total_kb = vals.get("MemTotal", 0)
                avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
                if total_kb:
                    info["ram_total_mb"] = total_kb // 1024
                    info["ram_free_mb"] = avail_kb // 1024
                    info["ram_used_pct"] = round(((total_kb - avail_kb) / total_kb) * 100, 1)
            except Exception:
                pass

    return info


def format_system_metrics(workspace_root: Path | None = None) -> str:
    m = get_system_metrics(workspace_root)
    ram = (
        f"{m['ram_used_pct']}% used ({m.get('ram_free_mb', 0)} MB free / {m['ram_total_mb']} MB total)"
        if m.get("ram_total_mb")
        else "N/A"
    )
    lines = [
        f"OS: {m['os']} ({m['machine']})",
        f"Python: {m['python']} | CPU Cores: {m['cpu_cores']}"
        + (f" | Load(1m): {m['cpu_load']}" if m.get("cpu_load") is not None else ""),
        f"RAM: {ram}",
        f"Disk: {m['disk_used_pct']}% used ({m['disk_free_gb']} GB free / {m['disk_total_gb']} GB total)",
    ]
    return "\n".join(lines)


def list_running_processes(filter_name: str = "", limit: int = 25) -> str:
    """Lists active OS processes (optionally filtered by name)."""
    filt = filter_name.strip().lower()
    try:
        if sys.platform == "win32":
            res = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            rows = []
            for line in res.stdout.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 5:
                    name, pid, mem = parts[0], parts[1], parts[4]
                    if filt and filt not in name.lower():
                        continue
                    rows.append(f"{pid:>7}  {name:<30}  {mem}")
                if len(rows) >= limit:
                    break
            return "\n".join(rows) or "No matching processes found."
        res = subprocess.run(
            ["ps", "-eo", "pid,pcpu,pmem,comm", "--sort=-pcpu"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        lines = res.stdout.splitlines()
        out = [lines[0]] if lines else []
        for ln in lines[1:]:
            if filt and filt not in ln.lower():
                continue
            out.append(ln)
            if len(out) >= limit + 1:
                break
        return "\n".join(out) or "No matching processes found."
    except Exception as exc:
        return f"Error listing processes: {exc}"
