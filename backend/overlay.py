"""Floating Ultron mini-HUD for the automation browser.

The script in frontend/overlay/overlay.js is injected into every page. It talks to this module through a Playwright
binding (not through localhost), so strict page security policies cannot block it. Every call carries a per-session
token and pages cannot see the binding, so a website cannot drive the agent through it.
"""
from __future__ import annotations

import asyncio
import secrets
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.app_paths import RESOURCE_DIR

SCRIPT_PATH = RESOURCE_DIR / "frontend" / "overlay" / "overlay.js"
TOKEN = secrets.token_hex(16)
BINDING = "__ux" + secrets.token_hex(5)
SETTER = "__uxs" + secrets.token_hex(5)
MAX_STEPS = 4
MAX_TEXT = 1000

Handler = Callable[[str, Dict[str, Any]], Awaitable[None]]

_handler: Optional[Handler] = None
_ctx = None
_push_task: Optional[asyncio.Task] = None
_dirty = False
_state: Dict[str, Any] = {"enabled": True, "busy": False, "line": "", "steps": [], "reply": "", "approval": None}


def set_handler(fn: Optional[Handler]):
    """The server registers a coroutine that receives ('chat'|'stop'|'approval', data) from the page."""
    global _handler
    _handler = fn


def configure(settings: Dict[str, Any]):
    enabled = bool(settings.get("overlay", True))
    if _state["enabled"] != enabled:
        _state["enabled"] = enabled
        _schedule_push()


def build_script() -> str:
    src = SCRIPT_PATH.read_text(encoding="utf-8")
    return src.replace("__UX_BINDING__", BINDING).replace("__UX_SETTER__", SETTER).replace("__UX_TOKEN__", TOKEN)


def public_state() -> Dict[str, Any]:
    return {k: _state[k] for k in ("enabled", "busy", "line", "steps", "reply", "approval")}


async def attach(ctx):
    """Install on a browser context (all current and future pages)."""
    global _ctx
    _ctx = ctx
    script = build_script()
    await ctx.expose_binding(BINDING, _on_call)
    await ctx.add_init_script(script)
    for p in list(ctx.pages):  # pages that were already open before the script existed
        try:
            if p.url.startswith("http"):
                await p.evaluate(script)
        except Exception:
            pass
    _schedule_push()


def detach():
    global _ctx
    _ctx = None


async def _on_call(source, arg):
    if not isinstance(arg, dict) or arg.get("t") != TOKEN:
        return None
    kind = arg.get("k")
    if kind == "chat":
        text = str(arg.get("text") or "").strip()[:MAX_TEXT]
        if text and _handler:
            await _handler("chat", {"text": text})
    elif kind == "stop":
        if _handler:
            await _handler("stop", {})
    elif kind == "approval":
        if _handler:
            await _handler("approval", {"id": str(arg.get("id") or ""), "approved": bool(arg.get("approved"))})
    return public_state()


def notify(event: Dict[str, Any]):
    """Mirror an orchestrator event into the overlay state. Cheap and never raises."""
    try:
        if _apply(event):
            _schedule_push()
    except Exception:
        pass


def _apply(ev: Dict[str, Any]) -> bool:
    t = ev.get("type")
    s = _state
    if t == "run_start":
        s.update(busy=True, line="Working on it\u2026", steps=[], reply="", approval=None)
    elif t == "user":
        s.update(line=str(ev.get("text", ""))[:160])
    elif t == "status":
        detail = str(ev.get("detail") or "")[:160]
        if ev.get("state") == "IDLE":
            s.update(busy=False, line="Standing by")
        elif ev.get("state") == "QUEUED":
            s.update(line=detail)
        else:
            s.update(busy=True)
    elif t == "step":
        steps: List[Dict[str, Any]] = s["steps"]
        row = {"n": ev.get("n"), "tool": ev.get("tool", ""), "status": ev.get("status", "")}
        for i, old in enumerate(steps):
            if old["n"] == row["n"]:
                steps[i] = row
                break
        else:
            steps.append(row)
        del steps[:-MAX_STEPS]
        s["line"] = str(ev.get("thought") or ev.get("tool") or "")[:160]
    elif t == "approval_request":
        s["approval"] = {"id": ev.get("id", ""), "tool": ev.get("tool", ""), "args": str(ev.get("args", ""))[:200],
                         "reason": str(ev.get("reason", ""))[:200]}
    elif t == "approval_closed":
        if s["approval"] and s["approval"]["id"] == ev.get("id"):
            s["approval"] = None
    elif t == "run_end":
        s.update(busy=False, approval=None)
    elif t == "reply":
        s.update(reply=str(ev.get("text", ""))[:600], busy=False, line="Standing by")
    elif t == "error":
        s["line"] = str(ev.get("message", ""))[:160]
    else:
        return False
    return True


def _schedule_push():
    global _push_task, _dirty
    if _ctx is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _dirty = True
    if _push_task is None or _push_task.done():
        _push_task = loop.create_task(_push())


async def _push():
    global _dirty
    js = "([name, token, s]) => { const f = window[name]; if (typeof f === 'function') f(token, s); }"

    async def one(p, state):
        try:
            await asyncio.wait_for(p.evaluate(js, [SETTER, TOKEN, state]), 2.0)
        except Exception:
            pass

    while _dirty:
        _dirty = False
        await asyncio.sleep(0.05)  # coalesce bursts of events
        ctx = _ctx
        if ctx is None:
            return
        state = public_state()
        await asyncio.gather(*(one(p, state) for p in list(ctx.pages) if not p.is_closed()))
