import collections
import math
import queue
import re
import struct
import threading
import time
from typing import Callable, Optional

try:
    import sounddevice as sd
except Exception:
    sd = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

# Wake word must open the utterance; this avoids random triggers from conversation or the assistant's own speech.
WAKE_WORD_RE = re.compile(
    r"^\W*(?:(?:hey|ok|okay|hi|yo)\W+)?(?P<wake>ultron|altron|ultran|jarvis|jervis)\b\W*(?P<cmd>.*)$",
    re.IGNORECASE | re.DOTALL,
)
FOLLOWUP_WINDOW = 8.0
# After a command the mic stays in conversation mode: no wake word needed until this much silence passes.
CONVERSATION_WINDOW = 45.0
END_CONVERSATION_RE = re.compile(
    r"^\W*(?:(?:ok|okay|thanks|thank you)\W+)?(?:stop listening|that's all|that is all|goodbye|good bye|go to sleep|bye)\b\W*$",
    re.IGNORECASE,
)


INTERRUPT_RE = re.compile(
    r"^\W*(?:(?:ok|okay|hey)\W+)?(?:ultron\W+)?(?:stop|wait|hold on|hold up|pause|quiet|silence|shut up|enough|cancel|be quiet)\b",
    re.IGNORECASE,
)
# A transcript ending on one of these is almost certainly an unfinished sentence.
DANGLING_RE = re.compile(
    r"\b(?:and|then|to|the|a|an|but|so|or|of|for|with|in|on|at|my|me|please|also|that|is|are|can|you|if|because|about|from|into|than)\W*$",
    re.IGNORECASE,
)
FRAGMENT_HOLD = 5.0
SILENCE_BLOCKS = 7  # x 0.2 s of quiet before an utterance counts as finished


def is_incomplete(text: str) -> bool:
    t = (text or "").strip()
    return bool(DANGLING_RE.search(t)) or t.endswith((",", "-", "..."))


def split_wake_word(text: str) -> Optional[str]:
    """Return the command after the wake word ('' if only the wake word was said), or None if no wake word."""
    m = WAKE_WORD_RE.match((text or "").strip())
    return m.group("cmd").strip() if m else None


class BackgroundVoiceListener:
    def __init__(
        self,
        on_command: Callable[[str], None],
        on_status: Optional[Callable[[str], None]] = None,
        sample_rate: int = 16000,
        on_interrupt: Optional[Callable[[], None]] = None,
    ):
        self.on_interrupt = on_interrupt
        self.muted = False
        self._held = ""
        self._held_until = 0.0
        self.on_command = on_command
        self.on_status = on_status
        self.sample_rate = sample_rate
        self.running = False
        self.paused = False
        self.status = "off"
        self.thread: Optional[threading.Thread] = None
        self._q: "queue.Queue[bytes]" = queue.Queue()
        self._resume_at = 0.0
        self._awaiting_until = 0.0
        self._conversation_until = 0.0

    def is_available(self) -> bool:
        return sd is not None and sr is not None

    def _set_status(self, status: str):
        if status != self.status:
            self.status = status
            if self.on_status:
                try:
                    self.on_status(status)
                except Exception:
                    pass

    def start(self) -> tuple[bool, str]:
        if self.running:
            return True, "Always-on wake-word listener already active."
        if not self.is_available():
            self._set_status("unavailable")
            return False, "Install sounddevice and SpeechRecognition to enable the wake word."
        self.running = True
        self.thread = threading.Thread(target=self._supervisor, daemon=True, name="wake-word")
        self.thread.start()
        return True, "Always-on wake-word listener active (say 'Ultron' or 'Jarvis' once, then keep talking)."

    def stop(self):
        self.running = False
        t = self.thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.5)
        self._set_status("off")

    def set_muted(self, muted: bool):
        self.muted = bool(muted)
        self._held = ""
        if self.muted:
            self._set_status("muted")
        else:
            self._set_status("conversation" if time.time() < self._conversation_until else "listening")

    def _dispatch(self, text: str):
        """Send a command, first merging it with a held unfinished fragment and holding it if it trails off."""
        now = time.time()
        if self._held and now < self._held_until:
            text = f"{self._held} {text}".strip()
        self._held = ""
        if is_incomplete(text) and len(text.split()) < 40:
            self._held, self._held_until = text, now + FRAGMENT_HOLD
            return
        self.on_command(text)

    def _flush_held(self):
        if self._held and time.time() >= self._held_until:
            text, self._held = self._held, ""
            self.on_command(text)

    def _handle_barge_in(self, text: str):
        cmd = split_wake_word(text)
        if INTERRUPT_RE.match(text.strip()) or cmd is not None:
            if self.on_interrupt:
                self.on_interrupt()
            if cmd:
                self._begin_conversation()
                self._dispatch(cmd)

    def set_paused(self, paused: bool):
        """Mute the listener while the assistant speaks so it never hears itself."""
        if paused:
            self.paused = True
        else:
            self._resume_at = time.time() + 0.6
            self.paused = False
            if self._conversation_until:
                self._conversation_until = time.time() + CONVERSATION_WINDOW
            while not self._q.empty():
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    break

    @staticmethod
    def _rms(raw_pcm: bytes) -> float:
        count = len(raw_pcm) // 2
        if count == 0:
            return 0.0
        samples = struct.unpack(f"<{count}h", raw_pcm[: count * 2])
        return math.sqrt(sum(s * s for s in samples) / count)

    def _transcribe(self, raw_pcm: bytes) -> str:
        recognizer = sr.Recognizer()
        audio_data = sr.AudioData(raw_pcm, self.sample_rate, 2)
        try:
            return recognizer.recognize_google(audio_data, language="en-US").strip()
        except sr.UnknownValueError:
            return ""
        except Exception as exc:
            print(f"[WAKE-WORD STT ERR] {exc}")
            return ""

    def _handle_text(self, text: str):
        cmd = split_wake_word(text)
        now = time.time()
        in_conversation = now < self._conversation_until
        if cmd is None:
            if (in_conversation or now < self._awaiting_until) and text.strip():
                self._awaiting_until = 0.0
                if END_CONVERSATION_RE.match(text.strip()):
                    self._end_conversation()
                    return
                self._begin_conversation()
                self._dispatch(text.strip())
            return
        if cmd:
            self._awaiting_until = 0.0
            print(f"[WAKE-WORD] '{cmd}'")
            self._begin_conversation()
            self._dispatch(cmd)
        else:
            self._awaiting_until = now + FOLLOWUP_WINDOW
            self._set_status("awaiting")

    def _begin_conversation(self):
        self._conversation_until = time.time() + CONVERSATION_WINDOW
        self._set_status("conversation")

    def _end_conversation(self):
        self._conversation_until = 0.0
        self._set_status("listening")

    def _supervisor(self):
        failures = 0
        while self.running:
            try:
                self._listen()
                failures = 0
            except Exception as exc:
                failures += 1
                self._set_status("error")
                print(f"[WAKE-WORD] microphone problem: {exc} (retrying)")
                for _ in range(min(30, 3 * failures) * 2):
                    if not self.running:
                        break
                    time.sleep(0.5)
        self._set_status("off")

    def _listen(self):
        block = int(self.sample_rate * 0.2)
        preroll = collections.deque(maxlen=3)

        def callback(indata, frames, time_info, status):
            if self.running and not self.muted and time.time() >= self._resume_at:
                self._q.put(bytes(indata))

        with sd.RawInputStream(samplerate=self.sample_rate, blocksize=block, dtype="int16", channels=1, callback=callback):
            self._set_status("listening")
            noise_floor = 200.0
            recording = False
            silent = 0
            buf = bytearray()
            while self.running:
                try:
                    chunk = self._q.get(timeout=0.4)
                except queue.Empty:
                    now = time.time()
                    self._flush_held()
                    if self.status == "awaiting" and now > self._awaiting_until:
                        self._set_status("listening")
                    elif self.status == "conversation" and not self.paused and now > self._conversation_until:
                        self._end_conversation()
                    continue
                level = self._rms(chunk)
                if self.paused and self.on_interrupt:
                    threshold = max(1800.0, noise_floor * 6.0)
                else:
                    threshold = max(350.0, noise_floor * 2.8)
                if level >= threshold:
                    if not recording:
                        recording = True
                        buf.clear()
                        for c in preroll:
                            buf.extend(c)
                    buf.extend(chunk)
                    silent = 0
                else:
                    if not recording:
                        noise_floor = 0.95 * noise_floor + 0.05 * level
                        preroll.append(chunk)
                    else:
                        buf.extend(chunk)
                        silent += 1
                if recording and (silent >= (3 if self.paused else SILENCE_BLOCKS) or len(buf) >= 35 * block * 2):
                    recording = False
                    pcm, buf, silent = bytes(buf), bytearray(), 0
                    preroll.clear()
                    if len(pcm) < int(self.sample_rate * 2 * 0.5):
                        continue
                    text = self._transcribe(pcm)
                    if text:
                        if self.paused:
                            self._handle_barge_in(text)
                        else:
                            self._handle_text(text)
            self._set_status("off")
