"""Hermes-style agent capabilities: persistent memory, self-written skills and a task scheduler."""
from __future__ import annotations

import datetime
import json
import re
import threading
import time
import uuid
from typing import Any, Dict, List

from backend.app_paths import DATA_ROOT
from backend.tools_registry import tool

_LOCK = threading.Lock()
MEMORY_FILE = DATA_ROOT / "memory.json"
SKILLS_FILE = DATA_ROOT / "skills.json"
SCHEDULE_FILE = DATA_ROOT / "schedule.json"
MAX_MEMORIES = 300


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


# ---------- memory ----------

def search_memory(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    q = _words(query)
    scored = []
    for m in _load(MEMORY_FILE, []):
        overlap = len(q & _words(m["text"]))
        if overlap or not q:
            scored.append((overlap, m["ts"], m))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [m for _, _, m in scored[:limit]]


def memory_prompt(query: str = "") -> str:
    """Compact block of remembered facts for the system prompt."""
    items = search_memory(query, 6) if query else _load(MEMORY_FILE, [])[-6:]
    skills = _load(SKILLS_FILE, {})
    out = []
    if items:
        out.append("LONG-TERM MEMORY (facts you saved earlier):\n" + "\n".join(f"- {m['text']}" for m in items))
    if skills:
        out.append("LEARNED SKILLS (call use_skill to load the steps): " + ", ".join(sorted(skills)))
    return "\n".join(out)


@tool("remember", '{"fact": "<durable fact about the user, their PC or preferences>"}',
      "Save a fact to long-term memory so it survives restarts.", timeout=10, group="hermes")
async def t_remember(a):
    fact = str(a.get("fact") or "").strip()[:500]
    if not fact:
        return "Nothing to remember."
    with _LOCK:
        mem = _load(MEMORY_FILE, [])
        if not any(m["text"].lower() == fact.lower() for m in mem):
            mem.append({"id": uuid.uuid4().hex[:8], "text": fact, "ts": time.time()})
        _save(MEMORY_FILE, mem[-MAX_MEMORIES:])
    return f"Remembered: {fact}"


@tool("recall", '{"query": "<topic>"}', "Search long-term memory.", readonly=True, timeout=10, group="hermes")
async def t_recall(a):
    hits = search_memory(str(a.get("query") or ""), 10)
    return "\n".join(f"- {m['text']}" for m in hits) or "No matching memories."


@tool("forget", '{"query": "<words identifying the memory to delete>"}', "Delete matching memories.", timeout=10, group="hermes")
async def t_forget(a):
    q = _words(str(a.get("query") or ""))
    if not q:
        return "Say what to forget."
    with _LOCK:
        mem = _load(MEMORY_FILE, [])
        keep = [m for m in mem if not (q & _words(m["text"]))]
        _save(MEMORY_FILE, keep)
    return f"Forgot {len(mem) - len(keep)} memories."


# ---------- skills ----------

@tool("save_skill", '{"name": "<short-name>", "description": "<when to use it>", "steps": "<numbered playbook of tool calls/steps>"}',
      "Save a reusable playbook after you solved a multi-step task, so you can repeat it faster later.", timeout=10, group="hermes")
async def t_save_skill(a):
    name = re.sub(r"[^a-z0-9_-]+", "-", str(a.get("name") or "").lower()).strip("-")[:40]
    steps = str(a.get("steps") or "").strip()[:3000]
    if not name or not steps:
        return "A skill needs a name and steps."
    with _LOCK:
        skills = _load(SKILLS_FILE, {})
        skills[name] = {"description": str(a.get("description") or "")[:300], "steps": steps, "uses": skills.get(name, {}).get("uses", 0)}
        _save(SKILLS_FILE, skills)
    return f"Skill '{name}' saved."


@tool("list_skills", "{}", "List learned skills.", readonly=True, timeout=10, group="hermes")
async def t_list_skills(a):
    skills = _load(SKILLS_FILE, {})
    return "\n".join(f"- {n}: {s['description']}" for n, s in skills.items()) or "No skills learned yet."


@tool("use_skill", '{"name": "<skill name>"}', "Load a learned skill's steps, then carry them out.", readonly=True, timeout=10, group="hermes")
async def t_use_skill(a):
    name = str(a.get("name") or "").lower()
    with _LOCK:
        skills = _load(SKILLS_FILE, {})
        s = skills.get(name)
        if not s:
            return f"No skill named '{name}'. Known: {', '.join(skills) or 'none'}"
        s["uses"] = s.get("uses", 0) + 1
        _save(SKILLS_FILE, skills)
    return f"Skill '{name}' — {s['description']}\nSteps:\n{s['steps']}"


# ---------- scheduler ----------

@tool("schedule_task",
      '{"task": "<what to do, phrased as a command>", "in_minutes": 0, "daily_at": "<HH:MM 24h, optional>"}',
      "Schedule a task to run later (once after in_minutes, or every day at daily_at). It runs autonomously.",
      timeout=10, group="hermes")
async def t_schedule(a):
    task = str(a.get("task") or "").strip()[:500]
    if not task:
        return "Describe the task."
    entry: Dict[str, Any] = {"id": uuid.uuid4().hex[:6], "task": task}
    daily = str(a.get("daily_at") or "").strip()
    if daily:
        if not re.fullmatch(r"\d{1,2}:\d{2}", daily):
            return "daily_at must look like 07:30."
        entry["daily_at"] = daily
        entry["last_day"] = ""
        when = f"every day at {daily}"
    else:
        minutes = max(0.0, float(a.get("in_minutes") or 0))
        entry["run_at"] = time.time() + minutes * 60
        when = f"in {minutes:g} minutes"
    with _LOCK:
        items = _load(SCHEDULE_FILE, [])
        items.append(entry)
        _save(SCHEDULE_FILE, items)
    return f"Scheduled '{task}' {when} (id {entry['id']})."


@tool("list_schedule", "{}", "List scheduled tasks.", readonly=True, timeout=10, group="hermes")
async def t_list_schedule(a):
    items = _load(SCHEDULE_FILE, [])
    return "\n".join(f"- {i['id']}: {i['task']} ({'daily ' + i['daily_at'] if 'daily_at' in i else 'once'})" for i in items) or "Nothing scheduled."


@tool("cancel_schedule", '{"id": "<schedule id or all>"}', "Cancel a scheduled task.", timeout=10, group="hermes")
async def t_cancel_schedule(a):
    target = str(a.get("id") or "").strip()
    with _LOCK:
        items = _load(SCHEDULE_FILE, [])
        keep = [] if target == "all" else [i for i in items if i["id"] != target]
        _save(SCHEDULE_FILE, keep)
    return f"Cancelled {len(items) - len(keep)} task(s)."


def due_tasks(now: datetime.datetime | None = None) -> List[str]:
    """Pop and return the tasks that are due; daily tasks stay scheduled."""
    now = now or datetime.datetime.now()
    due: List[str] = []
    with _LOCK:
        items = _load(SCHEDULE_FILE, [])
        keep = []
        for i in items:
            if "run_at" in i:
                if time.time() >= i["run_at"]:
                    due.append(i["task"])
                    continue
            elif "daily_at" in i:
                h, m = (int(x) for x in i["daily_at"].split(":"))
                today = now.strftime("%Y-%m-%d")
                if i.get("last_day") != today and (now.hour, now.minute) >= (h, m):
                    i["last_day"] = today
                    due.append(i["task"])
            keep.append(i)
        if due:
            _save(SCHEDULE_FILE, keep)
    return due
