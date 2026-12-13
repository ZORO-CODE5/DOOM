"""Ollama API client with auto-warmup, streaming, and normalized tool calling."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Generator
from urllib.error import URLError
from urllib.request import Request, urlopen

import ollama


class OllamaClient:
    """Manages chat completion, server warmup, streaming, and tool execution with Ollama."""

    def __init__(
        self,
        model_name: str = "qwen2.5-coder:3b",
        base_url: str | None = None,
    ):
        self.model_name = model_name
        self.base_url = (
            base_url or os.environ.get("OLLAMA_HOST") or "http://localhost:11434"
        ).rstrip("/")
        if not self.base_url.startswith(("http://", "https://")):
            self.base_url = "http://" + self.base_url
        self._models_cache: list[str] = []
        self._models_ts: float = 0.0
        self._ctx_cache: dict[str, int] = {}

    def is_running(self, timeout: float = 2.0) -> bool:
        """Checks whether the local Ollama HTTP daemon is reachable."""
        try:
            req = Request(f"{self.base_url}/api/tags")
            with urlopen(req, timeout=timeout) as resp:
                return resp.status == 200
        except Exception:
            return False

    def ensure_running(self, wait_seconds: float = 6.0) -> tuple[bool, str]:
        """Verifies Ollama is running, attempting to start `ollama serve` if needed."""
        if self.is_running(timeout=1.5):
            return True, "Ollama daemon active."
        try:
            kwargs: dict[str, Any] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "stdin": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                    subprocess, "DETACHED_PROCESS", 0
                )
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen(["ollama", "serve"], **kwargs)
        except OSError as exc:
            return False, f"Ollama unreachable and auto-start failed: {exc}"

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if self.is_running(timeout=1.0):
                return True, "Ollama daemon started."
            time.sleep(0.4)
        return False, f"Ollama did not respond at {self.base_url}. Run `ollama serve` manually."

    def get_installed_models(self, force_refresh: bool = False) -> list[str]:
        """Queries the local ollama server for all downloaded model tags (cached 30s)."""
        now = time.monotonic()
        if not force_refresh and self._models_cache and (now - self._models_ts) < 30.0:
            return list(self._models_cache)
        try:
            response = ollama.list()
            models = (
                response.get("models", [])
                if isinstance(response, dict)
                else getattr(response, "models", [])
            )
            names = []
            for m in models:
                if isinstance(m, dict):
                    names.append(m.get("name") or m.get("model", ""))
                elif hasattr(m, "model"):
                    names.append(m.model)
            result = [n for n in names if n]
            if result:
                self._models_cache = result
                self._models_ts = now
            return result
        except Exception:
            return list(self._models_cache)

    def get_context_length(self, model_name: str | None = None, default: int = 8192) -> int:
        """Queries Ollama /api/show for the active model's context length (cached)."""
        target = model_name or self.model_name
        if not target:
            return default
        if target in self._ctx_cache:
            return self._ctx_cache[target]
        try:
            req = Request(
                f"{self.base_url}/api/show",
                data=json.dumps({"name": target}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(req, timeout=2.0) as resp:
                data = json.load(resp)
            params = str(data.get("parameters") or "")
            m = re.search(r"num_ctx\s+(\d+)", params)
            if m:
                val = max(4096, min(int(m.group(1)), 32768))
                self._ctx_cache[target] = val
                return val
            info = data.get("model_info") or {}
            if isinstance(info, dict):
                for k, v in info.items():
                    if k.endswith(".context_length") and isinstance(v, int):
                        val = max(4096, min(v, 32768))
                        self._ctx_cache[target] = val
                        return val
        except Exception:
            pass
        self._ctx_cache[target] = default
        return default

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        num_ctx: int | None = None,
        num_predict: int | None = None,
        keep_alive: str | int = "10m",
        disable_thinking: bool = False,
    ) -> Generator[str, None, None]:
        """Streams plain chat responses from the model with low-latency options."""
        options: dict[str, Any] = {}
        if num_ctx is not None:
            options["num_ctx"] = int(num_ctx)
        if num_predict is not None:
            options["num_predict"] = int(num_predict)

        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "keep_alive": keep_alive,
        }
        if options:
            kwargs["options"] = options
        if disable_thinking:
            kwargs["think"] = False

        try:
            try:
                stream = ollama.chat(**kwargs)
            except (TypeError, Exception) as exc:
                if "think" in kwargs and ("think" in str(exc).lower() or isinstance(exc, TypeError)):
                    kwargs.pop("think", None)
                    stream = ollama.chat(**kwargs)
                else:
                    raise
            for chunk in stream:
                if isinstance(chunk, dict):
                    content = chunk.get("message", {}).get("content", "")
                else:
                    msg = getattr(chunk, "message", None)
                    content = getattr(msg, "content", "") if msg else ""
                if content:
                    yield content
        except KeyboardInterrupt:
            raise
        except Exception as e:
            yield f"\n[Error communicating with Ollama: {e}]"

    @staticmethod
    def _normalize_tool_response(response: Any) -> dict[str, Any]:
        """Normalizes Ollama SDK dict or object responses to a uniform dict."""
        if isinstance(response, dict):
            msg = response.get("message", {}) or {}
            content = msg.get("content", "") or ""
            raw_calls = msg.get("tool_calls") or []
        else:
            msg = getattr(response, "message", None)
            content = getattr(msg, "content", "") if msg else ""
            raw_calls = getattr(msg, "tool_calls", None) or []

        normalized_calls: list[dict[str, Any]] = []
        for idx, call in enumerate(raw_calls):
            if isinstance(call, dict):
                fn = call.get("function", {}) or {}
                name = fn.get("name", "")
                args = fn.get("arguments", {})
                call_id = call.get("id") or f"call_{idx}"
            else:
                fn = getattr(call, "function", None)
                name = getattr(fn, "name", "") if fn else ""
                args = getattr(fn, "arguments", {}) if fn else {}
                call_id = getattr(call, "id", None) or f"call_{idx}"

            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if not isinstance(args, dict):
                args = {}

            if name:
                normalized_calls.append({
                    "id": call_id,
                    "name": name,
                    "arguments": args,
                })

        return {
            "content": content or "",
            "tool_calls": normalized_calls,
            "raw": response,
        }

    def chat_with_image(
        self, prompt: str, image_path: str, model_name: str | None = None
    ) -> str:
        """Analyze an image using an Ollama multimodal/vision model."""
        chosen_model = model_name
        if not chosen_model:
            installed = self.get_installed_models()
            vision_hints = ("vision", "llava", "moondream", "minicpm-v", "qwen2.5vl", "qwen2-vl", "bakllava")
            for m in installed:
                if any(h in m.lower() for h in vision_hints):
                    chosen_model = m
                    break
            if not chosen_model:
                chosen_model = self.model_name

        try:
            resp = ollama.chat(
                model=chosen_model,
                messages=[{"role": "user", "content": prompt, "images": [image_path]}],
                stream=False,
            )
            if isinstance(resp, dict):
                return (resp.get("message", {}) or {}).get("content", "") or ""
            msg = getattr(resp, "message", None)
            return (getattr(msg, "content", "") if msg else "") or ""
        except Exception as e:
            return f"[Vision query failed on '{chosen_model}': {e}]"

    def chat_with_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Performs a non-streaming chat turn returning normalized content & tool_calls."""
        try:
            resp = ollama.chat(
                model=self.model_name,
                messages=messages,
                tools=tools,
                stream=False,
            )
            return self._normalize_tool_response(resp)
        except Exception as e:
            return {
                "content": "",
                "tool_calls": [],
                "error": str(e),
                "raw": {"message": {"role": "assistant", "content": f"Ollama error: {e}"}},
            }
