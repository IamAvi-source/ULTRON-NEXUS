"""Playwright based web browser control: snapshots, clicks, typing, media and YouTube helpers."""
from __future__ import annotations

import asyncio
import base64
import io
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional

from backend import overlay
from backend.tools_registry import ToolOutput, tool

try:
    from playwright.async_api import async_playwright
except Exception:  # pragma: no cover - optional dependency
    async_playwright = None

from backend.app_paths import DATA_ROOT
PROFILE_DIR = DATA_ROOT / "data" / "browser_profile"
SHOT_DIR = DATA_ROOT / "data" / "screenshots"

_PW = None
_CTX = None
_PAGE = None
_AD_TASK: Optional[asyncio.Task] = None
_INIT_LOCK: Optional[asyncio.Lock] = None
_LABELS: Dict[int, str] = {}
_SETTINGS = {"headless": False, "auto_skip_ads": True}

_DANGEROUS_LABEL = re.compile(
    r"\b(buy now|place (your )?order|pay( now)?|purchase|confirm (order|payment)|delete (account|all)|"
    r"send money|transfer|submit payment|complete (order|purchase))\b", re.I)

SNAPSHOT_JS = r"""
(opts) => {
  const sel = 'a[href],button,input,textarea,select,summary,video,[role=button],[role=link],[role=tab],[role=menuitem],' +
    '[role=checkbox],[role=radio],[role=switch],[role=option],[role=combobox],[role=searchbox],[role=textbox],' +
    '[onclick],[contenteditable=""],[contenteditable="true"]';
  document.querySelectorAll('[data-ux-id]').forEach(e => e.removeAttribute('data-ux-id'));
  const vh = innerHeight, vw = innerWidth, items = [];
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 70);
  function* walk(root) {
    for (const el of root.querySelectorAll(sel)) yield el;
    for (const h of root.querySelectorAll('*')) if (h.shadowRoot) yield* walk(h.shadowRoot);
  }
  for (const el of walk(document)) {
    if (items.length >= opts.limit) break;
    const r = el.getBoundingClientRect();
    if (r.width < 3 || r.height < 3) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
    if (!opts.all && (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw)) continue;
    const tag = el.tagName.toLowerCase(), role = el.getAttribute('role');
    let kind = role || tag, label = '', extra = '';
    if (tag === 'input') {
      const t = (el.type || 'text').toLowerCase(); kind = 'input[' + t + ']';
      label = clean(el.getAttribute('aria-label') || el.placeholder || (el.labels && el.labels[0] && el.labels[0].innerText) || el.name || el.title);
      if (['button', 'submit', 'reset'].includes(t)) label = clean(el.value) || label;
      else if (t !== 'password' && el.value) extra = ' value="' + clean(el.value) + '"';
      if (t === 'checkbox' || t === 'radio') extra = el.checked ? ' (checked)' : ' (unchecked)';
    } else if (tag === 'textarea') {
      kind = 'textarea'; label = clean(el.getAttribute('aria-label') || el.placeholder || el.name);
      if (el.value) extra = ' value="' + clean(el.value) + '"';
    } else if (tag === 'select') {
      kind = 'select'; label = clean(el.getAttribute('aria-label') || el.name);
      extra = ' value="' + clean(el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : '') + '"';
    } else if (tag === 'video') {
      label = (el.paused ? 'paused' : 'playing') + ' ' + Math.round(el.currentTime) + '/' + Math.round(el.duration || 0) + 's';
    } else {
      label = clean(el.getAttribute('aria-label') || el.innerText || el.title || (el.querySelector('img') && el.querySelector('img').alt) || el.getAttribute('alt'));
      if (tag === 'a') { kind = 'link'; const h = el.getAttribute('href') || ''; if (h && !h.startsWith('javascript')) extra = ' -> ' + h.slice(0, 60); }
    }
    if (!label && !extra && tag !== 'video') continue;
    const id = items.length + 1;
    el.setAttribute('data-ux-id', String(id));
    items.push({ id, kind, label, extra });
  }
  const text = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').slice(0, opts.textLimit);
  return { url: location.href, title: document.title, scrollY: Math.round(scrollY),
           scrollH: document.documentElement.scrollHeight, vh, items, text };
}
"""

VIDEO_JS_PICK = """
const vids = [...document.querySelectorAll('video')];
vids.sort((a, b) => (b.clientWidth * b.clientHeight) - (a.clientWidth * a.clientHeight));
const v = vids[0];
if (!v) return {ok: false};
"""


# --------------------------------------------------------------------------- lifecycle
def configure(settings: Dict[str, Any]):
    _SETTINGS["headless"] = bool(settings.get("headless", False))
    _SETTINGS["auto_skip_ads"] = bool(settings.get("auto_skip_ads", True))
    overlay.configure(settings)


def available() -> bool:
    return async_playwright is not None


def _reset():
    global _CTX, _PAGE
    _CTX = None
    _PAGE = None
    overlay.detach()


async def _ensure_context():
    global _PW, _CTX, _PAGE, _AD_TASK, _INIT_LOCK
    if async_playwright is None:
        raise RuntimeError("Playwright is not installed (pip install playwright).")
    if _INIT_LOCK is None:
        _INIT_LOCK = asyncio.Lock()
    async with _INIT_LOCK:
        if _CTX is not None:
            return _CTX
        if _PW is None:
            _PW = await async_playwright().start()
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        args = ["--start-maximized", "--autoplay-policy=no-user-gesture-required",
                "--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"]
        errors = []
        for channel in ("msedge", "chrome", None):
            try:
                kw = dict(headless=_SETTINGS["headless"], no_viewport=True, args=args,
                          ignore_default_args=["--enable-automation"], accept_downloads=True)
                if channel:
                    kw["channel"] = channel
                _CTX = await _PW.chromium.launch_persistent_context(str(PROFILE_DIR), **kw)
                break
            except Exception as exc:
                errors.append(f"{channel or 'bundled chromium'}: {str(exc).splitlines()[0][:140]}")
        if _CTX is None:
            raise RuntimeError("Could not start a browser. " + " | ".join(errors))
        _CTX.on("close", lambda *_: _reset())
        _CTX.on("page", _adopt_page)
        try:
            await overlay.attach(_CTX)
        except Exception as exc:  # the floating HUD is optional; never block browser control
            print(f"[OVERLAY] could not attach: {exc}")
        for p in _CTX.pages:
            _adopt_page(p, make_current=False)
        _PAGE = _CTX.pages[0] if _CTX.pages else await _CTX.new_page()
        if _AD_TASK is None or _AD_TASK.done():
            _AD_TASK = asyncio.create_task(_ad_watcher())
        return _CTX


def _adopt_page(page, make_current: bool = True):
    global _PAGE
    page.on("dialog", lambda d: asyncio.create_task(_safe_dialog(d)))
    page.on("close", lambda *_: _on_page_closed(page))
    if make_current:
        _PAGE = page


async def _safe_dialog(dialog):
    try:
        await dialog.accept()
    except Exception:
        pass


def _on_page_closed(page):
    global _PAGE
    if _PAGE is page:
        alive = [p for p in (_CTX.pages if _CTX else []) if not p.is_closed()]
        _PAGE = alive[-1] if alive else None


async def page():
    global _PAGE
    ctx = await _ensure_context()
    if _PAGE is None or _PAGE.is_closed():
        alive = [p for p in ctx.pages if not p.is_closed()]
        _PAGE = alive[-1] if alive else await ctx.new_page()
    return _PAGE


def has_page() -> bool:
    return _CTX is not None and _PAGE is not None and not _PAGE.is_closed()


async def tab_for(host: str, url: str = "", *, navigate: bool = False):
    """Return (page, created) for a tab on `host`: reuse an open one instantly, or open `url`. Becomes the current page."""
    global _PAGE
    ctx = await _ensure_context()
    target, created = None, False
    for pg in ctx.pages:
        if not pg.is_closed() and host in (urllib.parse.urlsplit(pg.url).hostname or ""):
            target = pg
            break
    if target is None:
        cur = _PAGE if (_PAGE is not None and not _PAGE.is_closed()) else None
        blank = cur is not None and (cur.url in ("", "about:blank") or cur.url.startswith(("edge://", "chrome://")))
        target = cur if blank else await ctx.new_page()
        created = True
    _PAGE = target
    if url and (created or navigate):
        try:
            await target.goto(url, wait_until="domcontentloaded", timeout=25000)
        except Exception as exc:
            if "ERR_ABORTED" not in str(exc):
                raise
    await target.bring_to_front()
    return target, created


async def shutdown():
    global _PW, _AD_TASK
    if _AD_TASK:
        _AD_TASK.cancel()
    try:
        if _CTX:
            await _CTX.close()
    except Exception:
        pass
    try:
        if _PW:
            await _PW.stop()
    except Exception:
        pass
    _reset()
    _PW = None


async def _ad_watcher():
    js = """() => {
      const b = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, button.ytp-ad-skip-button-container');
      if (b && b.offsetParent !== null) { b.click(); return true; }
      const close = document.querySelector('.ytp-ad-overlay-close-button');
      if (close) { close.click(); }
      return false; }"""
    while True:
        await asyncio.sleep(1.0)
        try:
            p = _PAGE
            if _SETTINGS["auto_skip_ads"] and p is not None and not p.is_closed() and "youtube.com/watch" in p.url:
                await p.evaluate(js)
        except Exception:
            pass


# --------------------------------------------------------------------------- helpers
async def _preview(p) -> str:
    try:
        raw = await p.screenshot(type="jpeg", quality=55, timeout=4000)
        from PIL import Image

        img = Image.open(io.BytesIO(raw))
        img.thumbnail((720, 720))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=55)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


async def _settle(p, ms: int = 3500, pause: float = 0.15):
    try:
        await p.wait_for_load_state("domcontentloaded", timeout=ms)
    except Exception:
        pass
    await asyncio.sleep(pause)


async def _done(p, text: str, snap: bool = True) -> ToolOutput:
    """Finish a page-changing tool. The fresh page state is returned so the model needs no extra snapshot round-trip."""
    await _settle(p, 2500)
    if not snap:
        return ToolOutput(f"{text}\nNow at: {await _safe_title(p)} ({p.url})", image_b64=await _preview(p))
    state, img = await asyncio.gather(_snapshot_text(p, limit=40, text_limit=500), _preview(p), return_exceptions=True)
    if isinstance(img, BaseException):
        img = ""
    if isinstance(state, BaseException) or not state:
        state = f"Now at: {await _safe_title(p)} ({p.url})"
    return ToolOutput(f"{text}\nPAGE NOW (element ids are valid for your next click/type):\n{state}", image_b64=img)


async def _snapshot_text(p, *, all_: bool = False, limit: int = 70, text_limit: int = 1500) -> str:
    data = await p.evaluate(SNAPSHOT_JS, {"all": all_, "limit": limit, "textLimit": max(0, min(int(text_limit), 6000))})
    _LABELS.clear()
    lines = []
    for it in data["items"]:
        _LABELS[it["id"]] = it["label"]
        lines.append(f'[{it["id"]}] {it["kind"]} "{it["label"]}"{it["extra"]}')
    scroll = f'{data["scrollY"]}/{max(0, data["scrollH"] - data["vh"])}px'
    return (
        f'URL: {data["url"]}\nTITLE: {data["title"]}\nSCROLL: {scroll}\n'
        f'ELEMENTS ({len(lines)}):\n' + ("\n".join(lines) or "(none visible - try scope=all, scroll, or wait)") +
        (f'\nPAGE TEXT:\n{data["text"]}' if data["text"] else "")
    )


async def _safe_title(p) -> str:
    try:
        return (await p.title()) or "(no title)"
    except Exception:
        return "(loading)"


async def _consent(p):
    """Best-effort dismissal of cookie/consent walls that block automation."""
    try:
        if "consent." in p.url:
            for name in ("Accept all", "I agree", "Agree", "Accept"):
                btn = p.get_by_role("button", name=re.compile(name, re.I)).first
                if await btn.count():
                    await btn.click(timeout=2000)
                    await _settle(p)
                    return
        else:
            dlg = p.locator("ytd-consent-bump-v2-lightbox button[aria-label*='Accept' i], tp-yt-paper-dialog button[aria-label*='Accept' i]").first
            if await dlg.count():
                await dlg.click(timeout=1500)
    except Exception:
        pass


def _fmt_time(sec: float) -> str:
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


# --------------------------------------------------------------------------- navigation tools
@tool("browser_open", '{"url": "<url or search words>", "new_tab": false}',
      "Navigate the automation browser (Edge/Chrome with a persistent profile) to a URL. Returns title + text excerpt.",
      group="browser", timeout=45)
async def b_open(a):
    raw = str(a.get("url") or "").strip()
    if not raw:
        return ToolOutput("No url given.", ok=False)
    if not re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.I):
        raw = ("https://" + raw) if ("." in raw and " " not in raw) else \
            "https://www.google.com/search?q=" + urllib.parse.quote_plus(raw)
    p = await page()
    if a.get("new_tab"):
        p = await (await _ensure_context()).new_page()
    try:
        await p.goto(raw, wait_until="domcontentloaded", timeout=25000)
    except Exception as exc:
        if "ERR_ABORTED" not in str(exc):
            return ToolOutput(f"Navigation to {raw} failed: {str(exc).splitlines()[0][:200]}", ok=False)
    await _consent(p)
    await p.bring_to_front()
    return await _done(p, f"Opened {raw}.")


_ENGINES = {
    "google": "https://www.google.com/search?q={q}",
    "bing": "https://www.bing.com/search?q={q}",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "flipkart": "https://www.flipkart.com/search?q={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "github": "https://github.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
}


@tool("browser_search", '{"query": "<query>", "engine": "google|bing|duckduckgo|youtube|amazon|flipkart|maps|github|wikipedia"}',
      "Search on a site in the browser (default google). Use engine=amazon for shopping. Returns the page; then use browser_snapshot.",
      group="browser", timeout=45)
async def b_search(a):
    q = str(a.get("query") or "").strip()
    if not q:
        return ToolOutput("No query given.", ok=False)
    engine = str(a.get("engine") or "google").lower()
    template = _ENGINES.get(engine, _ENGINES["google"])
    p = await page()
    url = template.format(q=urllib.parse.quote_plus(q))
    try:
        await p.goto(url, wait_until="domcontentloaded", timeout=25000)
    except Exception as exc:
        return ToolOutput(f"Search failed: {str(exc).splitlines()[0][:200]}", ok=False)
    await _consent(p)
    if "/sorry/" in p.url or "captcha" in p.url.lower():
        p_url = _ENGINES["bing"].format(q=urllib.parse.quote_plus(q))
        await p.goto(p_url, wait_until="domcontentloaded", timeout=25000)
        await p.bring_to_front()
        return await _done(p, f"{engine} showed a captcha; searched Bing for '{q}' instead.")
    await p.bring_to_front()
    return await _done(p, f"Searched {engine} for '{q}'.")


@tool("browser_snapshot", '{"scope": "viewport|all", "text_chars": 1500}',
      "Describe the current page: URL, title, numbered interactive elements [id] and a text excerpt. Call before clicking/typing; ids are only valid until the next snapshot or navigation.",
      readonly=True, group="browser", timeout=30)
async def b_snapshot(a):
    p = await page()
    await _settle(p, 2000)
    text = await _snapshot_text(p, all_=str(a.get("scope", "viewport")) == "all", limit=70,
                                text_limit=int(a.get("text_chars", 1500)))
    return ToolOutput(text, image_b64=await _preview(p))


async def _locator(p, el_id):
    try:
        el_id = int(el_id)
    except Exception:
        raise ValueError("id must be a number from browser_snapshot.")
    loc = p.locator(f'[data-ux-id="{el_id}"]').first
    if not await loc.count():
        raise ValueError(f"Element [{el_id}] not found - the page changed. Call browser_snapshot again.")
    return loc, _LABELS.get(el_id, "")


def _risk_click(a):
    label = _LABELS.get(int(a["id"]), "") if str(a.get("id", "")).isdigit() else str(a.get("text") or "")
    return f"Clicking '{label}' looks like a purchase/destructive action." if _DANGEROUS_LABEL.search(label or "") else None


@tool("browser_click", '{"id": 12}', "Click element [id] from the latest browser_snapshot.", risk=_risk_click, group="browser", timeout=40)
async def b_click(a):
    p = await page()
    try:
        loc, label = await _locator(p, a.get("id"))
    except ValueError as exc:
        return ToolOutput(str(exc), ok=False)
    try:
        await loc.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    try:
        await loc.click(timeout=5000)
    except Exception:
        try:
            await loc.click(force=True, timeout=3000)
        except Exception:
            await loc.evaluate("e => e.click()")
    return await _done(await page(), f"Clicked [{a.get('id')}] '{label}'.")


@tool("browser_click_text", '{"text": "<visible text>"}', "Click the first element showing this visible text (fallback when ids are stale).",
      risk=_risk_click, group="browser", timeout=40)
async def b_click_text(a):
    p = await page()
    text = str(a.get("text") or "")
    loc = p.get_by_text(text, exact=False).first
    if not await loc.count():
        return ToolOutput(f"No visible element with text '{text}'.", ok=False)
    await loc.click(timeout=5000)
    return await _done(await page(), f"Clicked text '{text}'.")


@tool("browser_type", '{"id": 3, "text": "<text>", "press_enter": false}',
      "Type into input [id] (replaces its content). Omit id to type into the focused element.", group="browser", timeout=40)
async def b_type(a):
    p = await page()
    text = str(a.get("text") or "")
    label = ""
    if a.get("id") is not None:
        try:
            loc, label = await _locator(p, a["id"])
        except ValueError as exc:
            return ToolOutput(str(exc), ok=False)
        try:
            await loc.scroll_into_view_if_needed(timeout=3000)
            await loc.fill(text, timeout=5000)
        except Exception:
            await loc.click(timeout=4000)
            await p.keyboard.press("Control+a")
            await p.keyboard.type(text, delay=15)
    else:
        await p.keyboard.type(text, delay=15)
    if a.get("press_enter"):
        await p.keyboard.press("Enter")
    return await _done(p, f"Typed '{text[:60]}' into {('[' + str(a['id']) + '] ' + label) if a.get('id') is not None else 'focused element'}"
                          + (" and pressed Enter." if a.get("press_enter") else "."))


@tool("browser_select", '{"id": 5, "value": "<option text or value>"}', "Choose an option in a <select> element.", group="browser", timeout=30)
async def b_select(a):
    p = await page()
    try:
        loc, label = await _locator(p, a.get("id"))
    except ValueError as exc:
        return ToolOutput(str(exc), ok=False)
    val = str(a.get("value") or "")
    try:
        await loc.select_option(label=val, timeout=4000)
    except Exception:
        await loc.select_option(value=val, timeout=4000)
    return f"Selected '{val}' in [{a.get('id')}] {label}."


@tool("browser_press", '{"key": "Enter|Escape|PageDown|ArrowDown|Control+a|..."}', "Press a keyboard key in the web page.", group="browser", timeout=20)
async def b_press(a):
    p = await page()
    await p.keyboard.press(str(a.get("key") or "Enter"))
    return await _done(p, f"Pressed {a.get('key') or 'Enter'}.")


@tool("browser_scroll", '{"direction": "up|down|top|bottom", "amount": 700}', "Scroll the web page.", group="browser", timeout=20)
async def b_scroll(a):
    p = await page()
    d = str(a.get("direction") or "down").lower()
    amt = int(a.get("amount", 700))
    if d == "top":
        await p.evaluate("window.scrollTo(0,0)")
    elif d == "bottom":
        await p.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
    else:
        await p.mouse.wheel(0, -amt if d == "up" else amt)
    await asyncio.sleep(0.4)
    pos = await p.evaluate("[Math.round(scrollY), document.documentElement.scrollHeight - innerHeight]")
    return ToolOutput(f"Scrolled {d}. Position {pos[0]}/{max(0, pos[1])}px.", image_b64=await _preview(p))


@tool("browser_back", "{}", "Go back one page in browser history.", group="browser", timeout=25)
async def b_back(a):
    p = await page()
    await p.go_back(wait_until="domcontentloaded", timeout=15000)
    return await _done(p, "Went back.")


@tool("browser_forward", "{}", "Go forward in browser history.", group="browser", timeout=25)
async def b_forward(a):
    p = await page()
    await p.go_forward(wait_until="domcontentloaded", timeout=15000)
    return await _done(p, "Went forward.")


@tool("browser_tabs", '{"action": "list|switch|close|new", "index": 0, "url": "<for new>"}',
      "List, switch to, close or open browser tabs.", group="browser", timeout=25)
async def b_tabs(a):
    global _PAGE
    ctx = await _ensure_context()
    action = str(a.get("action") or "list").lower()
    pages = [p for p in ctx.pages if not p.is_closed()]
    if action == "new":
        np_ = await ctx.new_page()
        if a.get("url"):
            await np_.goto(str(a["url"]), wait_until="domcontentloaded", timeout=20000)
        _PAGE = np_
        pages = [p for p in ctx.pages if not p.is_closed()]
    elif action in ("switch", "close"):
        idx = int(a.get("index", 0))
        if not 0 <= idx < len(pages):
            return ToolOutput(f"Tab index {idx} out of range (0-{len(pages) - 1}).", ok=False)
        if action == "switch":
            _PAGE = pages[idx]
            await _PAGE.bring_to_front()
        else:
            await pages[idx].close()
            pages = [p for p in ctx.pages if not p.is_closed()]
    lines = [f"{'*' if p is _PAGE else ' '} [{i}] {await _safe_title(p)} - {p.url}" for i, p in enumerate(pages)]
    return "Tabs (* = active):\n" + "\n".join(lines)


@tool("browser_read", '{"offset": 0, "max_chars": 5000}', "Read the full visible text of the page (paged by offset).",
      readonly=True, group="browser", timeout=25)
async def b_read(a):
    p = await page()
    text = await p.evaluate("document.body ? document.body.innerText : ''")
    off = max(0, int(a.get("offset", 0)))
    lim = max(500, min(int(a.get("max_chars", 5000)), 12000))
    chunk = text[off: off + lim]
    more = f"\n[...{len(text) - off - lim} more chars, use offset={off + lim}]" if len(text) > off + lim else ""
    return f"{p.url}\n{chunk}{more}"


@tool("browser_wait", '{"text": "<optional text to wait for>", "seconds": 3}', "Wait for text to appear or for some seconds (max 20).",
      readonly=True, group="browser", timeout=30)
async def b_wait(a):
    p = await page()
    secs = max(0.2, min(float(a.get("seconds", 3)), 20))
    if a.get("text"):
        try:
            await p.get_by_text(str(a["text"])).first.wait_for(timeout=int(secs * 1000))
            return f"Text '{a['text']}' appeared."
        except Exception:
            return ToolOutput(f"Text '{a['text']}' did not appear within {secs:g}s.", ok=False)
    await asyncio.sleep(secs)
    return f"Waited {secs:g}s."


@tool("browser_screenshot", "{}", "Screenshot of the browser page (saved to disk and shown in the HUD).", readonly=True, group="browser", timeout=25)
async def b_screenshot(a):
    p = await page()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SHOT_DIR / f"web_{int(time.time())}.png"
    await p.screenshot(path=str(path))
    return ToolOutput(f"Browser screenshot saved to {path}", image_b64=await _preview(p))


@tool("browser_close", "{}", "Close the automation browser.", group="browser", timeout=20)
async def b_close(a):
    await shutdown()
    return "Browser closed."


# --------------------------------------------------------------------------- media
async def _video_state(p, action: str = "", value: float = 0.0):
    return await p.evaluate(
        "async ([action, value]) => {" + VIDEO_JS_PICK + """
        try {
          if (action === 'play') await v.play();
          else if (action === 'pause') v.pause();
          else if (action === 'toggle') { if (v.paused) await v.play(); else v.pause(); }
          else if (action === 'seek') v.currentTime = Math.max(0, Math.min((v.duration || 1e9), v.currentTime + value));
          else if (action === 'seek_to') v.currentTime = Math.max(0, value);
          else if (action === 'speed') v.playbackRate = value;
          else if (action === 'volume') { v.muted = false; v.volume = Math.max(0, Math.min(1, value)); }
          else if (action === 'mute') v.muted = true;
          else if (action === 'unmute') v.muted = false;
          else if (action === 'fullscreen') { if (document.fullscreenElement) document.exitFullscreen(); else (v.closest('#movie_player') || v).requestFullscreen(); }
        } catch (e) { return {ok: false, error: String(e)}; }
        return {ok: true, paused: v.paused, t: v.currentTime, d: v.duration || 0, vol: v.volume, muted: v.muted, rate: v.playbackRate};
      }""", [action, value])


@tool("media_control",
      '{"command": "play|pause|playpause|seek|seek_to|speed|volume|mute|unmute|fullscreen|skip_ad|next|prev|volumeup|volumedown", "seconds": 10, "value": 50}',
      "Control media. Uses the video in the browser if one is present (seek: +/- seconds; seek_to: absolute seconds; "
      "volume: 0-100; speed: 1.0), otherwise Windows media keys.",
      group="browser", timeout=25)
async def media_control(a):
    cmd = str(a.get("command") or "playpause").lower().replace("_", "")
    cmd = {"toggle": "playpause", "resume": "play", "forward": "seek", "rewind": "seek", "skipad": "skip_ad", "seekto": "seek_to",
           "previous": "prev", "nexttrack": "next", "prevtrack": "prev", "volumemute": "mute"}.get(cmd, cmd)
    secs = float(a.get("seconds", a.get("value", 10)) or 10)
    if str(a.get("command", "")).lower() == "rewind":
        secs = -abs(secs)

    if has_page():
        p = await page()
        if cmd == "skip_ad":
            btn = p.locator(".ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern").first
            try:
                await btn.click(timeout=2500)
                return "Skipped the ad."
            except Exception:
                return "No skippable ad is showing right now."
        if cmd in ("next", "prev") and "youtube.com" in p.url:
            sel = ".ytp-next-button" if cmd == "next" else ".ytp-prev-button"
            try:
                await p.locator(sel).first.click(timeout=2500)
                return await _done(p, f"Moved to the {cmd} video.")
            except Exception:
                pass
        mapping = {"play": ("play", 0), "pause": ("pause", 0), "playpause": ("toggle", 0), "seek": ("seek", secs),
                   "seek_to": ("seek_to", secs), "speed": ("speed", float(a.get("value", 1) or 1)),
                   "volume": ("volume", float(a.get("value", 50) or 50) / 100), "mute": ("mute", 0), "unmute": ("unmute", 0),
                   "fullscreen": ("fullscreen", 0), "volumeup": ("volume", None), "volumedown": ("volume", None)}
        if cmd in mapping and not (cmd in ("volumeup", "volumedown")):
            act, val = mapping[cmd]
            st = await _video_state(p, act, val)
            if st.get("ok"):
                return (f"{'Paused' if st['paused'] else 'Playing'} at {_fmt_time(st['t'])} / {_fmt_time(st['d'])} "
                        f"(speed {st['rate']:g}x, volume {int(st['vol'] * 100)}%{', muted' if st['muted'] else ''}).")

    from backend.tools_system import IS_WIN, _pag, media_key

    if not IS_WIN:
        return ToolOutput("No video found on the current page.", ok=False)
    os_map = {"playpause": "playpause", "play": "playpause", "pause": "playpause", "next": "next", "prev": "prev",
              "mute": "mute", "unmute": "mute", "volumeup": "volumeup", "volumedown": "volumedown"}
    if cmd in os_map:
        times = 5 if cmd in ("volumeup", "volumedown") else 1
        await asyncio.to_thread(media_key, os_map[cmd], times)
        return f"Sent system media key '{os_map[cmd]}'."
    if cmd == "seek":
        key = "right" if secs >= 0 else "left"
        n = max(1, int(abs(secs) // 5))
        await asyncio.to_thread(lambda: [_pag().press(key) for _ in range(n)])
        return f"Sent {n}x {key} arrow to the focused player."
    return ToolOutput(f"Command '{cmd}' needs a video in the browser.", ok=False)


@tool("youtube_play", '{"query": "<song or video>", "index": 0}',
      "Search YouTube and start playing the top (or index-th) real video result. Ads auto-skip.",
      group="browser", timeout=60)
async def youtube_play(a):
    q = str(a.get("query") or a.get("song") or a.get("video") or "").strip()
    if not q:
        return ToolOutput("No query given.", ok=False)
    p = await page()
    await p.goto("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q),
                 wait_until="domcontentloaded", timeout=25000)
    await _consent(p)
    href = ""
    try:
        await p.wait_for_selector("ytd-video-renderer a#video-title", timeout=10000)
        hrefs = await p.eval_on_selector_all("ytd-video-renderer a#video-title", "els => els.map(e => e.href)")
        idx = max(0, min(int(a.get("index", 0)), len(hrefs) - 1))
        href = hrefs[idx] if hrefs else ""
    except Exception:
        m = re.search(r'"videoId":"([\w-]{11})"', await p.content())
        href = f"https://www.youtube.com/watch?v={m.group(1)}" if m else ""
    if not href:
        return ToolOutput(f"No video results for '{q}'.", ok=False)
    await p.goto(href, wait_until="domcontentloaded", timeout=25000)
    await p.bring_to_front()
    state = {}
    for _ in range(12):
        await asyncio.sleep(0.7)
        state = await _video_state(p, "play", 0)
        if state.get("ok") and not state.get("paused"):
            break
    title = (await _safe_title(p)).replace(" - YouTube", "")
    if state.get("ok") and not state.get("paused"):
        return ToolOutput(f"Now playing '{title}' on YouTube ({p.url}).", image_b64=await _preview(p))
    return ToolOutput(f"Opened '{title}' ({p.url}) but playback did not start; try media_control play.", image_b64=await _preview(p))
