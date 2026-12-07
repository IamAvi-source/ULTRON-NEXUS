"""Deterministic, zero-latency handling of simple, unambiguous commands (no LLM round-trip)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from backend.tools_system import APP_MAP

Action = Dict[str, Any]

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
    "netflix": "https://www.netflix.com", "linkedin": "https://www.linkedin.com", "twitter": "https://x.com",
    "x": "https://x.com", "chatgpt": "https://chatgpt.com", "google maps": "https://www.google.com/maps",
    "maps": "https://www.google.com/maps", "whatsapp web": "https://web.whatsapp.com", "reddit": "https://www.reddit.com",
    "google drive": "https://drive.google.com", "wikipedia": "https://www.wikipedia.org",
}

STOP_RE = re.compile(r"^(?:stop|cancel|abort|halt|never ?mind|stand down|stop (?:that|it|everything|now|please))$", re.I)
_PREFIX = re.compile(r"^(?:(?:hey|ok|okay|please|kindly|can you|could you|would you|will you|i want you to|i need you to)\s+)+", re.I)
_SUFFIX = re.compile(r"(?:\s+(?:please|for me|now|thanks|thank you))+$", re.I)
_URL = re.compile(r"^(?:open|go to|visit|browse to|navigate to)\s+((?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?)$", re.I)
_UNIT = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60}
_SEEK = re.compile(
    r"^(?P<verb>fast forward|forward|skip forward|seek forward|move forward|go ahead|ahead|rewind|go back|skip back|"
    r"seek back|move back|backward|back)\b(?P<rest>.*)$", re.I)
_SEEK_REST = re.compile(
    r"^(?:\s+(?:the|this|that))?(?:\s+(?:song|video|music|track))?(?:\s+by)?(?:\s*(?P<n>\d+)\s*(?P<u>[a-z]+))?\s*$", re.I)


def is_stop_command(text: str) -> bool:
    return bool(STOP_RE.match(_clean(text)))


def _clean(text: str) -> str:
    t = (text or "").strip().rstrip(".!?, ")
    t = _PREFIX.sub("", t)
    return _SUFFIX.sub("", t).strip()


def _browser_active() -> bool:
    try:
        from backend.tools_browser import has_page

        return has_page()
    except Exception:
        return False


def infer_actions(user_text: str) -> Optional[List[Action]]:
    orig = _clean(user_text)
    low = orig.lower()
    if not low:
        return None

    if m := _URL.match(orig):
        return [{"tool": "browser_open", "args": {"url": m.group(1)}}]

    if m := re.match(r"^(?:open|launch|start|run)\s+(?:the\s+)?(?P<app>[a-z][a-z ]*?)(?:\s+(?:app|application|website|site))?"
                     r"(?:\s+and\s+(?:type|write)\s+(?P<text>.+))?$", orig, re.I):
        app = m.group("app").lower().strip()
        text = m.group("text")
        target: Optional[Action] = None
        if app in APP_MAP:
            target = {"tool": "open_app", "args": {"app": app}}
        elif app in SITES and not text:
            return [{"tool": "browser_open", "args": {"url": SITES[app]}}]
        if target:
            acts = [target]
            if text:
                typed = re.sub(r"\s+(?:in|inside|into|on)\s+(?:the\s+)?(?:notepad|it)\s*$", "", text, flags=re.I).strip()
                acts.append({"tool": "type_text", "args": {"text": typed, "press_enter": False}})
            return acts

    if m := re.match(r"^(?:type)\s+(.+)$", orig, re.I):
        return [{"tool": "type_text", "args": {"text": m.group(1).strip(), "press_enter": False}}]

    if re.match(r"^(?:pause|stop|resume|play|continue)(?:\s+(?:the\s+)?(?:song|music|video|playback|it|track))?$", low):
        cmd = "play" if low.split()[0] in ("play", "resume", "continue") else "pause"
        return [{"tool": "media_control", "args": {"command": cmd}}]

    if m := _SEEK.match(orig):
        verb, rest = m.group("verb").lower(), _SEEK_REST.match(m.group("rest"))
        if rest:
            n = rest.group("n")
            back = "back" in verb or "rewind" in verb
            if n:
                unit = _UNIT.get((rest.group("u") or "s").lower())
                if unit:
                    secs = int(n) * unit
                    return [{"tool": "media_control", "args": {"command": "seek", "seconds": -secs if back else secs}}]
            elif verb in ("forward", "fast forward", "skip forward", "seek forward", "rewind"):
                return [{"tool": "media_control", "args": {"command": "seek", "seconds": -10 if back else 10}}]

    if re.match(r"^skip (?:the |this )?(?:ad|ads|advert\w*)$", low):
        return [{"tool": "media_control", "args": {"command": "skip_ad"}}]
    if m := re.match(r"^(next|previous|prev)\s+(?:song|track|video)$", low):
        return [{"tool": "media_control", "args": {"command": "next" if m.group(1) == "next" else "prev"}}]

    if m := re.match(r"^(?:turn |set |put )?(?:the )?volume (?:to |at )?(\d{1,3})\s*(?:%|percent)?$", low):
        return [{"tool": "set_volume", "args": {"percent": min(100, int(m.group(1)))}}]
    if re.match(r"^(?:volume up|increase (?:the )?volume|turn (?:the )?volume up|louder|turn it up)$", low):
        return [{"tool": "media_control", "args": {"command": "volumeup"}}]
    if re.match(r"^(?:volume down|decrease (?:the )?volume|lower (?:the )?volume|turn (?:the )?volume down|quieter|turn it down)$", low):
        return [{"tool": "media_control", "args": {"command": "volumedown"}}]
    if re.match(r"^(?:mute|mute (?:it|the sound|volume))$", low):
        return [{"tool": "media_control", "args": {"command": "mute"}}]
    if re.match(r"^(?:unmute|unmute (?:it|the sound|volume))$", low):
        return [{"tool": "media_control", "args": {"command": "unmute"}}]

    if m := re.match(r"^scroll\s+(up|down)$", low):
        return [{"tool": "browser_scroll" if _browser_active() else "scroll", "args": {"direction": m.group(1)}}]
    if m := re.match(r"^zoom\s+(in|out|reset)$", low):
        return [{"tool": "zoom", "args": {"direction": m.group(1), "steps": 2}}]
    if re.match(r"^(?:go back|previous page|navigate back)$", low):
        return [{"tool": "browser_back", "args": {}}] if _browser_active() else [{"tool": "press_keys", "args": {"keys": ["alt", "left"]}}]
    if re.match(r"^(?:go forward|next page|navigate forward)$", low):
        return [{"tool": "browser_forward", "args": {}}] if _browser_active() else [{"tool": "press_keys", "args": {"keys": ["alt", "right"]}}]
    if re.match(r"^(?:take |capture |grab )?(?:a )?screenshot(?: of (?:the )?(?:screen|desktop))?$", low):
        return [{"tool": "screenshot", "args": {}}]

    if (m := re.match(r"^(?:search\s+(?:for\s+)?|find\s+|look for\s+|buy\s+|show me\s+)(?P<q>.+?)\s+(?:on|in)\s+amazon(?:\.in)?$", orig, re.I)) or \
       (m := re.match(r"^(?:open\s+)?amazon(?:\.in)?\s+(?:and\s+)?(?:search|find)\s+(?:for\s+)?(?P<q>.+)$", orig, re.I)):
        return [{"tool": "browser_search", "args": {"query": m.group("q").strip(), "engine": "amazon"}}]

    if (m := re.match(r"^(?:google|search google for|search on google for)\s+(?P<q>.+)$", orig, re.I)) or \
       (m := re.match(r"^search\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in)\s+google$", orig, re.I)):
        return [{"tool": "browser_search", "args": {"query": m.group("q").strip(), "engine": "google"}}]
    if m := re.match(r"^search\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in)\s+youtube$", orig, re.I):
        return [{"tool": "browser_search", "args": {"query": m.group("q").strip(), "engine": "youtube"}}]

    if m := re.match(r"^play\s+(?P<q>.+?)(?:\s+(?:on|in|using)\s+youtube)?$", orig, re.I):
        q = re.sub(r"^(?:the\s+)?(?:song|video|music|track)\s+", "", m.group("q"), flags=re.I).strip()
        if q and "spotify" not in q.lower():
            return [{"tool": "youtube_play", "args": {"query": q}}]

    if m := re.match(r"^close\s+(?:the\s+)?(?P<app>[a-z ]+?)(?:\s+(?:app|window))?$", low):
        app = m.group("app").strip()
        if app in APP_MAP:
            return [{"tool": "window_control", "args": {"title": APP_MAP[app][1], "action": "close"}}]
    return None
