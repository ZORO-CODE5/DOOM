"""DOOM Voice Engine: Doctor Doom TTS (armor-mask DSP + British male voice) and STT."""

from __future__ import annotations

from array import array
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import threading
from typing import Iterable
import wave
from xml.sax.saxutils import escape as xml_escape

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

VOICE_PROFILES = ("doom", "natural", "fast")


def sanitize_speech_text(text: str, max_chars: int = 550) -> str:
    """Strip markdown, code blocks, URLs, and Rich tags so TTS sounds natural."""
    if not text:
        return ""

    # Replace fenced code blocks with a brief spoken note
    cleaned = re.sub(r"```[\s\S]*?```", " Code block omitted. ", text)
    # Remove inline code backticks but keep inner words
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    # Replace markdown links [label](url) -> label
    cleaned = re.sub(r"\[([^\]]+)\]\((?:https?://|file://)[^)]+\)", r"\1", cleaned)
    # Remove bare URLs
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    # Remove Rich markup tags like [bold cyan], [/], [#123456]
    cleaned = re.sub(r"\[/?[a-zA-Z0-9_# ,.-]+\]", "", cleaned)
    # Strip markdown emphasis/headings/bullets
    cleaned = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|[-*>]+|\d+\.)\s+", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("*", "")
    # Add dramatic slight pause cadence when DOOM speaks his own name in caps
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if len(cleaned) > max_chars:
        cut = cleaned[:max_chars]
        last_period = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        if last_period > max_chars // 2:
            cleaned = cut[: last_period + 1].strip()
        else:
            cleaned = cut.rstrip() + "..."
    return cleaned


def contains_wake_word(
    text: str,
    wake_words: Iterable[str] = ("hey doom", "ok doom", "doom", "victor"),
) -> tuple[bool, str]:
    """Check if spoken text invokes DOOM and strip the leading wake phrase."""
    raw = (text or "").strip()
    if not raw:
        return False, ""

    lower = raw.lower()
    # Sort longest first so "hey doom" matches before "doom"
    sorted_words = sorted((w.strip().lower() for w in wake_words if w.strip()), key=len, reverse=True)
    for wake in sorted_words:
        pattern = rf"^(?:{re.escape(wake)})(?:[\s,.:;!?-]+(.*))?$"
        m = re.match(pattern, lower)
        if m:
            remainder_start = len(raw) - len(m.group(1) or "") if m.group(1) is not None else len(raw)
            remainder = raw[remainder_start:].strip(" ,.:;!?-") if m.group(1) else ""
            return True, remainder

    for wake in sorted_words:
        if re.search(rf"\b{re.escape(wake)}\b", lower):
            stripped = re.sub(rf"\b{re.escape(wake)}\b[\s,.:;!?-]*", "", raw, count=1, flags=re.IGNORECASE).strip()
            return True, stripped

    return False, raw


def apply_doctor_doom_dsp(
    input_wav: Path,
    output_wav: Path,
    pitch_factor: float = 0.91,
) -> bool:
    """Apply deep vocal weight + Latverian iron-mask acoustic resonance to a PCM WAV."""
    try:
        with wave.open(str(input_wav), "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            raw_frames = wf.readframes(nframes)

        if sampwidth != 2 or nframes == 0 or framerate <= 0:
            shutil.copyfile(input_wav, output_wav)
            return True

        samples = array("h")
        samples.frombytes(raw_frames)
        if nchannels > 1:
            samples = array("h", samples[::nchannels])

        total = len(samples)
        if total == 0:
            shutil.copyfile(input_wav, output_wav)
            return True

        # Step 1: subtle formant/pitch drop via linear interpolation
        step = max(0.75, min(1.05, float(pitch_factor)))
        out_len = max(1, int((total - 1) / step))
        pitched: list[float] = [0.0] * out_len
        pos = 0.0
        for i in range(out_len):
            idx = int(pos)
            frac = pos - idx
            s0 = samples[idx]
            s1 = samples[idx + 1] if idx + 1 < total else s0
            pitched[i] = s0 + (s1 - s0) * frac
            pos += step

        # Step 2: armor helmet comb resonance (~6.8ms + ~11.7ms) + chest-plate low-shelf
        d1 = max(1, int(0.0068 * framerate))
        d2 = max(1, int(0.0117 * framerate))
        low = 0.0
        processed = array("h", [0]) * out_len
        for i in range(out_len):
            s = pitched[i]
            low = low + 0.14 * (s - low)
            r1 = pitched[i - d1] if i >= d1 else 0.0
            r2 = pitched[i - d2] if i >= d2 else 0.0
            val = 0.86 * s + 0.24 * r1 - 0.14 * r2 + 0.22 * low
            # Soft limiting for crisp, distortion-free headroom
            if val > 28000.0 or val < -28000.0:
                val = 32760.0 * math.tanh(val / 32760.0)
            processed[i] = max(-32767, min(32767, int(val)))

        with wave.open(str(output_wav), "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(framerate)
            out_wf.writeframes(processed.tobytes())
        return True
    except Exception:
        try:
            shutil.copyfile(input_wav, output_wav)
            return True
        except Exception:
            return False


class VoiceEngine:
    """Doctor Doom TTS & STT engine using native OS APIs and pure-Python armor-mask DSP."""

    def __init__(self, rate: int = 0, volume: int = 100, profile: str = "doom"):
        self.system = platform.system()
        self.rate = rate
        self.volume = max(0, min(100, int(volume)))
        self.profile = profile if profile in VOICE_PROFILES else "doom"
        self._lock = threading.Lock()
        self._active_proc: subprocess.Popen | None = None
        self._speech_gen = 0

    def set_profile(self, profile: str) -> tuple[bool, str]:
        p = (profile or "").strip().lower()
        if p not in VOICE_PROFILES:
            return False, f"Unknown voice profile '{profile}'. Choose one of: {', '.join(VOICE_PROFILES)}."
        self.profile = p
        return True, f"DOOM vocal profile set to '{p}'."

    def status(self) -> str:
        tts_state = "ready" if self.is_tts_available() else "unavailable"
        stt_state = "ready" if self.is_stt_available() else "unavailable"
        return f"Voice profile: {self.profile} | TTS: {tts_state} | Mic STT: {stt_state}"

    def is_tts_available(self) -> bool:
        if self.system == "Windows":
            return shutil.which("powershell") is not None
        if self.system == "Darwin":
            return shutil.which("say") is not None
        return any(shutil.which(cmd) for cmd in ("espeak-ng", "espeak", "spd-say"))

    def is_stt_available(self) -> bool:
        try:
            import speech_recognition  # noqa: F401
            return True
        except ImportError:
            return self.system == "Windows" and shutil.which("powershell") is not None

    def stop(self) -> None:
        with self._lock:
            self._speech_gen += 1
            if self._active_proc is not None and self._active_proc.poll() is None:
                try:
                    self._active_proc.terminate()
                except Exception:
                    pass
                self._active_proc = None
        if winsound is not None and self.system == "Windows":
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def _run_tts_command(self, cmd: list[str], env: dict[str, str] | None = None) -> bool:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        with self._lock:
            self._active_proc = proc
        proc.wait()
        with self._lock:
            if self._active_proc is proc:
                self._active_proc = None
        return proc.returncode == 0

    def _synthesize_windows_wav(self, clean_text: str, out_wav: Path, deep_pitch: bool) -> bool:
        """Render clean speech WAV on Windows using WinRT (George/Mark/David) or SAPI5 COM fallback."""
        escaped = xml_escape(clean_text)
        rate_str = "-2%" if deep_pitch else "0%"
        pitch_str = "-14%" if deep_pitch else "-4%"
        ssml = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-GB">'
            f'<prosody rate="{rate_str}" pitch="{pitch_str}">{escaped}</prosody></speak>'
        )
        sapi_pitch = -6 if deep_pitch else -1
        sapi_text = f'<pitch absmiddle="{sapi_pitch}">{escaped}</pitch>'

        ps_script = r"""
$outWav = $env:DOOM_OUT_WAV
$ssmlText = $env:DOOM_SSML_TEXT
$sapiText = $env:DOOM_SAPI_TEXT
$vol = [int]$env:DOOM_VOL
$rendered = $false

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
    $voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
    $chosen = $voices | Where-Object { $_.DisplayName -match 'George' } | Select-Object -First 1
    if (-not $chosen) { $chosen = $voices | Where-Object { $_.DisplayName -match 'Mark|David' } | Select-Object -First 1 }
    if (-not $chosen) { $chosen = $voices | Where-Object { $_.Gender -eq 'Male' } | Select-Object -First 1 }
    if ($chosen) { $s.Voice = $chosen }
    $op = $s.SynthesizeSsmlToStreamAsync($ssmlText)
    $netTask = $asTaskGeneric.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($op))
    $netTask.Wait(-1) | Out-Null
    $stream = $netTask.Result
    $netStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
    $fs = [System.IO.File]::Create($outWav)
    $netStream.CopyTo($fs)
    $fs.Close()
    $netStream.Dispose()
    $stream.Dispose()
    $s.Dispose()
    if ((Test-Path $outWav) -and ((Get-Item $outWav).Length -gt 100)) { $rendered = $true }
} catch {
    $rendered = $false
}

if (-not $rendered) {
    try {
        $sp = New-Object -ComObject SAPI.SpVoice
        $male = $sp.GetVoices("Gender=Male")
        if ($male.Count -gt 0) { $sp.Voice = $male.Item(0) }
        $sp.Volume = $vol
        $sp.Rate = -1
        $fs = New-Object -ComObject SAPI.SpFileStream
        $fs.Open($outWav, 3, $false)
        $sp.AudioOutputStream = $fs
        $sp.Speak($sapiText, 8) | Out-Null
        $fs.Close()
        if ((Test-Path $outWav) -and ((Get-Item $outWav).Length -gt 100)) { $rendered = $true }
    } catch {
        $rendered = $false
    }
}

if ($rendered) { Write-Output "OK" } else { exit 1 }
"""
        tmp_ps = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as f:
                f.write(ps_script)
                tmp_ps = Path(f.name)
            env = os.environ.copy()
            env["DOOM_OUT_WAV"] = str(out_wav)
            env["DOOM_SSML_TEXT"] = ssml
            env["DOOM_SAPI_TEXT"] = sapi_text
            env["DOOM_VOL"] = str(self.volume)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_ps)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                timeout=25,
            )
            return res.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 100
        except Exception:
            return False
        finally:
            if tmp_ps is not None:
                tmp_ps.unlink(missing_ok=True)

    def _speak_windows(self, clean_text: str, gen: int) -> bool:
        if self.profile == "fast":
            env = os.environ.copy()
            env["DOOM_SPEAK_TEXT"] = clean_text
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } catch {}; "
                f"$s.Rate = {int(self.rate)}; "
                f"$s.Volume = {int(self.volume)}; "
                "$s.Speak($env:DOOM_SPEAK_TEXT)"
            )
            return self._run_tts_command(["powershell", "-NoProfile", "-Command", ps], env=env)

        raw_wav = None
        final_wav = None
        try:
            with tempfile.NamedTemporaryFile(suffix="_raw.wav", delete=False) as f1:
                raw_wav = Path(f1.name)
            with tempfile.NamedTemporaryFile(suffix="_doom.wav", delete=False) as f2:
                final_wav = Path(f2.name)

            is_doom = self.profile == "doom"
            if self._synthesize_windows_wav(clean_text, raw_wav, deep_pitch=is_doom):
                with self._lock:
                    if gen != self._speech_gen:
                        return False
                play_target = raw_wav
                if is_doom and apply_doctor_doom_dsp(raw_wav, final_wav):
                    play_target = final_wav
                if winsound is not None:
                    winsound.PlaySound(str(play_target), winsound.SND_FILENAME)
                    return True
                return self._run_tts_command(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "(New-Object System.Media.SoundPlayer $env:DOOM_PLAY_WAV).PlaySync()",
                    ],
                    env={**os.environ, "DOOM_PLAY_WAV": str(play_target)},
                )
        except Exception:
            pass
        finally:
            if raw_wav is not None:
                raw_wav.unlink(missing_ok=True)
            if final_wav is not None:
                final_wav.unlink(missing_ok=True)

        # Last-resort direct System.Speech fallback
        env = os.environ.copy()
        env["DOOM_SPEAK_TEXT"] = clean_text
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } catch {}; "
            f"$s.Rate = {int(self.rate) - (1 if self.profile == 'doom' else 0)}; "
            f"$s.Volume = {int(self.volume)}; "
            "$s.Speak($env:DOOM_SPEAK_TEXT)"
        )
        return self._run_tts_command(["powershell", "-NoProfile", "-Command", ps], env=env)

    def _speak_sync(self, clean_text: str, gen: int) -> bool:
        if not clean_text:
            return False

        try:
            if self.system == "Windows":
                return self._speak_windows(clean_text, gen)

            if self.system == "Darwin":
                if self.profile == "doom":
                    raw_aiff = Path(tempfile.gettempdir()) / f"doom_raw_{os.getpid()}.wav"
                    proc_wav = Path(tempfile.gettempdir()) / f"doom_dsp_{os.getpid()}.wav"
                    try:
                        subprocess.run(
                            ["say", "-v", "Daniel", "-r", "160", "--data-format=LEI16@22050", "-o", str(raw_aiff), clean_text],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=True,
                        )
                        if apply_doctor_doom_dsp(raw_aiff, proc_wav):
                            return self._run_tts_command(["afplay", str(proc_wav)])
                    except Exception:
                        pass
                    finally:
                        raw_aiff.unlink(missing_ok=True)
                        proc_wav.unlink(missing_ok=True)
                    return self._run_tts_command(["say", "-v", "Daniel", "-r", "160", clean_text])
                return self._run_tts_command(["say", clean_text])

            for cmd_name in ("espeak-ng", "espeak", "spd-say"):
                if shutil.which(cmd_name):
                    if cmd_name in ("espeak-ng", "espeak") and self.profile == "doom":
                        return self._run_tts_command([cmd_name, "-v", "en-gb", "-p", "22", "-s", "145", clean_text])
                    return self._run_tts_command([cmd_name, clean_text])

            import pyttsx3

            engine = pyttsx3.init()
            if self.profile == "doom":
                engine.setProperty("rate", 145)
            engine.say(clean_text)
            engine.runAndWait()
            return True
        except Exception:
            return False

    def speak(self, text: str, block: bool = False) -> bool:
        """Speak text aloud using the configured vocal profile."""
        clean_text = sanitize_speech_text(text)
        if not clean_text:
            return False

        self.stop()
        with self._lock:
            gen = self._speech_gen
        if block:
            return self._speak_sync(clean_text, gen)

        t = threading.Thread(target=self._speak_sync, args=(clean_text, gen), daemon=True)
        t.start()
        return True

    def listen_once(self, timeout: float = 8.0) -> tuple[bool, str]:
        """Capture one spoken utterance from the default microphone."""
        try:
            import speech_recognition as sr

            recognizer = sr.Recognizer()
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.35)
                audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=12)
            try:
                text = recognizer.recognize_google(audio)
                return (True, text.strip()) if text.strip() else (False, "No speech detected.")
            except sr.UnknownValueError:
                return False, "Could not understand audio."
            except sr.RequestError as exc:
                return False, f"Speech recognition service error: {exc}"
        except ImportError:
            pass
        except Exception as exc:
            return False, f"Microphone capture error: {exc}"

        if self.system == "Windows":
            sec = max(2, int(round(timeout)))
            ps = (
                "try { "
                "Add-Type -AssemblyName System.Speech; "
                "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
                "$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
                "$rec.SetInputToDefaultAudioDevice(); "
                f"$res = $rec.Recognize([TimeSpan]::FromSeconds({sec})); "
                "$rec.Dispose(); "
                "if ($res -and $res.Text) { Write-Output ('OK:' + $res.Text) } "
                "else { Write-Output 'NONE:' } "
                "} catch { Write-Output ('ERR:' + $_.Exception.Message) }"
            )
            try:
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps],
                    capture_output=True,
                    text=True,
                    timeout=sec + 8,
                )
                out = (proc.stdout or "").strip()
                if out.startswith("OK:"):
                    heard = out[3:].strip()
                    return (True, heard) if heard else (False, "No speech detected.")
                if out.startswith("NONE:"):
                    return False, "No speech detected before timeout."
                if out.startswith("ERR:"):
                    return False, f"Windows speech recognition unavailable: {out[4:].strip()}"
                err = (proc.stderr or out or "unknown error").strip()
                return False, f"Voice capture failed: {err}"
            except Exception as exc:
                return False, f"Voice capture failed: {exc}"

        return False, "Microphone STT requires `SpeechRecognition` (`pip install SpeechRecognition pyaudio`)."
