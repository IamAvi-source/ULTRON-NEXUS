"""ULTRON-NEXUS v4 server: HTTP + WebSocket front for the autonomous agent."""
from __future__ import annotations

import asyncio
import datetime
import json
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, File, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import fast_path, overlay, tools_browser, tools_hermes, tools_services, tools_system  # noqa: F401  (importing registers the tools)
from backend.agent import AgentRun, RunResult
from backend.background_listener import BackgroundVoiceListener
from backend.config_manager import get_public_settings, load_settings, save_settings
from backend.gesture_controller import IronManGestureController
from backend.personas import clean_speech, get_intro_speech, get_system_prompt
from backend.tools import get_system_telemetry
from backend.tools_registry import REGISTRY, EmergencyStop, get_tool, risk_reason, run_tool
from backend.tts_engine import synthesize_speech_b64

from backend.app_paths import DATA_ROOT, RESOURCE_DIR
FRONTEND_DIR = RESOURCE_DIR / "frontend"

MAX_HISTORY = 10
MAX_QUEUE = 4
MAX_TEXT = 2000
APPROVAL_TIMEOUT = 120.0
TTS_TIMEOUT = 12.0
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _hostname(value: str) -> str:
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value.split("]")[0] + "]"
    return value.split(":")[0]


class LocalOnlyMiddleware:
    """Blocks DNS-rebinding (bad Host) and cross-site requests (foreign Origin) to this local-only control server."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host_ok = _hostname(headers.get("host", "")) in LOCAL_HOSTS
        origin = headers.get("origin")
        origin_ok = origin is None or _hostname(urlsplit(origin).netloc) in LOCAL_HOSTS
        if host_ok and origin_ok:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        body = b'{"error":"forbidden origin or host"}'
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def _llm_ready(settings: Dict[str, Any]) -> bool:
    provider = settings.get("provider", "groq")
    return provider == "ollama" or bool((settings.get("api_keys", {}).get(provider) or "").strip())


def _short(text: str, limit: int = 140) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Orchestrator:
    """Runs one command at a time; the WebSocket loop stays free for stop/approval messages."""

    def __init__(self):
        self.clients: List[WebSocket] = []
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.queue: "asyncio.Queue[tuple[str, str]]" = asyncio.Queue()
        self.worker: Optional[asyncio.Task] = None
        self.current: Optional[asyncio.Task] = None
        self.busy = False
        self.closing = False
        self.history: List[Dict[str, str]] = []
        self.approvals: Dict[str, asyncio.Future] = {}
        self.wake_status = "off"

    async def broadcast(self, payload: Dict[str, Any]):
        overlay.notify(payload)
        for ws in list(self.clients):
            try:
                await ws.send_json(payload)
            except Exception:
                if ws in self.clients:
                    self.clients.remove(ws)

    async def overlay_command(self, kind: str, data: Dict[str, Any]):
        """Commands coming from the floating mini-HUD inside the automation browser."""
        if kind == "chat":
            await self.submit(data.get("text", ""), "overlay")
        elif kind == "stop":
            await self.stop(announce=True)
        elif kind == "approval":
            await self.resolve_approval(data.get("id", ""), bool(data.get("approved")))

    def broadcast_threadsafe(self, payload: Dict[str, Any]):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)

    def submit_threadsafe(self, text: str, source: str):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.submit(text, source), self.loop)

    async def start(self):
        self.loop = asyncio.get_running_loop()
        overlay.set_handler(self.overlay_command)
        self.worker = asyncio.create_task(self._worker())

    async def shutdown(self):
        self.closing = True
        self.cancel_all()
        if self.worker:
            self.worker.cancel()

    async def submit(self, text: str, source: str = "text"):
        text = (text or "").strip()[:MAX_TEXT]
        if not text:
            return
        if fast_path.is_stop_command(text):
            await self.broadcast({"type": "user", "text": text, "source": source})
            await self.stop(announce=True)
            return
        if self.queue.qsize() >= MAX_QUEUE:
            await self.broadcast({"type": "error", "message": "Too many pending commands. Say 'stop' to clear them."})
            return
        await self.broadcast({"type": "user", "text": text, "source": source})
        if self.busy:
            await self.broadcast({"type": "status", "state": "QUEUED", "detail": f"QUEUED: {_short(text, 60)}"})
        await self.queue.put((text, source))

    def cancel_all(self):
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        for fut in list(self.approvals.values()):
            if not fut.done():
                fut.set_result(False)
        if self.current and not self.current.done():
            self.current.cancel()

    async def stop(self, announce: bool = False):
        was_busy = self.busy
        self.cancel_all()
        if announce and not was_busy:
            await self._reply("Nothing is running right now.", "NEUTRAL", [], 0, "SYSTEM", speak=False)

    async def resolve_approval(self, approval_id: str, approved: bool):
        fut = self.approvals.get(approval_id)
        if fut and not fut.done():
            fut.set_result(bool(approved))

    async def _worker(self):
        while True:
            text, source = await self.queue.get()
            self.busy = True
            self.current = asyncio.create_task(self._handle(text, source))
            try:
                await self.current
            except asyncio.CancelledError:
                if self.closing:
                    raise
                await self.broadcast({"type": "run_end", "status": "stopped"})
                await self._reply("Stopped. Standing by.", "NEUTRAL", [], 0, "SYSTEM")
            except Exception as exc:  # never let one bad command kill the worker
                print(f"[ORCHESTRATOR] {type(exc).__name__}: {exc}")
                await self.broadcast({"type": "run_end", "status": "failed"})
                await self.broadcast({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
            finally:
                self.busy = False
                self.current = None
                await self.broadcast({"type": "status", "state": "IDLE", "detail": "STANDING BY"})

    async def _approve(self, tool_name: str, args: Dict[str, Any], reason: str) -> bool:
        if not self.clients:
            return False
        approval_id = uuid.uuid4().hex[:10]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.approvals[approval_id] = fut
        await self.broadcast({"type": "approval_request", "id": approval_id, "tool": tool_name,
                              "args": _short(json.dumps(args, ensure_ascii=False, default=str), 300), "reason": reason,
                              "timeout": APPROVAL_TIMEOUT})
        try:
            return await asyncio.wait_for(fut, APPROVAL_TIMEOUT)
        except asyncio.TimeoutError:
            return False
        finally:
            self.approvals.pop(approval_id, None)
            await self.broadcast({"type": "approval_closed", "id": approval_id})

    async def _environment(self) -> str:
        def gather() -> str:
            lines = [f"Now: {datetime.datetime.now().strftime('%A, %B %d, %Y %I:%M %p')}"]
            try:
                lines.append(f"Active window: {tools_system.active_window_title() or 'none'}")
                lines.append("Folders: " + ", ".join(f"{k}={v}" for k, v in tools_system.known_folders().items()))
            except Exception:
                pass
            return "\n".join(lines)

        return await asyncio.to_thread(gather)

    async def _handle(self, text: str, source: str):
        t0 = time.perf_counter()
        settings = load_settings()
        auto = settings.get("autonomous", {})
        persona = settings.get("persona", "ultron")
        tools_browser.configure(auto)

        if not auto.get("enabled", True):
            await self._reply("Autonomous control is disabled in settings. Enable it to let me act on your PC.", "NEUTRAL", [], t0, settings.get("provider", ""))
            return

        await self.broadcast({"type": "run_start", "goal": text})
        await self.broadcast({"type": "status", "state": "THINKING", "detail": f"DIRECTIVE: {_short(text, 80)}"})

        failure_note = ""
        if auto.get("fast_path", True):
            actions = fast_path.infer_actions(text)
            if actions:
                result = await self._run_fast(actions, settings)
                if result.status == "done":
                    self._remember(text, result)
                    await self.broadcast({"type": "run_end", "status": "done"})
                    await self._reply(result.text, result.mood, result.actions, t0, "FAST-PATH")
                    return
                failure_note = f"A direct attempt failed: {result.text}"
                if not _llm_ready(settings):
                    await self.broadcast({"type": "run_end", "status": "failed"})
                    await self._reply(result.text, "ANGRY", result.actions, t0, "FAST-PATH")
                    return

        if not _llm_ready(settings):
            await self.broadcast({"type": "run_end", "status": "failed"})
            await self._reply(
                "I need a language model to handle that. Add an API key in settings. Simple commands like opening apps still work without one.",
                "NEUTRAL", [], t0, "SYSTEM")
            return

        env = await self._environment()
        system_prompt = get_system_prompt(persona, settings.get("user_name", ""), env)
        run = AgentRun(text, settings, system_prompt, self.history[-MAX_HISTORY * 2:], self.broadcast, self._approve,
                       context_note=failure_note)
        try:
            result = await run.run()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            result = RunResult("failed", f"The language model failed: {_short(str(exc), 160)}", "ANGRY", run.actions, 0)
        self._remember(text, result)
        await self.broadcast({"type": "run_end", "status": result.status})
        await self._reply(result.text, result.mood, result.actions, t0, settings.get("provider", ""), steps=result.steps)

    def _remember(self, user_text: str, result: RunResult):
        final = {"final": result.text, "mood": result.mood}
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": json.dumps(final, ensure_ascii=False)})
        del self.history[:-MAX_HISTORY * 2]

    async def _run_fast(self, actions: List[Dict[str, Any]], settings: Dict[str, Any]) -> RunResult:
        policy = str(settings.get("autonomous", {}).get("approval", "risky"))
        done: List[str] = []
        last_text = ""
        last_speech = ""
        for n, act in enumerate(actions, 1):
            tool = get_tool(act["tool"])
            args = act.get("args", {})
            base = {"type": "step", "n": n, "tool": act["tool"], "args": _short(json.dumps(args, ensure_ascii=False), 220), "thought": ""}
            if tool is None:
                return RunResult("failed", f"Unknown tool {act['tool']}.", actions=done)
            reason = risk_reason(tool, args, policy)
            if reason:
                await self.broadcast({**base, "status": "awaiting_approval", "result": reason})
                if not await self._approve(tool.name, args, reason):
                    await self.broadcast({**base, "status": "denied", "result": "operator denied"})
                    return RunResult("failed", "Understood. I will not do that.", "NEUTRAL", done)
            await self.broadcast({**base, "status": "running"})
            try:
                out = await run_tool(tool.name, args)
            except EmergencyStop as exc:
                return RunResult("stopped", f"Emergency stop. {exc}", "ANGRY", done)
            await self.broadcast({**base, "status": "ok" if out.ok else "error", "result": _short(out.text, 900), "image": out.image_b64})
            if not out.ok:
                return RunResult("failed", f"That did not work: {_short(out.text, 200)}", "ANGRY", done)
            done.append(tool.name)
            last_text = out.text
            last_speech = out.speech
        return RunResult("done", self._fast_ack(actions, last_text, settings.get("persona", "ultron"), last_speech),
                         "NEUTRAL", done, len(done))

    @staticmethod
    def _fast_ack(actions: List[Dict[str, Any]], last_text: str, persona: str, speech: str = "") -> str:
        if speech:
            return speech
        first = " ".join(last_text.split())
        if len(actions) == 1 and first and len(first) <= 110:
            return first.rstrip(".") + "."
        return "Done, sir." if persona == "jarvis" else "Done."

    async def _reply(self, text: str, mood: str, actions: List[str], t0, provider: str, steps: int = 0, speak: bool = True):
        settings = load_settings()
        text = clean_speech(text) or "Done."
        audio, warn = ("", "")
        if speak:
            audio, warn = await _try_tts(text, settings.get("persona", "ultron"), settings.get("voice", {}))
        latency = int((time.perf_counter() - t0) * 1000) if t0 else 0
        await self.broadcast({"type": "reply", "text": text, "mood": mood, "persona": settings.get("persona", "ultron"),
                              "audio_b64": audio, "tts_warning": warn, "latency_ms": latency,
                              "actions_executed": actions, "steps": steps, "provider": provider})


ORCH = Orchestrator()
GESTURES = IronManGestureController(on_gesture=lambda label: ORCH.broadcast_threadsafe({"type": "gesture", "label": label}))
WAKE = BackgroundVoiceListener(
    on_command=lambda text: ORCH.submit_threadsafe(text, "voice"),
    on_status=lambda status: (setattr(ORCH, "wake_status", status), ORCH.broadcast_threadsafe({"type": "wake", "status": status})),
    on_interrupt=lambda: ORCH.broadcast_threadsafe({"type": "interrupt"}),
)


async def _try_tts(text: str, persona: str, voice_cfg: dict) -> tuple[str, str]:
    if not voice_cfg.get("enabled", True):
        return "", ""
    try:
        return await asyncio.wait_for(synthesize_speech_b64(text, persona=persona, voice_cfg=voice_cfg), TTS_TIMEOUT), ""
    except Exception as exc:
        print(f"[TTS WARNING] {type(exc).__name__}: {exc}")
        return "", "Neural voice unavailable; using the browser voice."


async def _telemetry_loop():
    while True:
        await asyncio.sleep(2.5)
        if ORCH.clients:
            try:
                data = await asyncio.to_thread(get_system_telemetry)
                await ORCH.broadcast({"type": "telemetry", "data": data})
            except Exception as exc:
                print(f"[TELEMETRY] {exc}")


async def _scheduler_loop():
    while True:
        await asyncio.sleep(20)
        try:
            for task in tools_hermes.due_tasks():
                await ORCH.submit(f"[Scheduled task] {task}", "scheduler")
        except Exception as exc:
            print(f"[SCHEDULER] {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await ORCH.start()
    tools_browser.configure(load_settings().get("autonomous", {}))
    telemetry = asyncio.create_task(_telemetry_loop())
    scheduler = asyncio.create_task(_scheduler_loop())
    if load_settings().get("wake_word", {}).get("enabled", True):
        WAKE.start()
    try:
        yield
    finally:
        telemetry.cancel()
        scheduler.cancel()
        await ORCH.shutdown()
        await asyncio.to_thread(WAKE.stop)
        await asyncio.to_thread(GESTURES.stop)
        await tools_browser.shutdown()


app = FastAPI(title="ULTRON-NEXUS v4 Autonomous Core", lifespan=lifespan)
app.add_middleware(LocalOnlyMiddleware)
class NoCacheStaticFiles(StaticFiles):
    """Always revalidate UI assets so frontend updates show up without a hard refresh."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", NoCacheStaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"), headers={"Cache-Control": "no-store"})


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


@app.get("/api/settings")
async def api_get_settings():
    return JSONResponse(get_public_settings())


@app.post("/api/settings")
async def api_update_settings(payload: Dict[str, Any]):
    save_settings(payload)
    settings = load_settings()
    tools_browser.configure(settings.get("autonomous", {}))
    return JSONResponse({"status": "ok", "settings": get_public_settings()})


@app.get("/api/status")
async def api_status():
    settings = load_settings()
    return JSONResponse({
        "busy": ORCH.busy, "queued": ORCH.queue.qsize(), "tools": len(REGISTRY),
        "provider": settings.get("provider"), "llm_ready": _llm_ready(settings),
        "wake": ORCH.wake_status, "wake_available": WAKE.is_available(),
        "gestures": GESTURES.running, "browser_available": tools_browser.available(),
    })


@app.post("/api/stop")
async def api_stop():
    await ORCH.stop()
    return JSONResponse({"status": "stopped"})


@app.post("/api/gestures/toggle")
async def api_toggle_gestures():
    if GESTURES.running:
        await asyncio.to_thread(GESTURES.stop)
        return JSONResponse({"active": False, "message": "Air gestures deactivated."})
    ok, msg = GESTURES.start()
    return JSONResponse({"active": ok, "message": msg})


@app.post("/api/wake/toggle")
async def api_toggle_wake():
    if WAKE.running:
        await asyncio.to_thread(WAKE.stop)
        save_settings({"wake_word": {"enabled": False}})
        return JSONResponse({"active": False, "message": "Wake word disabled."})
    ok, msg = WAKE.start()
    if ok:
        save_settings({"wake_word": {"enabled": True}})
    return JSONResponse({"active": ok, "message": msg})


@app.post("/api/clear")
async def api_clear_history():
    ORCH.history.clear()
    return JSONResponse({"status": "cleared"})


@app.get("/api/telemetry")
async def api_telemetry():
    return JSONResponse(await asyncio.to_thread(get_system_telemetry))


@app.post("/api/stt/groq")
async def api_groq_whisper(audio: UploadFile = File(...)):
    settings = load_settings()
    api_key = (settings.get("api_keys", {}).get("groq") or "").strip()
    if not api_key:
        return JSONResponse({"error": "Groq API key not set for Whisper STT."}, status_code=400)
    raw = await audio.read()
    if len(raw) > 10_000_000:
        return JSONResponse({"error": "Audio too large."}, status_code=413)
    files = {"file": (audio.filename or "voice.webm", raw, audio.content_type or "audio/webm")}
    data = {"model": "whisper-large-v3-turbo", "language": "en", "response_format": "json"}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post("https://api.groq.com/openai/v1/audio/transcriptions",
                                     headers={"Authorization": f"Bearer {api_key}"}, data=data, files=files)
    except httpx.HTTPError as exc:
        return JSONResponse({"error": f"Whisper request failed: {type(exc).__name__}"}, status_code=502)
    if resp.status_code >= 400:
        return JSONResponse({"error": resp.text[:250]}, status_code=resp.status_code)
    return JSONResponse({"text": resp.json().get("text", "").strip()})


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ORCH.clients.append(ws)
    try:
        await ws.send_json({"type": "telemetry", "data": await asyncio.to_thread(get_system_telemetry)})
        await ws.send_json({"type": "wake", "status": ORCH.wake_status})
        await ws.send_json({"type": "status", "state": "THINKING" if ORCH.busy else "IDLE",
                            "detail": "WORKING" if ORCH.busy else "STANDING BY"})
        while True:
            try:
                msg = json.loads(await ws.receive_text())
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            kind = msg.get("type")
            if kind == "chat":
                await ORCH.submit(str(msg.get("text") or ""), "voice" if msg.get("source") == "voice" else "text")
            elif kind == "stop":
                await ORCH.stop(announce=True)
            elif kind == "approval":
                await ORCH.resolve_approval(str(msg.get("id") or ""), bool(msg.get("approved")))
            elif kind == "mute":
                WAKE.set_muted(bool(msg.get("value")))
            elif kind == "speaking":
                WAKE.set_paused(bool(msg.get("value")))
            elif kind == "intro":
                settings = load_settings()
                if settings.get("voice", {}).get("intro_enabled", True):
                    persona = settings.get("persona", "ultron")
                    mood, intro = get_intro_speech(persona, settings.get("user_name", ""))
                    audio, warn = await _try_tts(intro, persona, settings.get("voice", {}))
                    await ws.send_json({"type": "reply", "text": intro, "mood": mood, "persona": persona, "audio_b64": audio,
                                        "tts_warning": warn, "latency_ms": 0, "actions_executed": [], "steps": 0,
                                        "provider": "SYSTEM", "is_intro": True})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if ws in ORCH.clients:
            ORCH.clients.remove(ws)
        if not ORCH.clients:
            WAKE.set_paused(False)
