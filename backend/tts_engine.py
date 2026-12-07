import base64
import re
import edge_tts


async def synthesize_speech_b64(text: str, persona: str = "ultron", voice_cfg: dict | None = None) -> str:
    if not text or not text.strip():
        return ""
    spoken_text = re.sub(r"\bJ\.A\.R\.V\.I\.S\.?", "Jarvis", text, flags=re.IGNORECASE)

    cfg = voice_cfg or {}
    if (persona or "").lower() == "jarvis":
        voice = cfg.get("jarvis_voice") or "en-GB-RyanNeural"
        rate = "+2%"
        pitch = "-2Hz"
    else:
        voice = cfg.get("ultron_voice") or "en-US-ChristopherNeural"
        rate = "-6%"
        pitch = "-10Hz"

    communicate = edge_tts.Communicate(text=spoken_text, voice=voice, rate=rate, pitch=pitch)
    chunks = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            chunks.append(chunk["data"])
    audio_bytes = b"".join(chunks)
    if not audio_bytes:
        raise RuntimeError("Edge-TTS returned empty audio stream.")
    return base64.b64encode(audio_bytes).decode("ascii")
