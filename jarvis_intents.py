"""Fast deterministic JARVIS intent router for DOOM.

Executes everyday desktop, media, memory, voice, screen, and briefing requests
in milliseconds without waiting for a local LLM to emit JSON tool schemas.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pc_control import (
    analyze_screen,
    capture_screenshot,
    desktop_action,
    get_battery_status,
    media_control,
    search_web_browser,
    smart_open,
)
from system_tools import clipboard_read, format_system_metrics

_CODING_HINTS = (
    "fix ",
    "refactor",
    "implement",
    "debug",
    "create ",
    "build ",
    "write ",
    "edit ",
    "explain ",
    "test ",
    "review ",
    " and ",
    " then ",
)


def _strip_polite_prefix(text: str) -> str:
    cleaned = (text or "").strip()
    patterns = (
        r"^(?:hey\s+doom|ok\s+doom|doom|jarvis|victor)[\s,.:;!?-]+",
        r"^(?:please|kindly|can you|could you|would you|will you)\s+",
    )
    changed = True
    while changed:
        changed = False
        for pat in patterns:
            updated = re.sub(pat, "", cleaned, count=1, flags=re.IGNORECASE).strip()
            if updated != cleaned:
                cleaned = updated
                changed = True
    return cleaned


def match_and_execute_intent(
    user_text: str,
    workspace_root: Path,
    memory: Any | None = None,
    ollama_client: Any | None = None,
    agent_core: Any | None = None,
    palette: Any | None = None,
    bg_manager: Any | None = None,
    voice_engine: Any | None = None,
) -> tuple[bool, str, bool | None]:
    """Match a natural-language JARVIS command and execute it immediately.

    Returns ``(handled, response_text, toggle_voice)`` where ``toggle_voice``
    is ``True`` (enable TTS), ``False`` (mute TTS), or ``None`` (unchanged).
    """
    raw = (user_text or "").strip()
    if not raw or raw.startswith("/") or raw.startswith("!"):
        return False, "", None

    cleaned = _strip_polite_prefix(raw)
    if not cleaned:
        return False, "", None
    lower = cleaned.lower().rstrip("!.?")
    lower_q = cleaned.lower().strip()

    # 1. Voice output toggles & Doctor Doom vocal profiles
    if re.match(
        r"^(?:(?:use|enable|switch to)\s+)?(?:doctor\s+doom|dr\.?\s*doom|doom(?:'s)?|armor)\s+voice$",
        lower,
    ):
        if voice_engine is not None and hasattr(voice_engine, "set_profile"):
            voice_engine.set_profile("doom")
        return True, "Iron mask resonance engaged. You hear the sovereign voice of Victor Von DOOM.", True

    if re.match(
        r"^(?:(?:use|enable|switch to)\s+)?(?:natural|normal|clean)\s+voice$",
        lower,
    ):
        if voice_engine is not None and hasattr(voice_engine, "set_profile"):
            voice_engine.set_profile("natural")
        return True, "DOOM addresses you without armor modulation.", True

    if re.match(r"^(?:test(?:\s+your)?\s+voice|speak to me|say something)$", lower):
        return True, "All code bends to DOOM. Kneel before the sovereign intellect of Latveria.", True

    if re.match(
        r"^(?:(?:speak|voice)(?:\s+mode)?\s+(?:on|enable|enabled)|(?:turn on|enable|start|unmute)\s+(?:voice|speaking))$",
        lower,
    ):
        return True, "DOOM's vocal synthesizer is now active. Attend to my decrees.", True

    if re.match(
        r"^(?:(?:speak|voice)(?:\s+mode)?\s+(?:off|disable|disabled)|(?:turn off|disable|stop|mute)\s+(?:voice|speaking)|be quiet|quiet mode)$",
        lower,
    ):
        return True, "Vocal output silenced. DOOM shall decree in text alone.", False

    # 2. Personal memory commands
    m = re.match(r"^(?:my name is|call me)\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m and memory is not None:
        name = m.group(1).strip().strip(".")
        if name and len(name) <= 60:
            memory.set_profile("name", name)
            return True, f"Very well, {name}. DOOM has inscribed your name into permanent memory.", None

    m = re.match(
        r"^(?:remember(?:\s+that)?|keep in mind(?:\s+that)?|don'?t forget(?:\s+that)?)\s+(.+)$",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m and memory is not None:
        fact = m.group(1).strip()
        if fact:
            res = memory.remember(fact)
            return True, f"So noted. {res}", None

    m = re.match(r"^(?:take a note|add note|note(?:\s+that)?)\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m and memory is not None:
        note = m.group(1).strip()
        if note:
            res = memory.add_note(note)
            return True, f"Recorded in DOOM's ledger. {res}", None

    m = re.match(r"^forget(?:\s+about)?\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m and memory is not None:
        query = m.group(1).strip()
        if query:
            res = memory.forget(query)
            return True, res, None

    if (
        re.match(
            r"^(?:what do you remember(?:\s+about me)?|show(?: my)? memory|recall memory|my memory|what are my notes|show notes)\??$",
            lower_q,
        )
        and memory is not None
    ):
        return True, memory.recall(), None

    # 3. Morning / status briefing
    if re.match(
        r"^(?:good morning|morning briefing|daily briefing|status report|brief me|briefing)$",
        lower,
    ):
        battery_text = get_battery_status()
        if memory is not None:
            briefing = memory.generate_briefing(
                workspace_root,
                battery_text=battery_text,
            )
            return True, briefing, None
        metrics = format_system_metrics(workspace_root)
        return True, f"DOOM Status Report:\n{battery_text}\n{metrics}", None

    # 4. Screen capture & vision analysis
    if re.match(
        r"^(?:what(?:'s| is) on(?: my| the)? screen|read(?: my| the)? screen|analyze(?: my| the)? screen|look at(?: my| the)? screen|describe(?: my| the)? screen)\??$",
        lower_q,
    ):
        shot_dir = workspace_root / ".doom" / "screenshots"
        result = analyze_screen(
            question="Describe what is currently visible on this screen concisely and accurately.",
            ollama_client=ollama_client,
            screenshot_dir=shot_dir,
        )
        return True, result, None

    if re.match(r"^(?:take(?: a)? screenshot|screenshot|capture(?: the)? screen)$", lower):
        shot_dir = workspace_root / ".doom" / "screenshots"
        ok, payload = capture_screenshot(shot_dir)
        if ok:
            return True, f"Screen state archived at `{payload}`.", None
        return True, f"Screenshot capture failed: {payload}", None

    # 5. Battery, system metrics, clipboard, desktop actions
    if re.match(r"^(?:check(?: the)? battery|battery(?: status| level)?|power status|how much battery(?: is left)?)\??$", lower_q):
        return True, get_battery_status(), None

    if re.match(r"^(?:system status|system info|system metrics|check system)\??$", lower_q):
        return True, format_system_metrics(workspace_root), None

    if re.match(r"^(?:read|show|what(?:'s| is) in|check)(?: the| my)? clipboard\??$", lower_q):
        return True, clipboard_read(), None

    if re.match(r"^(?:minimize all(?: windows)?|show desktop)$", lower):
        if agent_core is not None and not getattr(agent_core, "yolo", False):
            if not agent_core.approve("shell", "minimize all windows", palette):
                return True, "DOOM stayed his hand. Window minimization cancelled.", None
        return True, desktop_action("minimize_all"), None

    if re.match(r"^(?:lock(?: the)? screen|lock(?: my)? pc|lock computer|lock workstation)$", lower):
        if agent_core is not None and not getattr(agent_core, "yolo", False):
            if not agent_core.approve("shell", "lock workstation screen", palette):
                return True, "DOOM withheld execution. Workstation remains unlocked.", None
        return True, desktop_action("lock_screen"), None

    # 6. Media & volume controls
    media_patterns: list[tuple[str, str]] = [
        (r"^(?:volume up|turn up(?: the)? volume|increase volume|louder)$", "up"),
        (r"^(?:volume down|turn down(?: the)? volume|decrease volume|quieter)$", "down"),
        (r"^(?:mute|mute(?: the)? (?:audio|sound|volume))$", "mute"),
        (r"^(?:unmute|unmute(?: the)? (?:audio|sound|volume))$", "unmute"),
        (r"^(?:play(?:\s*/\s*|\s+)pause|pause(?:\s+(?:music|song|audio|video|media|playback))?|play\s+(?:music|song|media)|resume(?:\s+(?:music|song|audio|media|playback))?)$", "play_pause"),
        (r"^(?:next(?:\s+(?:track|song|music))?|skip(?:\s+(?:track|song))?)$", "next"),
        (r"^(?:prev(?:ious)?(?:\s+(?:track|song|music))?|last song)$", "prev"),
    ]
    for pat, action in media_patterns:
        if re.match(pat, lower):
            return True, media_control(action), None

    # 7. Web & YouTube browser search
    m = re.match(r"^(?:google|search google for|search web for|search for)\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m:
        query = m.group(1).strip()
        if query and not any(hint in query.lower() for hint in ("codebase", "in files", "in repo", "grep")):
            return True, search_web_browser(query, site="google"), None

    m = re.match(r"^(?:search youtube for|youtube)\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m:
        return True, search_web_browser(m.group(1).strip(), site="youtube"), None

    m = re.match(r"^play\s+(.+?)\s+on\s+youtube$", cleaned, flags=re.IGNORECASE)
    if m:
        return True, search_web_browser(m.group(1).strip(), site="youtube"), None

    # 9. Smart app / website launcher
    m = re.match(r"^(?:open|launch|start)\s+([a-zA-Z0-9 _.:/\\-]+)$", cleaned, flags=re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        target_l = f" {target.lower()} "
        if target and not any(hint in target_l for hint in _CODING_HINTS) and len(target.split()) <= 4:
            res = smart_open(target, workspace_root=workspace_root)
            return True, res, None

    return False, "", None
