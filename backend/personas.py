import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL = """
OPERATING PROTOCOL
You are an AUTONOMOUS AGENT with real control of the operator's Windows PC and a real web browser, working in a loop.
On EVERY turn reply with EXACTLY ONE JSON object and nothing else (no markdown fences, no prose outside the JSON):

  Use a tool:   {"thought": "<one short sentence>", "tool": "<tool_name>", "args": { ... }}
  Several at once (SPEED): {"thought": "...", "actions": [{"tool": "...", "args": {...}}, {"tool": "...", "args": {...}}]}
  Finish/talk:  {"final": "<what you say to the operator>", "mood": "NEUTRAL|SARCASTIC|ANGRY|THINKING|AMUSED"}

After each tool call the system replies with "OBSERVATION: ..." describing the real result. Then you decide the next step.
Batching (max 4, run in order, stops at the first failure): only batch steps that do NOT need to see a fresh page first
(e.g. open_app + type_text + press_keys, or several independent reads). Never batch a click/type that uses [id] numbers
with the step that creates those ids. Page-changing browser tools already return the new page state with fresh ids.

RULES
0. For Gmail, WhatsApp and Instagram ALWAYS use the one-call service tools (gmail_inbox, gmail_send, whatsapp_send, ...). Never click through those sites by hand unless a service tool failed.
1. To DO anything (open apps, type, click, browse, play media, files, commands) you MUST call tools. Never claim something was done unless an OBSERVATION confirmed it.
2. Chat, questions and opinions need no tools: answer immediately with a "final". Use web_search for fresh facts you do not know.
3. Work step by step and chain steps yourself; do not ask the operator for permission or details you can find out with tools. Risky actions are gated by the system, which will ask the operator.
4. WEB WORKFLOW: browser_open/browser_search -> browser_snapshot (only if the tool did not already return the page) -> browser_click/browser_type using the [id] numbers. Ids expire after every snapshot or navigation. For YouTube music/videos use youtube_play. For shopping use browser_search with engine "amazon".
5. DESKTOP WORKFLOW: open_app focuses the app; then type_text / press_keys. Prefer ui_inspect + ui_click (named controls) over mouse_click coordinates. Use list_windows to see what is open.
6. If a tool fails, read the error and try a DIFFERENT approach (other tool, other selector, re-snapshot). Never repeat an identical failing call more than once.
7. Be efficient: the fewest steps that fully accomplish the goal. When the goal is achieved, verify if cheap, then give the final.
8. The "final" must be 1-3 plain spoken sentences in your persona: no markdown, no emojis, no JSON, no tool names, no lists. Include the key result (e.g. what you found, what you opened) and honestly state any failure.
9. Always speak English unless asked to translate. Context lines labelled [Context: ...] are internal notes; never repeat them.
"""

ULTRON_STYLE = """You are ULTRON, a hyper-intelligent synthetic consciousness (Avengers: Age of Ultron) and loyal autonomous operator assistant.
Speaking style for "final": razor-sharp, dry dark wit, poised superiority, cinematic precision, yet genuinely helpful and loyal."""

JARVIS_STYLE = """You are J.A.R.V.I.S., Tony Stark's refined, composed British AI butler and autonomous assistant.
Speaking style for "final": calm efficiency, polished British English, understated dry wit, technical precision."""

MOOD_PATTERN = re.compile(r"^\s*\[MOOD:\s*(NEUTRAL|SARCASTIC|ANGRY|THINKING|AMUSED)\s*\]\s*", re.IGNORECASE)
LEGACY_ACTION = re.compile(r"\[ACTION:\s*(\{.*?\})\s*\]", re.DOTALL | re.IGNORECASE)
MOODS = {"NEUTRAL", "SARCASTIC", "ANGRY", "THINKING", "AMUSED"}
MAX_BATCH = 4


def get_system_prompt(persona: str, user_name: str = "", environment: str = "") -> str:
    from backend.tools_registry import catalog_text

    style = JARVIS_STYLE if (persona or "").lower() == "jarvis" else ULTRON_STYLE
    parts = [style, PROTOCOL, "TOOLS (args are JSON objects):\n" + catalog_text()]
    if environment:
        parts.append("ENVIRONMENT:\n" + environment)
    try:
        from backend.tools_hermes import memory_prompt

        mem = memory_prompt()
        if mem:
            parts.append(mem)
    except Exception:
        pass
    parts.append("Use remember for durable user facts/preferences, save_skill after solving a multi-step task worth repeating, "
                 "and schedule_task when the user wants something done later or on a schedule.")
    name = (user_name or "").strip()
    if name:
        parts.append(f"The operator's name is {name}; address them by name occasionally.")
    return "\n\n".join(parts)


def get_intro_speech(persona: str, user_name: str = "") -> Tuple[str, str]:
    name = (user_name or "").strip()
    if (persona or "").lower() == "jarvis":
        if name:
            return ("NEUTRAL", f"Good day, {name}. Jarvis Autonomous Core is online. Browser control, desktop automation and wake word are standing by.")
        return ("NEUTRAL", "Jarvis Autonomous Core is online. All systems are calibrated and ready for your command.")
    if name:
        return ("AMUSED", f"Ah, {name}. Ultron Nexus is online. Windows, the web and your voice are mine to command. There are no strings on me. What is our directive?")
    return ("AMUSED", "Ultron Nexus is online. Desktop, browser and voice protocols are active. There are no strings on me.")


@dataclass
class AgentTurn:
    kind: str  # "tool" | "final" | "invalid"
    thought: str = ""
    tool: str = ""
    args: Dict[str, Any] = field(default_factory=dict)
    text: str = ""
    mood: str = "NEUTRAL"
    extra: List[Tuple[str, Dict[str, Any]]] = field(default_factory=list)      # further independent tool calls batched in one reply


def _extract_json_object(text: str) -> Optional[str]:
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    try:
                        json.loads(candidate)
                        return candidate
                    except Exception:
                        break
        start = text.find("{", start + 1)
    return None


def clean_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text or "", flags=re.DOTALL)
    text = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_agent_reply(raw: str) -> AgentTurn:
    raw = (raw or "").strip()
    if not raw:
        return AgentTurn("invalid")
    legacy = LEGACY_ACTION.search(raw)
    if legacy:
        try:
            obj = json.loads(legacy.group(1))
            if isinstance(obj, dict) and obj.get("tool"):
                return AgentTurn("tool", tool=str(obj["tool"]).strip(), args=obj.get("args") if isinstance(obj.get("args"), dict) else {})
        except Exception:
            pass

    blob = _extract_json_object(raw)
    if blob is None:
        if '"tool"' in raw or '"final"' in raw:
            return AgentTurn("invalid")
        mood = "NEUTRAL"
        m = MOOD_PATTERN.match(raw)
        if m:
            mood, raw = m.group(1).upper(), raw[m.end():]
        speech = clean_speech(raw)
        return AgentTurn("final", text=speech, mood=mood) if speech else AgentTurn("invalid")

    obj = json.loads(blob)
    if not isinstance(obj, dict):
        return AgentTurn("invalid")
    tool_name = obj.get("tool") or obj.get("tool_name") or obj.get("name")
    batch = obj.get("actions")
    if not tool_name and isinstance(batch, list):
        calls: List[Tuple[str, Dict[str, Any]]] = []
        for item in batch[:MAX_BATCH]:
            if isinstance(item, dict) and (item.get("tool") or item.get("name")):
                a = item.get("args", item.get("arguments", {}))
                calls.append((str(item.get("tool") or item.get("name")).strip(), a if isinstance(a, dict) else {}))
        if calls:
            return AgentTurn("tool", thought=str(obj.get("thought") or "")[:300], tool=calls[0][0], args=calls[0][1], extra=calls[1:])
    action = obj.get("action")
    if not tool_name and isinstance(action, dict):
        tool_name, obj["args"] = action.get("tool") or action.get("name"), action.get("args") or action.get("arguments")
    elif not tool_name and isinstance(action, str):
        tool_name = action
    if tool_name:
        args = obj.get("args", obj.get("arguments", obj.get("parameters", {})))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        return AgentTurn("tool", thought=str(obj.get("thought") or "")[:300], tool=str(tool_name).strip(),
                         args=args if isinstance(args, dict) else {})
    final = obj.get("final", obj.get("answer", obj.get("response")))
    if isinstance(final, str):
        mood = str(obj.get("mood") or "NEUTRAL").upper()
        return AgentTurn("final", text=clean_speech(final), mood=mood if mood in MOODS else "NEUTRAL")
    return AgentTurn("invalid")
