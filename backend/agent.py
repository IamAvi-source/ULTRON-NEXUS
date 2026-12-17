"""Autonomous ReAct loop: plan -> act -> observe -> repeat until the goal is done."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.llm_router import generate_reply
from backend.personas import AgentTurn, parse_agent_reply
from backend.tools_registry import EmergencyStop, ToolOutput, get_tool, normalise_args, risk_reason, run_tool

Emit = Callable[[Dict[str, Any]], Awaitable[None]]
Approve = Callable[[str, Dict[str, Any], str], Awaitable[bool]]
LLM = Callable[[List[Dict[str, str]], Dict[str, Any]], Awaitable[str]]

MAX_OBS_CHARS = 3500
OLD_OBS_CHARS = 350
KEEP_FULL_OBS = 4
MAX_REPAIRS = 2
MAX_FAIL_STREAK = 6
WALL_CLOCK_LIMIT = 600.0


@dataclass
class RunResult:
    status: str  # done | failed | max_steps | stopped
    text: str
    mood: str = "NEUTRAL"
    actions: List[str] = field(default_factory=list)
    steps: int = 0


def _short(value: Any, limit: int = 160) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[: limit - 1] + "…"


class AgentRun:
    def __init__(
        self,
        goal: str,
        settings: Dict[str, Any],
        system_prompt: str,
        history: List[Dict[str, str]],
        emit: Emit,
        approve: Approve,
        llm: Optional[LLM] = None,
        context_note: str = "",
    ):
        self.goal = goal
        self.settings = settings
        self.emit = emit
        self.approve = approve
        self.llm = llm or (lambda msgs, st: generate_reply(msgs, st))
        auto = settings.get("autonomous", {})
        self.max_steps = max(1, min(int(auto.get("max_steps", 25)), 60))
        self.policy = str(auto.get("approval", "risky"))
        user_msg = goal if not context_note else f"{goal}\n\n[Context: {context_note}]"
        self.messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        self.messages.extend(history)
        self.messages.append({"role": "user", "content": user_msg})
        self._obs_idx: List[int] = []
        self.actions: List[str] = []

    def _add_observation(self, text: str):
        self.messages.append({"role": "user", "content": text})
        self._obs_idx.append(len(self.messages) - 1)
        for i in self._obs_idx[:-KEEP_FULL_OBS]:
            msg = self.messages[i]["content"]
            if len(msg) > OLD_OBS_CHARS:
                self.messages[i]["content"] = msg[:OLD_OBS_CHARS] + " …[older observation trimmed]"

    async def _ask_model(self) -> str:
        return await self.llm(self.messages, self.settings)

    async def run(self) -> RunResult:
        started = time.monotonic()
        repairs = fail_streak = repeat = 0
        last_sig = ""
        step = 0
        try:
            while step < self.max_steps:
                if time.monotonic() - started > WALL_CLOCK_LIMIT:
                    return await self._wrap_up("max_steps", "Time limit reached.")
                raw = await self._ask_model()
                turn = parse_agent_reply(raw)

                if turn.kind == "invalid":
                    repairs += 1
                    if repairs > MAX_REPAIRS:
                        return RunResult("failed", "I could not produce a valid plan for that request. Please rephrase it.", actions=self.actions, steps=step)
                    self.messages.append({"role": "assistant", "content": raw or "(empty)"})
                    self.messages.append({"role": "user", "content": 'INVALID REPLY. Respond with exactly ONE JSON object: either {"thought": "...", "tool": "...", "args": {...}} or {"final": "...", "mood": "NEUTRAL"}.'})
                    continue

                if turn.kind == "final":
                    return RunResult("done", turn.text or "Done.", turn.mood, self.actions, step)

                step += 1
                sig = turn.tool + json.dumps(turn.args, sort_keys=True, default=str) + json.dumps(turn.extra, sort_keys=True, default=str)
                repeat = repeat + 1 if sig == last_sig else 1
                last_sig = sig
                if turn.extra:
                    calls = [{"tool": turn.tool, "args": turn.args}] + [{"tool": t, "args": a} for t, a in turn.extra]
                    asst = {"thought": turn.thought, "actions": calls}
                else:
                    asst = {"thought": turn.thought, "tool": turn.tool, "args": turn.args}
                self.messages.append({"role": "assistant", "content": json.dumps(asst, ensure_ascii=False)})

                if turn.extra:
                    cap = MAX_OBS_CHARS // 2
                    obs, ok = await self._execute(step, turn, cap)
                    for t, a in turn.extra:
                        if not ok:
                            obs += f"\nOBSERVATION [{t}] SKIPPED: an earlier step in the batch did not succeed."
                            break
                        step += 1
                        o2, ok = await self._execute(step, AgentTurn("tool", turn.thought, t, a), cap)
                        obs += "\n" + o2
                else:
                    obs, ok = await self._execute(step, turn)
                fail_streak = 0 if ok else fail_streak + 1
                if repeat >= 3:
                    obs += "\nWARNING: you repeated the same call several times. Change approach or finish with a final answer."
                self._add_observation(obs)

                if repeat >= 5:
                    return RunResult("failed", "I got stuck repeating the same action, so I stopped. Tell me how you would like me to proceed.", actions=self.actions, steps=step)
                if fail_streak >= MAX_FAIL_STREAK:
                    return RunResult("failed", "Several consecutive actions failed, so I stopped to avoid doing damage. The last problem was: " + _short(obs, 120), actions=self.actions, steps=step)
            return await self._wrap_up("max_steps", "Step limit reached.")
        except EmergencyStop as exc:
            return RunResult("stopped", f"Emergency stop. {exc}", "ANGRY", self.actions, step)

    async def _wrap_up(self, status: str, why: str) -> RunResult:
        self.messages.append({"role": "user", "content": f'{why} Reply now with a {{"final": ...}} JSON summarising what was done and what remains.'})
        try:
            turn = parse_agent_reply(await self._ask_model())
            if turn.kind == "final" and turn.text:
                return RunResult(status, turn.text, turn.mood, self.actions, self.max_steps)
        except Exception:
            pass
        return RunResult(status, f"{why} I completed {len(self.actions)} actions but could not finish the whole task.", actions=self.actions, steps=self.max_steps)

    async def _execute(self, n: int, turn: AgentTurn, cap: int = MAX_OBS_CHARS) -> tuple[str, bool]:
        tool = get_tool(turn.tool)
        args = normalise_args(turn.args)
        base = {"type": "step", "n": n, "tool": turn.tool, "args": _short(args, 220), "thought": turn.thought}
        if tool is None:
            await self.emit({**base, "status": "error", "result": "unknown tool"})
            return f"OBSERVATION [{turn.tool}] ERROR: unknown tool. Available: use only the listed tools.", False

        reason = risk_reason(tool, args, self.policy)
        if reason:
            await self.emit({**base, "status": "awaiting_approval", "result": reason})
            if not await self.approve(tool.name, args, reason):
                await self.emit({**base, "status": "denied", "result": "operator denied"})
                self.actions.append(f"{tool.name} (denied)")
                return f"OBSERVATION [{tool.name}] DENIED by the operator ({reason}). Do not retry it; pick another approach or explain.", False

        await self.emit({**base, "status": "running"})
        out: ToolOutput = await run_tool(tool.name, args)
        text = out.text if len(out.text) <= cap else out.text[:cap] + "\n…[truncated]"
        await self.emit({**base, "status": "ok" if out.ok else "error", "result": _short(out.text, 900), "image": out.image_b64})
        self.actions.append(f"{tool.name}{'' if out.ok else ' (failed)'}")
        return f"OBSERVATION [{tool.name}] {'OK' if out.ok else 'ERROR'}: {text}", out.ok
