"""Desktop PC control, app/web shortcuts, media keys, battery, and screen capture for DOOM."""

from __future__ import annotations

import ctypes
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from typing import Any

from system_tools import open_target


APP_AND_SITE_ALIASES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "reddit": "https://www.reddit.com",
    "spotify": "spotify:" if sys.platform == "win32" else "spotify",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "explorer": "explorer",
    "file explorer": "explorer",
    "files": "explorer",
    "terminal": "wt" if sys.platform == "win32" else "gnome-terminal",
    "cmd": "cmd",
    "powershell": "powershell",
    "settings": "ms-settings:" if sys.platform == "win32" else "gnome-control-center",
    "task manager": "taskmgr",
    "discord": "discord:",
    "whatsapp": "whatsapp:",
}

WIN_VK_MEDIA = {
    "mute": 0xAD,
    "unmute": 0xAD,
    "volume_down": 0xAE,
    "down": 0xAE,
    "volume_up": 0xAF,
    "up": 0xAF,
    "next": 0xB0,
    "next_track": 0xB0,
    "prev": 0xB1,
    "previous": 0xB1,
    "prev_track": 0xB1,
    "stop": 0xB2,
    "play_pause": 0xB3,
    "play": 0xB3,
    "pause": 0xB3,
}


def smart_open(target: str, workspace_root: Path | None = None) -> str:
    """Opens apps, websites, files, or folders using friendly aliases."""
    raw = str(target).strip()
    if not raw:
        return "Error: target is required."
    low = raw.lower().strip(" .'\"")
    if low in APP_AND_SITE_ALIASES:
        mapped = APP_AND_SITE_ALIASES[low]
        return open_target(mapped, workspace_root=workspace_root)
    if "." in raw and " " not in raw and not raw.startswith(("http://", "https://")):
        candidate = (workspace_root / raw) if workspace_root else Path(raw)
        if not candidate.exists():
            return open_target("https://" + raw, workspace_root=workspace_root)
    return open_target(raw, workspace_root=workspace_root)


def search_web_browser(query: str, site: str = "google") -> str:
    """Opens a live search in the user's default browser (Google or YouTube)."""
    q = urllib.parse.quote_plus(query.strip())
    if site.lower() == "youtube":
        url = f"https://www.youtube.com/results?search_query={q}"
    else:
        url = f"https://www.google.com/search?q={q}"
    return open_target(url)


def media_control(action: str, steps: int = 2) -> str:
    """Controls system audio volume or media playback across Windows, macOS, and Linux."""
    act = action.strip().lower().replace(" ", "_").replace("-", "_")
    if act not in WIN_VK_MEDIA:
        return f"Error: unsupported media action '{action}'. Use up, down, mute, play_pause, next, prev."

    if sys.platform == "win32":
        vk = WIN_VK_MEDIA[act]
        repeat = max(1, min(int(steps), 15)) if act in {"volume_up", "up", "volume_down", "down"} else 1
        try:
            u32 = ctypes.windll.user32
            for _ in range(repeat):
                u32.keybd_event(vk, 0, 0, 0)
                u32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
            return f"Media command executed: {act}"
        except Exception as exc:
            return f"Error sending media key: {exc}"

    if sys.platform == "darwin":
        scripts = {
            "mute": "set volume with output muted true",
            "unmute": "set volume with output muted false",
            "volume_up": "set volume output volume ((output volume of (get volume settings)) + 10)",
            "up": "set volume output volume ((output volume of (get volume settings)) + 10)",
            "volume_down": "set volume output volume ((output volume of (get volume settings)) - 10)",
            "down": "set volume output volume ((output volume of (get volume settings)) - 10)",
        }
        sc = scripts.get(act)
        if sc:
            subprocess.run(["osascript", "-e", sc], capture_output=True)
            return f"Media command executed: {act}"
        return f"Media action '{act}' requires media key permissions on macOS."

    # Linux fallback
    if act in {"volume_up", "up"} and shutil.which("pactl"):
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"], capture_output=True)
        return "Volume increased."
    if act in {"volume_down", "down"} and shutil.which("pactl"):
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"], capture_output=True)
        return "Volume decreased."
    if act in {"mute", "unmute"} and shutil.which("pactl"):
        subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], capture_output=True)
        return "Audio mute toggled."
    if shutil.which("playerctl"):
        pc_map = {"play_pause": "play-pause", "play": "play-pause", "pause": "play-pause", "next": "next", "prev": "previous", "previous": "previous"}
        if act in pc_map:
            subprocess.run(["playerctl", pc_map[act]], capture_output=True)
            return f"Media command executed: {act}"
    return "Error: no supported audio/media control utility found."


def get_battery_status() -> str:
    """Returns battery charge percentage and AC power status."""
    if sys.platform == "win32":
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_ubyte),
                ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        st = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            pct = st.BatteryLifePercent
            ac = "Plugged in (AC)" if st.ACLineStatus == 1 else "On Battery"
            if pct == 255 or st.BatteryFlag == 128:
                return f"Power: {ac} (Desktop / No Battery detected)"
            return f"Battery: {pct}% ({ac})"
        return "Battery status unavailable."

    if sys.platform == "darwin":
        res = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True)
        return res.stdout.strip() or "Battery status unavailable."

    for supply in Path("/sys/class/power_supply").glob("BAT*"):
        cap = supply / "capacity"
        stat = supply / "status"
        if cap.exists():
            p = cap.read_text().strip()
            s = stat.read_text().strip() if stat.exists() else "Unknown"
            return f"Battery: {p}% ({s})"
    return "Power: AC / No battery detected."


def get_active_window_title() -> str:
    """Returns the title of the currently focused desktop window."""
    if sys.platform == "win32":
        try:
            u32 = ctypes.windll.user32
            hwnd = u32.GetForegroundWindow()
            length = u32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                u32.GetWindowTextW(hwnd, buf, length + 1)
                return buf.value
        except Exception:
            pass
    return ""


def desktop_action(action: str) -> str:
    """Executes quick desktop actions (minimize_all, lock_screen)."""
    act = action.strip().lower()
    if sys.platform == "win32":
        if act == "lock_screen":
            ctypes.windll.user32.LockWorkStation()
            return "Workstation locked."
        if act == "minimize_all":
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", "(New-Object -ComObject Shell.Application).MinimizeAll()"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "Minimized all windows."
    elif sys.platform == "darwin" and act == "lock_screen":
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
        return "Display locked/sleeping."
    elif act == "lock_screen" and shutil.which("loginctl"):
        subprocess.run(["loginctl", "lock-session"], capture_output=True)
        return "Session locked."
    return f"Action '{action}' is not supported on this OS."


def capture_screenshot(output_dir: Path | None = None) -> tuple[bool, str]:
    """Captures the primary display to a PNG file without external packages."""
    dest_dir = Path(output_dir) if output_dir else Path(tempfile.gettempdir())
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        dest_dir = Path(tempfile.gettempdir())
    out_file = dest_dir / f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"

    if sys.platform == "win32":
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "Add-Type -AssemblyName System.Drawing; "
            "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
            f"$bmp.Save('{str(out_file)}', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()"
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and out_file.exists():
            return True, str(out_file)
        return False, (res.stderr or "Failed to capture Windows screenshot").strip()

    if sys.platform == "darwin":
        res = subprocess.run(["screencapture", "-x", str(out_file)], capture_output=True, text=True, timeout=10)
        return (out_file.exists(), str(out_file) if out_file.exists() else res.stderr)

    for cmd in (["gnome-screenshot", "-f", str(out_file)], ["scrot", str(out_file)], ["import", "-window", "root", str(out_file)]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True, timeout=10)
            if out_file.exists():
                return True, str(out_file)
    return False, "No screenshot tool available (install gnome-screenshot, scrot, or Pillow)."


def analyze_screen(
    question: str = "Describe what is on my screen and highlight any errors or key info.",
    ollama_client: Any = None,
    screenshot_dir: Path | None = None,
) -> str:
    """Captures the screen and inspects it via an Ollama vision model (or active window fallback)."""
    ok, path_or_err = capture_screenshot(screenshot_dir)
    if not ok:
        return f"Screenshot failed: {path_or_err}"

    win_title = get_active_window_title()
    header = f"Screenshot saved: {path_or_err}" + (f" | Active window: {win_title}" if win_title else "")

    if ollama_client and hasattr(ollama_client, "get_installed_models"):
        models = ollama_client.get_installed_models()
        vision_model = next(
            (m for m in models if any(v in m.lower() for v in ("vl", "vision", "llava", "minicpm-v", "moondream"))),
            None,
        )
        if vision_model and hasattr(ollama_client, "chat_with_image"):
            answer = ollama_client.chat_with_image(question, path_or_err, model_name=vision_model)
            return f"{header}\n\n[Vision ({vision_model})]:\n{answer}"

    return (
        f"{header}\n"
        "No local vision model detected (pull e.g. `ollama pull qwen2.5vl:3b` or `ollama pull llava` for full visual screen reading)."
    )
