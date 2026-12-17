"""Central tool registry shared by the agent loop, the fast path and the prompt builder."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union

class EmergencyStop(Exception):
    """Raised when the operator slams the mouse into a corner (PyAutoGUI fail-safe)."""


RiskCheck = Callable[[Dict[str, Any]], Optional[str]]


@dataclass
class ToolOutput:
    text: str
    image_b64: str = ""  # small JPEG preview for the HUD
    ok: bool = True
    speech: str = ""  # short spoken summary used when a fast-path command finishes without the LLM


@dataclass
class Tool:
    name: str
    signature: str
    description: str
    func: Callable[[Dict[str, Any]], Awaitable[Union[str, ToolOutput]]]
    readonly: bool = False
    risk: Optional[RiskCheck] = None
    timeout: float = 60.0
    group: str = "desktop"


REGISTRY: Dict[str, Tool] = {}


def tool(
    name: str,
    signature: str,
    description: str,
    *,
    readonly: bool = False,
    risk: Optional[RiskCheck] = None,
    timeout: float = 60.0,
    group: str = "desktop",
):
    def deco(fn):
        REGISTRY[name] = Tool(name, signature, description, fn, readonly, risk, timeout, group)
        return fn

    return deco


def get_tool(name: str) -> Optional[Tool]:
    return REGISTRY.get((name or "").strip().lower())


def risk_reason(tool_obj: Tool, args: Dict[str, Any], policy: str = "risky") -> Optional[str]:
    """Return a human readable reason when the call needs operator approval."""
    if policy == "never":
        return None
    if policy == "always" and not tool_obj.readonly:
        return f"Approval mode is ALWAYS: '{tool_obj.name}' changes state."
    if tool_obj.risk is None:
        return None
    try:
        return tool_obj.risk(args)
    except Exception:
        return f"Could not classify the risk of '{tool_obj.name}'."


def catalog_text() -> str:
    groups: Dict[str, List[Tool]] = {}
    for t in REGISTRY.values():
        groups.setdefault(t.group, []).append(t)
    titles = {"desktop": "WINDOWS DESKTOP", "browser": "WEB BROWSER", "services": "GMAIL / WHATSAPP / INSTAGRAM (one call does the whole job)",
              "system": "FILES / SHELL / INFO", "hermes": "MEMORY / SKILLS / SCHEDULER"}
    lines: List[str] = []
    for g in ("desktop", "browser", "services", "system", "hermes"):
        if g not in groups:
            continue
        lines.append(f"[{titles.get(g, g.upper())}]")
        for t in groups[g]:
            lines.append(f"- {t.name} {t.signature} :: {t.description}")
    return "\n".join(lines)


def normalise_args(args: Any) -> Dict[str, Any]:
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


async def run_tool(name: str, args: Dict[str, Any]) -> ToolOutput:
    """Execute a tool with a hard timeout; never raises."""
    t = get_tool(name)
    if t is None:
        return ToolOutput(f"Unknown tool '{name}'. Available: {', '.join(sorted(REGISTRY))}", ok=False)
    try:
        res = await asyncio.wait_for(t.func(args), timeout=t.timeout)
    except asyncio.TimeoutError:
        return ToolOutput(f"Tool '{t.name}' timed out after {int(t.timeout)}s.", ok=False)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # tool failures are observations, not crashes
        if type(exc).__name__ == "FailSafeException":
            raise EmergencyStop("PyAutoGUI fail-safe triggered (mouse in a screen corner).")
        return ToolOutput(f"Tool '{t.name}' failed: {type(exc).__name__}: {exc}", ok=False)
    if isinstance(res, ToolOutput):
        return res
    return ToolOutput(str(res))
