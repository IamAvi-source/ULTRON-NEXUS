"""Windows desktop, filesystem, shell and information tools."""
from __future__ import annotations

import asyncio
import base64
import ctypes
import io
import os
import platform
import re
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.tools import web_search
from backend.tools_registry import ToolOutput, tool

IS_WIN = os.name == "nt"
from backend.app_paths import DATA_ROOT
SHOT_DIR = DATA_ROOT / "data" / "screenshots"

if IS_WIN:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

APP_MAP = {
    "notepad": ("notepad.exe", "notepad"),
    "calculator": ("calc.exe", "calculator"),
    "calc": ("calc.exe", "calculator"),
    "paint": ("mspaint.exe", "paint"),
    "explorer": ("explorer.exe", "file explorer"),
    "file explorer": ("explorer.exe", "file explorer"),
    "files": ("explorer.exe", "file explorer"),
    "cmd": ("cmd.exe", "command prompt"),
    "command prompt": ("cmd.exe", "command prompt"),
    "powershell": ("powershell.exe", "powershell"),
    "terminal": ("wt.exe", "terminal"),
    "task manager": ("taskmgr.exe", "task manager"),
    "settings": ("ms-settings:", "settings"),
    "chrome": ("chrome", "chrome"),
    "edge": ("msedge", "edge"),
    "firefox": ("firefox", "firefox"),
    "vscode": ("code", "visual studio code"),
    "vs code": ("code", "visual studio code"),
    "visual studio code": ("code", "visual studio code"),
    "spotify": ("spotify", "spotify"),
    "word": ("winword", "word"),
    "excel": ("excel", "excel"),
    "powerpoint": ("powerpnt", "powerpoint"),
    "snipping tool": ("snippingtool.exe", "snipping"),
}


# --------------------------------------------------------------------------- helpers
def _pag():
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.04
    return pyautogui


def _known_folder(shell_key: str, fallback: str) -> Path:
    if IS_WIN:
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
            ) as k:
                val, _ = winreg.QueryValueEx(k, shell_key)
                if val and Path(val).exists():
                    return Path(val)
        except Exception:
            pass
    return Path.home() / fallback


def known_folders() -> Dict[str, Path]:
    return {
        "home": Path.home(),
        "desktop": _known_folder("Desktop", "Desktop"),
        "documents": _known_folder("Personal", "Documents"),
        "downloads": _known_folder("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    }


def resolve_path(raw: str) -> Path:
    raw = os.path.expandvars(os.path.expanduser((raw or "").strip().strip('"')))
    p = Path(raw)
    if p.is_absolute():
        return p
    folders = known_folders()
    parts = Path(raw).parts
    if parts and parts[0].lower() in folders:
        return folders[parts[0].lower()].joinpath(*parts[1:])
    return folders["desktop"] / raw


def _ok_ascii(text: str) -> bool:
    return all(32 <= ord(c) < 127 or c in "\r\n\t" for c in text)


def _get_clipboard() -> str:
    if not IS_WIN:
        return ""
    for _ in range(10):
        if user32.OpenClipboard(None):
            try:
                h = user32.GetClipboardData(13)
                if not h:
                    return ""
                ptr = kernel32.GlobalLock(h)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(h)
            finally:
                user32.CloseClipboard()
        time.sleep(0.05)
    return ""


def _set_clipboard(text: str) -> bool:
    if not IS_WIN:
        return False
    data = (text + "\0").encode("utf-16-le")
    for _ in range(10):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                h = kernel32.GlobalAlloc(0x0002, len(data))
                ptr = kernel32.GlobalLock(h)
                ctypes.memmove(ptr, data, len(data))
                kernel32.GlobalUnlock(h)
                user32.SetClipboardData(13, h)
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.05)
    return False


# --------------------------------------------------------------------------- windows
def _is_cloaked(hwnd) -> bool:
    try:
        cloaked = wintypes.DWORD(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return bool(cloaked.value)
    except Exception:
        return False


def list_windows() -> List[Tuple[int, str, str]]:
    """Visible, titled, non-cloaked top-level windows as (hwnd, title, process)."""
    if not IS_WIN:
        return []
    out: List[Tuple[int, str, str]] = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or _is_cloaked(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if not title or title == "Program Manager":
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pname = ""
        try:
            import psutil

            pname = psutil.Process(pid.value).name()
        except Exception:
            pass
        out.append((int(hwnd), title, pname))
        return True

    user32.EnumWindows(proc_type(cb), 0)
    return out


def active_window_title() -> str:
    if not IS_WIN:
        return ""
    try:
        hwnd = user32.GetForegroundWindow()
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return ""


def find_window(query: str) -> Optional[Tuple[int, str, str]]:
    q = (query or "").lower().strip()
    if not q:
        return None
    wins = [w for w in list_windows() if "ultron-nexus" not in w[1].lower() or "ultron" in q]
    for w in wins:
        if w[1].lower() == q:
            return w
    for w in wins:
        if q in w[1].lower() or q in w[2].lower().replace(".exe", ""):
            return w
    return None


def focus_hwnd(hwnd: int) -> bool:
    if not IS_WIN:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    # A synthetic ALT press lifts Windows' foreground-lock so SetForegroundWindow is honoured.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    for _ in range(10):
        if user32.GetForegroundWindow() == hwnd:
            time.sleep(0.15)
            return True
        time.sleep(0.05)
    return False


def focus_title(query: str, timeout: float = 5.0) -> Optional[str]:
    deadline = time.time() + timeout
    while True:
        w = find_window(query)
        if w and focus_hwnd(w[0]):
            return w[1]
        if time.time() >= deadline:
            return None
        time.sleep(0.25)


_START_APPS: Optional[List[Tuple[str, str]]] = None


def _start_apps() -> List[Tuple[str, str]]:
    global _START_APPS
    if _START_APPS is None:
        apps: List[Tuple[str, str]] = []
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                capture_output=True, text=True, timeout=25, creationflags=0x08000000,
                encoding="utf-8", errors="replace",
            )
            for line in res.stdout.splitlines():
                if "|" in line:
                    name, appid = line.rsplit("|", 1)
                    apps.append((name.strip(), appid.strip()))
        except Exception:
            pass
        _START_APPS = apps
    return _START_APPS


def _match_start_app(name: str) -> Optional[Tuple[str, str]]:
    n = name.lower().strip()
    apps = _start_apps()
    for a in apps:
        if a[0].lower() == n:
            return a
    for a in apps:
        if a[0].lower().startswith(n):
            return a
    for a in apps:
        if n in a[0].lower():
            return a
    return None


def launch_app(name: str) -> str:
    key = name.lower().strip()
    hint = key
    before = {w[0] for w in list_windows()}
    launched = ""
    entry = APP_MAP.get(key)
    if entry:
        cmd, hint = entry
        try:
            os.startfile(cmd)
            launched = cmd
        except OSError:
            exe = shutil.which(cmd)
            if exe:
                subprocess.Popen([exe])
                launched = exe
    if not launched:
        match = _match_start_app(key)
        if match:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{match[1]}"])
            launched, hint = match[0], match[0].lower()
    if not launched:
        p = Path(os.path.expandvars(key))
        try:
            os.startfile(str(p) if p.exists() else key)
            launched = key
        except OSError as exc:
            raise RuntimeError(f"Could not find or launch '{name}' ({exc}).")

    deadline = time.time() + 9
    while time.time() < deadline:
        wins = list_windows()
        fresh = [w for w in wins if w[0] not in before]
        cand = next((w for w in fresh if hint.split()[0] in w[1].lower() or hint.split()[0] in w[2].lower()), None) \
            or find_window(hint) or (fresh[0] if fresh else None)
        if cand and focus_hwnd(cand[0]):
            title = cand[1]
            if key == "notepad" and not title.lower().startswith("untitled"):
                # Never type into a document the operator already has open: start a blank tab/window.
                _pag().hotkey("ctrl", "n")
                time.sleep(0.6)
                title = active_window_title() or title
            return f"Launched '{name}' and focused window '{title}'."
        time.sleep(0.3)
    return f"Launched '{name}' but no window could be focused yet (it may still be starting)."


@tool("open_app", '{"app": "<name e.g. notepad, calculator, chrome, spotify, any installed app>"}',
      "Launch any Windows app by name (uses Start Menu search for unknown apps) and bring its window to the foreground.", timeout=30)
async def t_open_app(a):
    name = str(a.get("app") or a.get("name") or "").strip()
    if not name:
        return ToolOutput("No app name given.", ok=False)
    return await asyncio.to_thread(launch_app, name)


@tool("open_path", '{"path": "<file, folder or URL>"}', "Open a file/folder with its default Windows handler.", timeout=15)
async def t_open_path(a):
    raw = str(a.get("path") or "").strip()
    target = raw if re.match(r"^[a-z]+://", raw, re.I) else str(resolve_path(raw))
    await asyncio.to_thread(os.startfile, target)
    return f"Opened {target}"


@tool("list_windows", "{}", "List all visible top-level windows (title + process).", readonly=True, timeout=15)
async def t_list_windows(a):
    wins = await asyncio.to_thread(list_windows)
    active = await asyncio.to_thread(active_window_title)
    lines = [f"- {t} [{p}]" for _, t, p in wins if "ultron-nexus" not in t.lower()]
    return f"Active window: {active}\nOpen windows:\n" + ("\n".join(lines) or "(none)")


@tool("focus_window", '{"title": "<part of window title or process name>"}', "Bring a window to the foreground.", timeout=15)
async def t_focus_window(a):
    title = str(a.get("title") or a.get("window") or "")
    got = await asyncio.to_thread(focus_title, title, 3.0)
    return f"Focused '{got}'." if got else ToolOutput(f"No window matching '{title}'. Use list_windows.", ok=False)


@tool("window_control", '{"title": "<window>", "action": "minimize|maximize|restore|close"}',
      "Minimize, maximize, restore or close (WM_CLOSE) a window.", timeout=15)
async def t_window_control(a):
    w = find_window(str(a.get("title") or a.get("window") or ""))
    if not w:
        return ToolOutput("Window not found. Use list_windows.", ok=False)
    action = str(a.get("action") or "").lower()
    codes = {"minimize": 6, "maximize": 3, "restore": 9}
    if action in codes:
        user32.ShowWindow(w[0], codes[action])
    elif action == "close":
        user32.PostMessageW(w[0], 0x0010, 0, 0)
    else:
        return ToolOutput("action must be minimize, maximize, restore or close.", ok=False)
    return f"{action.capitalize()}d window '{w[1]}'." if action != "close" else f"Sent close to '{w[1]}'."


# --------------------------------------------------------------------------- input
def _type(text: str, press_enter: bool):
    pag = _pag()
    if len(text) > 30 or not _ok_ascii(text):
        old = _get_clipboard()
        _set_clipboard(text)
        time.sleep(0.05)
        pag.hotkey("ctrl", "v")
        time.sleep(0.2)
        if old:
            _set_clipboard(old)
    else:
        pag.write(text, interval=0.015)
    if press_enter:
        pag.press("enter")


@tool("type_text", '{"text": "<text>", "press_enter": false, "window": "<optional window to focus first>"}',
      "Type text into the focused window (focus one first or pass 'window'). Handles unicode and long text.", timeout=60)
async def t_type_text(a):
    text = str(a.get("text") or "")
    if not text:
        return ToolOutput("No text provided.", ok=False)
    win = str(a.get("window") or "").strip()
    if win:
        got = await asyncio.to_thread(focus_title, win, 4.0)
        if not got:
            return ToolOutput(f"Could not focus window '{win}'.", ok=False)
    await asyncio.sleep(0.25)
    await asyncio.to_thread(_type, text, bool(a.get("press_enter")))
    return f"Typed {len(text)} characters into '{await asyncio.to_thread(active_window_title)}'."


def _risk_keys(a):
    keys = [str(k).lower() for k in (a.get("keys") or [])]
    if "alt" in keys and "f4" in keys:
        return "Alt+F4 closes the focused window."
    return None


@tool("press_keys", '{"keys": ["ctrl","s"]}',
      "Press a key or hotkey combo (e.g. [\"enter\"], [\"ctrl\",\"a\"], [\"win\",\"d\"], [\"alt\",\"tab\"]). Optional \"repeat\": N.",
      risk=_risk_keys)
async def t_press_keys(a):
    keys = a.get("keys") or a.get("key") or []
    if isinstance(keys, str):
        keys = [k.strip() for k in re.split(r"[+,]", keys) if k.strip()]
    if not keys:
        return ToolOutput("No keys given.", ok=False)
    repeat = max(1, min(int(a.get("repeat", 1)), 50))
    pag = _pag()

    def run():
        for _ in range(repeat):
            pag.hotkey(*keys) if len(keys) > 1 else pag.press(keys[0])

    await asyncio.to_thread(run)
    return f"Pressed {'+'.join(keys)}" + (f" x{repeat}" if repeat > 1 else "")


@tool("mouse_click", '{"x": 500, "y": 400, "clicks": 1, "button": "left|right|middle"}',
      "Click at screen coordinates (omit x,y to click at the cursor). Prefer ui_click when the control has a name.")
async def t_mouse_click(a):
    pag = _pag()
    kw = {"clicks": max(1, min(int(a.get("clicks", 1)), 3)), "button": str(a.get("button", "left"))}
    if a.get("x") is not None and a.get("y") is not None:
        w, h = pag.size()
        x, y = int(a["x"]), int(a["y"])
        if not (0 <= x < w and 0 <= y < h):
            return ToolOutput(f"({x},{y}) is outside the {w}x{h} screen.", ok=False)
        await asyncio.to_thread(pag.click, x, y, **kw)
    else:
        await asyncio.to_thread(pag.click, **kw)
    return f"{kw['button'].capitalize()} click x{kw['clicks']} done."


@tool("mouse_move", '{"x": 500, "y": 400}', "Move the mouse pointer.")
async def t_mouse_move(a):
    pag = _pag()
    w, h = pag.size()
    x, y = int(a.get("x", 0)), int(a.get("y", 0))
    if not (0 <= x < w and 0 <= y < h):
        return ToolOutput(f"({x},{y}) is outside the {w}x{h} screen.", ok=False)
    await asyncio.to_thread(pag.moveTo, x, y, 0.15)
    return f"Moved pointer to ({x},{y})."


@tool("scroll", '{"direction": "up|down", "amount": 500}',
      "Scroll the wheel in the focused desktop window (use browser_scroll for web pages).")
async def t_scroll(a):
    d = str(a.get("direction") or "down").lower()
    amt = int(a.get("amount", 500))
    await asyncio.to_thread(_pag().scroll, amt if d == "up" else -amt)
    return f"Scrolled {d}."


@tool("zoom", '{"direction": "in|out|reset", "steps": 2}', "Zoom the focused app (Ctrl +/-/0).")
async def t_zoom(a):
    d = str(a.get("direction") or "in").lower()
    pag = _pag()

    def run():
        if d == "reset":
            pag.hotkey("ctrl", "0")
        else:
            for _ in range(max(1, min(int(a.get("steps", 2)), 8))):
                pag.hotkey("ctrl", "=" if d == "in" else "-")

    await asyncio.to_thread(run)
    return f"Zoomed {d}."


_MEDIA_VK = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2, "mute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF}


def media_key(cmd: str, times: int = 1):
    vk = _MEDIA_VK[cmd]
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.01)


@tool("set_volume", '{"percent": 0-100}', "Set the Windows master volume approximately (2% per step).", timeout=20)
async def t_set_volume(a):
    pct = max(0, min(100, int(a.get("percent", 50))))

    def run():
        media_key("volumedown", 50)
        media_key("volumeup", round(pct / 2))

    await asyncio.to_thread(run)
    return f"Volume set to about {pct}%."


@tool("screenshot", '{"region": [left, top, width, height] (optional)}',
      "Capture the screen to a PNG file (path returned) and show a preview in the HUD.", readonly=True, timeout=20)
async def t_screenshot(a):
    def run():
        from PIL import ImageGrab

        reg = a.get("region")
        bbox = (int(reg[0]), int(reg[1]), int(reg[0]) + int(reg[2]), int(reg[1]) + int(reg[3])) if reg else None
        img = ImageGrab.grab(bbox=bbox, all_screens=True)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOT_DIR / f"shot_{int(time.time())}.png"
        img.save(path)
        prev = img.convert("RGB")
        prev.thumbnail((720, 720))
        buf = io.BytesIO()
        prev.save(buf, "JPEG", quality=55)
        return path, img.size, base64.b64encode(buf.getvalue()).decode()

    path, size, b64 = await asyncio.to_thread(run)
    return ToolOutput(f"Screenshot {size[0]}x{size[1]} saved to {path}", image_b64=b64)


@tool("clipboard_get", "{}", "Read the clipboard text.", readonly=True, timeout=10)
async def t_clip_get(a):
    return (await asyncio.to_thread(_get_clipboard)) or "(clipboard is empty or not text)"


@tool("clipboard_set", '{"text": "<text>"}', "Put text on the clipboard.", timeout=10)
async def t_clip_set(a):
    ok = await asyncio.to_thread(_set_clipboard, str(a.get("text") or ""))
    return "Clipboard updated." if ok else ToolOutput("Clipboard busy; try again.", ok=False)


# --------------------------------------------------------------------------- UI Automation
_DANGEROUS_LABEL = re.compile(
    r"\b(buy now|place (your )?order|pay( now)?|purchase|confirm (order|payment)|delete|remove|uninstall|format|"
    r"send money|transfer|submit payment|sign out|log ?out|empty recycle)\b", re.I)


def _uia_windows():
    from pywinauto import Desktop

    return Desktop(backend="uia").windows()


def _uia_window(title: str):
    t = (title or "").lower()
    cands = [w for w in _uia_windows() if t and t in (w.window_text() or "").lower()]
    return cands[0] if cands else None


_UIA_TYPES = {"Button", "Edit", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "ListItem", "TabItem",
              "Hyperlink", "Document", "SplitButton", "TreeItem", "Slider"}


def _uia_interesting(win, limit=70):
    out = []
    for el in win.descendants():
        try:
            info = el.element_info
            ctype = info.control_type
            if ctype not in _UIA_TYPES:
                continue
            name = (info.name or "").strip()
            auto = (info.automation_id or "").strip()
            if not name and not auto:
                continue
            out.append((ctype, name, auto, el))
            if len(out) >= limit:
                break
        except Exception:
            continue
    return out


def _uia_find(win, name: str, ctype: str = ""):
    name_l = name.lower()
    items = _uia_interesting(win, 400)
    pool = [i for i in items if not ctype or i[0].lower() == ctype.lower()]
    for i in pool:
        if i[1].lower() == name_l or i[2].lower() == name_l:
            return i
    for i in pool:
        if name_l in i[1].lower():
            return i
    return None


@tool("ui_inspect", '{"window": "<part of title>"}',
      "List named clickable/typable controls of a native Windows app via UI Automation (buttons, edits, menus...).",
      readonly=True, timeout=45)
async def t_ui_inspect(a):
    def run():
        w = _uia_window(str(a.get("window") or ""))
        if not w:
            return "Window not found. Use list_windows."
        items = _uia_interesting(w)
        lines = [f"- {c} '{n}'" + (f" (id={aid})" if aid else "") for c, n, aid, _ in items]
        return f"Controls in '{w.window_text()}':\n" + ("\n".join(lines) or "(no named controls found)")

    return await asyncio.to_thread(run)


def _risk_ui_click(a):
    m = _DANGEROUS_LABEL.search(str(a.get("name") or ""))
    return f"Clicking '{a.get('name')}' looks destructive or financial." if m else None


@tool("ui_click", '{"window": "<title part>", "name": "<control name or automation id>", "control_type": "Button (optional)"}',
      "Click a named control in a native Windows app (more reliable than mouse_click).", risk=_risk_ui_click, timeout=45)
async def t_ui_click(a):
    def run():
        w = _uia_window(str(a.get("window") or ""))
        if not w:
            return ToolOutput("Window not found. Use list_windows.", ok=False)
        focus_hwnd(w.handle)
        hit = _uia_find(w, str(a.get("name") or ""), str(a.get("control_type") or ""))
        if not hit:
            return ToolOutput(f"Control '{a.get('name')}' not found. Use ui_inspect.", ok=False)
        hit[3].click_input()
        return f"Clicked {hit[0]} '{hit[1]}'."

    return await asyncio.to_thread(run)


@tool("ui_set_text", '{"window": "<title part>", "name": "<edit control name/id>", "text": "<text>"}',
      "Set the text of an edit control in a native Windows app.", timeout=45)
async def t_ui_set_text(a):
    def run():
        w = _uia_window(str(a.get("window") or ""))
        if not w:
            return ToolOutput("Window not found. Use list_windows.", ok=False)
        focus_hwnd(w.handle)
        hit = _uia_find(w, str(a.get("name") or ""), "Edit") or _uia_find(w, str(a.get("name") or ""), "Document")
        if not hit:
            return ToolOutput(f"Edit control '{a.get('name')}' not found. Use ui_inspect.", ok=False)
        text = str(a.get("text") or "")
        try:
            hit[3].set_edit_text(text)
        except Exception:
            hit[3].click_input()
            pag = _pag()
            pag.hotkey("ctrl", "a")
            _type(text, False)
        return f"Set text of '{hit[1]}'."

    return await asyncio.to_thread(run)


# --------------------------------------------------------------------------- files
@tool("list_dir", '{"path": "<folder>"}', "List a folder. Names like Desktop/Documents/Downloads resolve to the real folders.",
      readonly=True, group="system", timeout=15)
async def t_list_dir(a):
    p = resolve_path(str(a.get("path") or "Desktop"))
    if not p.is_dir():
        return ToolOutput(f"{p} is not a folder.", ok=False)
    entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:150]
    return f"{p}:\n" + "\n".join(f"{'[D]' if e.is_dir() else '[F]'} {e.name}" for e in entries)


@tool("read_file", '{"path": "<file>", "max_chars": 6000}', "Read a text file.", readonly=True, group="system", timeout=15)
async def t_read_file(a):
    p = resolve_path(str(a.get("path") or ""))
    if not p.is_file():
        return ToolOutput(f"{p} is not a file.", ok=False)
    limit = max(200, min(int(a.get("max_chars", 6000)), 20000))
    return p.read_text(encoding="utf-8", errors="replace")[:limit]


def _risk_write(a):
    if not a.get("append") and resolve_path(str(a.get("path") or "")).exists():
        return f"Overwrites existing file {resolve_path(str(a.get('path')))}."
    return None


@tool("write_file", '{"path": "<file>", "content": "<text>", "append": false}',
      "Create/overwrite (or append to) a text file. Relative paths land on the Desktop.", risk=_risk_write, group="system", timeout=15)
async def t_write_file(a):
    p = resolve_path(str(a.get("path") or ""))
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if a.get("append") else "w", encoding="utf-8") as f:
        f.write(str(a.get("content") or ""))
    return f"Wrote {p}"


@tool("delete_path", '{"path": "<file or folder>"}', "Send a file or folder to deletion (always needs approval).",
      risk=lambda a: f"Deletes {resolve_path(str(a.get('path') or ''))}.", group="system", timeout=30)
async def t_delete_path(a):
    p = resolve_path(str(a.get("path") or ""))
    if not p.exists():
        return ToolOutput(f"{p} does not exist.", ok=False)
    if p == Path(p.anchor) or p in known_folders().values():
        return ToolOutput("Refusing to delete a drive root or a user known folder.", ok=False)
    shutil.rmtree(p) if p.is_dir() else p.unlink()
    return f"Deleted {p}"


def _risk_move(a):
    return "Destination already exists." if resolve_path(str(a.get("dest") or "")).exists() else None


@tool("move_path", '{"src": "<path>", "dest": "<path>"}', "Move or rename a file/folder.", risk=_risk_move, group="system", timeout=30)
async def t_move_path(a):
    src, dest = resolve_path(str(a.get("src") or "")), resolve_path(str(a.get("dest") or ""))
    if not src.exists():
        return ToolOutput(f"{src} does not exist.", ok=False)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return f"Moved {src} -> {dest}"


# --------------------------------------------------------------------------- shell / info
_SAFE_CMD = re.compile(
    r"^\s*(Get-[A-Za-z]+|whoami|hostname|ipconfig|systeminfo|echo|Write-Output|Test-Path|tasklist|ver|dir|ls|pwd|date|Get-Date)\b"
    r"[^;&<>`$()]*?(\|\s*(Select-Object|Where-Object|Sort-Object|Format-[A-Za-z]+|Measure-Object|Out-String|Select-String)\b[^;&<>`$()]*)*$",
    re.I)


def _risk_cmd(a):
    cmd = str(a.get("command") or "")
    return None if _SAFE_CMD.match(cmd) else "Runs an arbitrary PowerShell command."


def _run_ps(cmd: str, timeout: int) -> str:
    wrapped = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + cmd
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", wrapped],
            capture_output=True, timeout=timeout, creationflags=0x08000000 if IS_WIN else 0,
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s."
    out = res.stdout.decode("utf-8", "replace").strip()
    err = res.stderr.decode("utf-8", "replace").strip()
    text = out + (f"\n[stderr] {err}" if err else "")
    return f"[exit {res.returncode}] {text}".strip()


@tool("run_command", '{"command": "<PowerShell command>", "timeout": 30}',
      "Run a PowerShell command and return its output. Read-only Get-* style commands run freely; others need approval.",
      risk=_risk_cmd, group="system", timeout=130)
async def t_run_command(a):
    cmd = str(a.get("command") or "").strip()
    if not cmd:
        return ToolOutput("No command.", ok=False)
    return await asyncio.to_thread(_run_ps, cmd, max(3, min(int(a.get("timeout", 30)), 120)))


@tool("system_info", "{}", "CPU/RAM/disk/battery/OS and known folder locations.", readonly=True, group="system", timeout=10)
async def t_system_info(a):
    from backend.tools import get_system_telemetry

    t = get_system_telemetry()
    f = known_folders()
    return (f"{platform.platform()} | CPU {t['cpu_percent']}% | RAM {t['ram_percent']}% | Disk {t['disk_percent']}% | "
            f"Battery {t['battery_percent']}\nFolders: " + ", ".join(f"{k}={v}" for k, v in f.items()))


@tool("wait", '{"seconds": 2}', "Pause for up to 30 seconds (e.g. while an app or page loads).", readonly=True, group="system", timeout=35)
async def t_wait(a):
    s = max(0.1, min(float(a.get("seconds", 1)), 30))
    await asyncio.sleep(s)
    return f"Waited {s:g}s."


@tool("web_search", '{"query": "<query>"}', "Fast web search returning titles+snippets WITHOUT opening a browser. Use for facts/news.",
      readonly=True, group="system", timeout=20)
async def t_web_search(a):
    res = await web_search(str(a.get("query") or ""), max_results=6, timeout=12)
    return res or "No results (search engine unavailable or empty)."


@tool("fetch_url", '{"url": "<https url>", "max_chars": 5000}', "Download a web page and return its readable text (no browser).",
      readonly=True, group="system", timeout=30)
async def t_fetch_url(a):
    url = str(a.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
        r = await c.get(url)
    html = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", r.text)
    text = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html)).strip()
    return f"HTTP {r.status_code} {url}\n" + text[: max(500, min(int(a.get("max_chars", 5000)), 15000))]
