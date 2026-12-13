"""Paste-aware, multi-line terminal input reader for DOOM (zero external dependencies)."""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any

from rich.console import Console
from rich.prompt import Prompt


def _read_windows_clipboard() -> str:
    """Safely reads Unicode text from the Windows clipboard via user32/kernel32."""
    if sys.platform != "win32":
        return ""
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    u32.GetClipboardData.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    opened = False
    locked_ptr = None
    handle = None
    try:
        opened = bool(u32.OpenClipboard(None))
        if not opened:
            return ""
        handle = u32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return ""
        locked_ptr = k32.GlobalLock(handle)
        if not locked_ptr:
            return ""
        text = ctypes.wstring_at(locked_ptr)
        return text.replace("\r\n", "\n").replace("\r", "\n")
    except Exception:
        return ""
    finally:
        if locked_ptr and handle:
            try:
                k32.GlobalUnlock(handle)
            except Exception:
                pass
        if opened:
            try:
                u32.CloseClipboard()
            except Exception:
                pass


def _paste_burst_pending_win(msvcrt_mod: Any, window_sec: float = 0.03) -> bool:
    """Checks briefly whether more characters are immediately arriving from a clipboard paste."""
    if msvcrt_mod.kbhit():
        return True
    deadline = time.monotonic() + window_sec
    while time.monotonic() < deadline:
        time.sleep(0.002)
        if msvcrt_mod.kbhit():
            return True
    return False


def _replace_single_line(chars: list[str], new_text: str) -> None:
    """Erases current single-line terminal input and displays new_text."""
    if any(c == "\n" for c in chars):
        return
    erased = len(chars)
    chars.clear()
    chars.extend(new_text.replace("\n", " "))
    sys.stdout.write("\b \b" * erased + "".join(chars))
    sys.stdout.flush()


def _should_continue_multiline(chars: list[str]) -> bool:
    """Detects explicit manual multi-line continuations (trailing backslash or unclosed triple quotes)."""
    text = "".join(chars)
    if text.endswith("\\"):
        return True
    stripped = text.lstrip()
    if stripped.startswith('"""') and stripped.count('"""') == 1:
        return True
    return False


def _finalize_text(chars: list[str]) -> str:
    text = "".join(chars).strip()
    if text.startswith('"""') and text.endswith('"""') and len(text) >= 6:
        text = text[3:-3].strip()
    return text


def _read_win_tty(
    prompt_markup: str,
    console: Console,
    history: list[str],
) -> str:
    import msvcrt

    console.print(prompt_markup, end="", highlight=False)
    sys.stdout.write("\x1b[?2004h")
    sys.stdout.flush()

    chars: list[str] = []
    hist_idx = len(history)
    in_bracketed_paste = False
    esc_buf = ""
    in_esc = False

    try:
        while True:
            ch = msvcrt.getwch()

            # Handle Ctrl+C
            if ch == "\x03":
                sys.stdout.write("\n")
                sys.stdout.flush()
                raise KeyboardInterrupt

            # Handle Ctrl+D / Ctrl+Z
            if ch in ("\x04", "\x1a"):
                sys.stdout.write("\n")
                sys.stdout.flush()
                if not chars:
                    raise EOFError
                return _finalize_text(chars)

            # Handle Ctrl+V direct clipboard fallback
            if ch == "\x16":
                clip = _read_windows_clipboard()
                if clip:
                    chars.extend(clip)
                    sys.stdout.write(clip)
                    sys.stdout.flush()
                continue

            # Handle special extended keys (arrows, home, end, delete)
            if ch in ("\x00", "\xe0"):
                scan = msvcrt.getwch()
                if scan == "H" and history:  # Up arrow
                    hist_idx = max(0, hist_idx - 1)
                    _replace_single_line(chars, history[hist_idx])
                elif scan == "P" and history:  # Down arrow
                    if hist_idx < len(history) - 1:
                        hist_idx += 1
                        _replace_single_line(chars, history[hist_idx])
                    else:
                        hist_idx = len(history)
                        _replace_single_line(chars, "")
                continue

            # Handle ANSI escape sequences (bracketed paste & VT arrows)
            if ch == "\x1b":
                in_esc = True
                esc_buf = "\x1b"
                continue
            if in_esc:
                esc_buf += ch
                if esc_buf == "\x1b[200~":
                    in_bracketed_paste = True
                    in_esc = False
                    esc_buf = ""
                elif esc_buf == "\x1b[201~":
                    in_bracketed_paste = False
                    in_esc = False
                    esc_buf = ""
                elif len(esc_buf) >= 2 and (ch.isalpha() or ch == "~"):
                    if esc_buf == "\x1b[A" and history:
                        hist_idx = max(0, hist_idx - 1)
                        _replace_single_line(chars, history[hist_idx])
                    elif esc_buf == "\x1b[B" and history:
                        if hist_idx < len(history) - 1:
                            hist_idx += 1
                            _replace_single_line(chars, history[hist_idx])
                        else:
                            hist_idx = len(history)
                            _replace_single_line(chars, "")
                    in_esc = False
                    esc_buf = ""
                elif len(esc_buf) > 16:
                    in_esc = False
                    esc_buf = ""
                continue

            # Handle Backspace
            if ch in ("\x08", "\x7f"):
                if chars and chars[-1] != "\n":
                    chars.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue

            # Handle Enter / Newline
            if ch in ("\r", "\n"):
                if ch == "\r" and msvcrt.kbhit():
                    # Peak/consume paired LF in CRLF pastes without dropping real chars
                    next_ch = msvcrt.getwch()
                    if next_ch != "\n":
                        # Put back by handling immediately after newline check
                        is_paste = in_bracketed_paste or True
                        chars.append("\n")
                        sys.stdout.write("\n")
                        if not msvcrt.kbhit():
                            sys.stdout.flush()
                        # Process next_ch right away
                        if next_ch in ("\r", "\n"):
                            chars.append("\n")
                            sys.stdout.write("\n")
                        elif next_ch != "\x1b":
                            chars.append(next_ch)
                            sys.stdout.write(next_ch)
                        else:
                            in_esc = True
                            esc_buf = "\x1b"
                        if not msvcrt.kbhit():
                            sys.stdout.flush()
                        continue

                if in_bracketed_paste or _paste_burst_pending_win(msvcrt, 0.03):
                    chars.append("\n")
                    sys.stdout.write("\n")
                    if not msvcrt.kbhit():
                        sys.stdout.flush()
                    continue

                if _should_continue_multiline(chars):
                    if chars and chars[-1] == "\\":
                        chars.pop()
                    chars.append("\n")
                    sys.stdout.write("\n... ")
                    sys.stdout.flush()
                    continue

                sys.stdout.write("\n")
                sys.stdout.flush()
                return _finalize_text(chars)

            # Printable character (or tab)
            chars.append(ch)
            sys.stdout.write(ch)
            if not msvcrt.kbhit():
                sys.stdout.flush()
    finally:
        sys.stdout.write("\x1b[?2004l")
        sys.stdout.flush()


def _read_posix_tty(
    prompt_markup: str,
    console: Console,
    history: list[str],
) -> str:
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(fd)
    console.print(prompt_markup, end="", highlight=False)
    sys.stdout.write("\x1b[?2004h")
    sys.stdout.flush()

    chars: list[str] = []
    hist_idx = len(history)
    in_bracketed_paste = False
    in_esc = False
    esc_buf = ""

    def _has_pending(timeout: float = 0.03) -> bool:
        r, _, _ = select.select([fd], [], [], timeout)
        return bool(r)

    try:
        tty.setcbreak(fd)
        while True:
            ch = sys.stdin.read(1)
            if not ch:
                if not chars:
                    raise EOFError
                return _finalize_text(chars)

            if ch == "\x03":
                sys.stdout.write("\n")
                sys.stdout.flush()
                raise KeyboardInterrupt

            if ch == "\x04":
                sys.stdout.write("\n")
                sys.stdout.flush()
                if not chars:
                    raise EOFError
                return _finalize_text(chars)

            if ch == "\x1b":
                in_esc = True
                esc_buf = "\x1b"
                continue
            if in_esc:
                esc_buf += ch
                if esc_buf == "\x1b[200~":
                    in_bracketed_paste = True
                    in_esc = False
                    esc_buf = ""
                elif esc_buf == "\x1b[201~":
                    in_bracketed_paste = False
                    in_esc = False
                    esc_buf = ""
                elif len(esc_buf) >= 2 and (ch.isalpha() or ch == "~"):
                    if esc_buf == "\x1b[A" and history:
                        hist_idx = max(0, hist_idx - 1)
                        _replace_single_line(chars, history[hist_idx])
                    elif esc_buf == "\x1b[B" and history:
                        if hist_idx < len(history) - 1:
                            hist_idx += 1
                            _replace_single_line(chars, history[hist_idx])
                        else:
                            hist_idx = len(history)
                            _replace_single_line(chars, "")
                    in_esc = False
                    esc_buf = ""
                elif len(esc_buf) > 16:
                    in_esc = False
                    esc_buf = ""
                continue

            if ch in ("\x7f", "\x08"):
                if chars and chars[-1] != "\n":
                    chars.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue

            if ch in ("\r", "\n"):
                if in_bracketed_paste or _has_pending(0.03):
                    chars.append("\n")
                    sys.stdout.write("\n")
                    if not _has_pending(0.0):
                        sys.stdout.flush()
                    continue

                if _should_continue_multiline(chars):
                    if chars and chars[-1] == "\\":
                        chars.pop()
                    chars.append("\n")
                    sys.stdout.write("\n... ")
                    sys.stdout.flush()
                    continue

                sys.stdout.write("\n")
                sys.stdout.flush()
                return _finalize_text(chars)

            chars.append(ch)
            sys.stdout.write(ch)
            if not _has_pending(0.0):
                sys.stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
        sys.stdout.write("\x1b[?2004l")
        sys.stdout.flush()


def read_user_prompt(
    prompt_markup: str,
    console: Console,
    history: list[str] | None = None,
) -> str:
    """Reads single-line or pasted multi-line user input seamlessly in any terminal."""
    hist = history if history is not None else []
    if not sys.stdin.isatty():
        return Prompt.ask(prompt_markup).strip()

    try:
        if sys.platform == "win32":
            return _read_win_tty(prompt_markup, console, hist)
        return _read_posix_tty(prompt_markup, console, hist)
    except (KeyboardInterrupt, EOFError):
        raise
    except Exception:
        return Prompt.ask(prompt_markup).strip()


def read_multiline_block(console: Console, palette: dict[str, str]) -> str:
    """Explicit /paste multi-line input mode terminated by END, /end, or EOF."""
    console.print(
        f"[{palette['dim']}]Multi-line paste mode active. Paste everything, then enter "
        f"[bold]END[/bold] on a new line (or Ctrl+Z/Ctrl+D) to submit:[/{palette['dim']}]"
    )
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() in {"END", "/end"}:
            break
        lines.append(line)
    return "\n".join(lines).strip()
