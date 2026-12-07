from typing import Any, Dict, List

import asyncio
import httpx

TIMEOUT = httpx.Timeout(45.0, connect=8.0)
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_TOKENS = 1024


def normalize_messages(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Merge consecutive same-role turns and make sure the chat starts with a user turn (Claude/Gemini require it)."""
    out: List[Dict[str, str]] = []
    for m in messages:
        content = m.get("content") or ""
        if out and out[-1]["role"] == m["role"] and m["role"] != "system":
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + content}
        else:
            out.append({"role": m["role"], "content": content})
    first_non_system = next((i for i, m in enumerate(out) if m["role"] != "system"), None)
    while first_non_system is not None and first_non_system < len(out) and out[first_non_system]["role"] == "assistant":
        out.pop(first_non_system)
    return out


async def _post(client: httpx.AsyncClient, url: str, attempts: int = 3, **kw) -> httpx.Response:
    """POST with retry on transient network errors and 429/5xx."""
    last_exc: Exception | None = None
    resp: httpx.Response | None = None
    for i in range(attempts):
        try:
            resp = await client.post(url, **kw)
            if resp.status_code not in RETRY_STATUS or i == attempts - 1:
                return resp
            try:
                delay = min(float(resp.headers.get("retry-after", 0)), 6.0)
            except ValueError:
                delay = 0.0
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if i == attempts - 1:
                raise RuntimeError(f"Network error talking to the model API: {type(exc).__name__}. Check your connection.") from exc
            delay = 0.0
        await asyncio.sleep(delay or (1.0 * (i + 1)))
    if resp is not None:
        return resp
    raise RuntimeError(f"Model API unreachable: {last_exc}")


async def generate_reply(messages: List[Dict[str, str]], settings: Dict[str, Any], max_tokens: int = MAX_TOKENS) -> str:
    provider = (settings.get("provider") or "groq").lower()
    models = settings.get("models", {})
    api_keys = settings.get("api_keys", {})
    model = (models.get(provider) or "").strip()
    messages = normalize_messages(messages)

    if provider == "ollama":
        return await _call_ollama(messages, model or "qwen2.5:latest", settings.get("ollama_url", "http://localhost:11434"))

    api_key = (api_keys.get(provider) or "").strip()
    if not api_key:
        raise ValueError(
            f"No API key configured for '{provider.upper()}'. Open SETTINGS in the HUD to add your key or switch to Local Ollama."
        )

    if provider == "groq":
        return await _call_openai_compat("https://api.groq.com/openai/v1/chat/completions", api_key, model or "llama-3.3-70b-versatile", messages, max_tokens)
    if provider == "openai":
        return await _call_openai_compat("https://api.openai.com/v1/chat/completions", api_key, model or "gpt-4o-mini", messages, max_tokens)
    if provider == "deepseek":
        return await _call_openai_compat("https://api.deepseek.com/chat/completions", api_key, model or "deepseek-chat", messages, max_tokens)
    if provider == "nvidia":
        return await _call_openai_compat("https://integrate.api.nvidia.com/v1/chat/completions", api_key, model or "nvidia/llama-3.1-nemotron-ultra-253b-v1", messages, max_tokens)
    if provider == "claude":
        return await _call_claude(api_key, model or "claude-sonnet-4-6", messages, max_tokens)
    if provider == "gemini":
        return await _call_gemini(api_key, model or "gemini-3.5-flash-lite", messages, max_tokens)

    raise ValueError(f"Unsupported provider: {provider}")


async def _call_openai_compat(url: str, api_key: str, model: str, messages: List[Dict[str, str]], max_tokens: int) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "temperature": 0.4, "max_tokens": max_tokens}
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await _post(client, url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"API Error ({resp.status_code}): {resp.text[:300]}")
        return resp.json()["choices"][0]["message"]["content"] or ""


async def _call_claude(api_key: str, model: str, messages: List[Dict[str, str]], max_tokens: int) -> str:
    system_parts = [m["content"] for m in messages if m["role"] == "system"]
    chat_msgs = [m for m in messages if m["role"] != "system"]
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
    payload = {"model": model, "max_tokens": max_tokens, "system": "\n\n".join(system_parts), "messages": chat_msgs, "temperature": 0.4}
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await _post(client, "https://api.anthropic.com/v1/messages", headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"Claude Error ({resp.status_code}): {resp.text[:300]}")
        return "".join(b.get("text", "") for b in resp.json()["content"] if b.get("type") == "text")


async def _call_gemini(api_key: str, model: str, messages: List[Dict[str, str]], max_tokens: int) -> str:
    clean_model = model.replace("models/", "").strip()
    system_parts = [m["content"] for m in messages if m["role"] == "system"]
    contents = []
    for m in messages:
        if m["role"] == "system":
            continue
        role = "model" if m["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m["content"]}]})

    payload: Dict[str, Any] = {"contents": contents, "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_tokens}}
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

    candidates = [clean_model]
    for fb in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash-lite"]:
        if fb not in candidates:
            candidates.append(fb)

    last_err = ""
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for cand in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent"
            resp = await _post(client, url, attempts=2, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                try:
                    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                except (KeyError, IndexError):
                    last_err = f"Gemini returned no content on {cand} (blocked or empty)."
                    continue
            last_err = f"Gemini Error ({resp.status_code}) on {cand}: {resp.text[:250]}"
            if resp.status_code not in (404, 503, 429):
                break
    raise RuntimeError(last_err)


async def _call_ollama(messages: List[Dict[str, str]], model: str, base_url: str) -> str:
    url = f"{base_url.rstrip('/')}/api/chat"
    payload = {"model": model, "messages": messages, "stream": False, "options": {"temperature": 0.4}}
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0)) as client:
        try:
            resp = await client.post(url, json=payload)
        except httpx.ConnectError:
            raise RuntimeError(f"Cannot reach Local Ollama at {base_url}. Make sure Ollama is running (`ollama serve`).")
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama Error ({resp.status_code}): {resp.text[:300]}")
        return resp.json()["message"]["content"]
