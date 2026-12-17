import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict

from backend.app_paths import DATA_ROOT, RESOURCE_DIR
CONFIG_PATH = DATA_ROOT / "config" / "settings.json"
EXAMPLE_PATH = RESOURCE_DIR / "config" / "settings.example.json"

_LOCK = threading.RLock()

PROVIDERS = {"groq", "gemini", "openai", "claude", "deepseek", "nvidia", "ollama"}
PERSONAS = {"ultron", "jarvis"}
APPROVAL_MODES = {"risky", "always", "never"}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def _read_defaults() -> Dict[str, Any]:
    if EXAMPLE_PATH.exists():
        return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    return {}


def _atomic_write(path: Path, data: Dict[str, Any]):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_settings() -> Dict[str, Any]:
    with _LOCK:
        defaults = _read_defaults()
        if not CONFIG_PATH.exists():
            _atomic_write(CONFIG_PATH, defaults)
            return copy.deepcopy(defaults)
        try:
            current = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                raise ValueError("settings root must be an object")
            return _deep_merge(defaults, current)
        except Exception:
            # Keep the unreadable file for recovery instead of silently overwriting the user's API keys.
            try:
                os.replace(CONFIG_PATH, CONFIG_PATH.with_suffix(".corrupt.json"))
            except OSError:
                pass
            return copy.deepcopy(defaults)


def sanitize_update(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only known keys with sane values so the UI (or a bad request) cannot corrupt the config."""
    clean: Dict[str, Any] = {}
    if isinstance(updates.get("user_name"), str):
        clean["user_name"] = updates["user_name"].strip()[:60]
    if str(updates.get("persona", "")).lower() in PERSONAS:
        clean["persona"] = str(updates["persona"]).lower()
    if str(updates.get("provider", "")).lower() in PROVIDERS:
        clean["provider"] = str(updates["provider"]).lower()
    if isinstance(updates.get("models"), dict):
        clean["models"] = {k: str(v).strip() for k, v in updates["models"].items() if k in PROVIDERS and isinstance(v, str)}
    if isinstance(updates.get("api_keys"), dict):
        keys = {k: v.strip() for k, v in updates["api_keys"].items()
                if k in PROVIDERS and isinstance(v, str) and v.strip() and v.strip() != "********"}
        if keys:
            clean["api_keys"] = keys
    if isinstance(updates.get("ollama_url"), str) and updates["ollama_url"].strip().startswith(("http://", "https://")):
        clean["ollama_url"] = updates["ollama_url"].strip()
    if isinstance(updates.get("web_search_enabled"), bool):
        clean["web_search_enabled"] = updates["web_search_enabled"]

    v = updates.get("voice")
    if isinstance(v, dict):
        voice: Dict[str, Any] = {}
        for key in ("enabled", "intro_enabled"):
            if isinstance(v.get(key), bool):
                voice[key] = v[key]
        if isinstance(v.get("warp_intensity"), (int, float)):
            voice["warp_intensity"] = max(0.0, min(1.0, float(v["warp_intensity"])))
        for key in ("ultron_voice", "jarvis_voice"):
            if isinstance(v.get(key), str) and v[key].strip():
                voice[key] = v[key].strip()
        clean["voice"] = voice

    s = updates.get("stt")
    if isinstance(s, dict):
        stt: Dict[str, Any] = {}
        if s.get("engine") in ("browser", "groq"):
            stt["engine"] = s["engine"]
        if isinstance(s.get("language"), str) and s["language"] in ("en-US", "en-IN", "en-GB"):
            stt["language"] = s["language"]
        clean["stt"] = stt

    a = updates.get("autonomous")
    if isinstance(a, dict):
        auto: Dict[str, Any] = {}
        for key in ("enabled", "fast_path", "headless", "auto_skip_ads", "gestures_enabled", "overlay"):
            if isinstance(a.get(key), bool):
                auto[key] = a[key]
        if a.get("approval") in APPROVAL_MODES:
            auto["approval"] = a["approval"]
        if isinstance(a.get("max_steps"), int) and not isinstance(a["max_steps"], bool):
            auto["max_steps"] = max(1, min(a["max_steps"], 60))
        clean["autonomous"] = auto

    w = updates.get("wake_word")
    if isinstance(w, dict) and isinstance(w.get("enabled"), bool):
        clean["wake_word"] = {"enabled": w["enabled"]}
    return clean


def save_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        merged = _deep_merge(load_settings(), sanitize_update(updates))
        _atomic_write(CONFIG_PATH, merged)
        return merged


def get_public_settings() -> Dict[str, Any]:
    cfg = load_settings()
    masked = json.loads(json.dumps(cfg))
    keys = masked.get("api_keys", {})
    masked["api_keys_configured"] = {k: bool(v and v.strip()) for k, v in keys.items()}
    masked["api_keys"] = {k: ("********" if (v and v.strip()) else "") for k, v in keys.items()}
    return masked
