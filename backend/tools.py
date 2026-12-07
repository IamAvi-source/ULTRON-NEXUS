import asyncio
import datetime
import platform
import re
from typing import Any, Dict, List
import psutil

try:
    from ddgs import DDGS
except ImportError:
    DDGS = None

SEARCH_TRIGGERS = re.compile(
    r"\b(search|look up|latest|news|weather|price|stock|score|who won|current|today|2025|2026|update|release|version|what is happening|tell me about)\b",
    re.IGNORECASE,
)


def needs_web_search(user_text: str) -> bool:
    return bool(SEARCH_TRIGGERS.search(user_text or ""))


def _sync_ddg_search(query: str, max_results: int = 4) -> List[Dict[str, str]]:
    if DDGS is None:
        return []
    try:
        results = DDGS().text(query, region="us-en", safesearch="moderate", max_results=max_results)
        return results or []
    except Exception:
        return []


async def web_search(query: str, max_results: int = 4, timeout: float = 6.0) -> str:
    try:
        results = await asyncio.wait_for(
            asyncio.to_thread(_sync_ddg_search, query, max_results),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        return ""
    if not results:
        return ""
    lines = []
    for i, item in enumerate(results, 1):
        title = item.get("title", "").strip()
        body = item.get("body", "").strip()
        if title or body:
            lines.append(f"{i}. {title}: {body}")
    return "\n".join(lines)


def get_system_telemetry() -> Dict[str, Any]:
    cpu = psutil.cpu_percent(interval=None)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    now = datetime.datetime.now()
    return {
        "cpu_percent": round(cpu, 1),
        "ram_percent": round(mem.percent, 1),
        "ram_used_gb": round(mem.used / (1024 ** 3), 1),
        "ram_total_gb": round(mem.total / (1024 ** 3), 1),
        "disk_percent": round(disk.percent, 1),
        "battery_percent": round(battery.percent, 1) if battery else None,
        "battery_plugged": battery.power_plugged if battery else True,
        "os": f"{platform.system()} {platform.release()}",
        "time": now.strftime("%H:%M:%S"),
        "date": now.strftime("%a, %d %b %Y"),
    }
