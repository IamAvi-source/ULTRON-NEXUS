<p align="center"><img src="installer/logo.png" width="140" alt="ULTRON-NEXUS logo" /></p>

# ULTRON-NEXUS v4 - Autonomous Windows + Web Agent

## Download
Get `ULTRON-NEXUS-Setup-4.1.0.exe` from the [Releases](../../releases/latest) page, double-click it and follow the installer. Windows may show a SmartScreen warning because the installer is not yet code-signed: choose **More info > Run anyway**. To verify your download, compare `Get-FileHash .\ULTRON-NEXUS-Setup-4.1.0.exe` with `SHA256SUMS.txt` on the release page.

### New in 4.1
- **Mute**: `MIC` (Ctrl+M) mutes the microphone, `VOICE` (Ctrl+Shift+M) silences Ultron's speech.
- **Stop talking / barge-in**: `SHUT UP` button, `Esc`, or just say "stop", "wait" or "Ultron ..." while he speaks.
- **Patient listening**: a 1.4 s pause no longer ends your sentence, and trailing fragments ("open notepad and...") are merged with what you say next.
- **Hermes-style agent**: persistent memory (`remember`/`recall`/`forget`), self-saved skills (`save_skill`/`use_skill`) and a scheduler (`schedule_task`, one-off or daily) that runs tasks autonomously.

**Author:** Avinash Narayan Bhalerao | **License:** MIT

A voice/text-driven agent with a HUD frontend. Give it a goal; it plans, acts with tools, observes the result and repeats until done (ReAct loop).

## Features
* **ReAct agent loop** (`backend/agent.py`): JSON tool calls, repeat-detection, step limit with wrap-up, instant STOP (button or `Esc`).
* **60+ tools** (`backend/tools_*.py`): launch/focus apps, keyboard/mouse, UI Automation, files, shell, screenshots, web search, and a persistent-profile Edge/Chromium browser (snapshot/click/type, YouTube play, media control, ad skipping).
* **Approval layer**: risky actions (shell, file delete, etc.) ask for confirmation in the HUD. Modes: `risky` (default), `always`, `never`.
* **Fast path** (`backend/fast_path.py`): simple commands ("open example.com", "pause") run instantly with no LLM call.
* **NVIDIA Nemotron Ultra** provider (NIM API, key from build.nvidia.com) selectable in SETTINGS.
* **Shape-shifting core**: ~3,400 particles morph between forms (sphere, torus, helix, knot, galaxy, crystal, cube, ocean). It listens as a ripple torus, thinks as a fast knot and changes form to the live voice level while speaking. Aurora-glass HUD with Ultron / J.A.R.V.I.S. themes; `Ctrl+K` focuses the command bar.
* **Floating Ultron in the browser**: a draggable mini orb is injected into every page of the browser Ultron launches. Click it (or `Alt+U`) for live status, a command box, Stop and Approve/Deny. Toggle in SETTINGS ("Floating Ultron in browser"). It talks to the backend through a private Playwright binding, so websites cannot see or call it.
* **Gmail, WhatsApp and Instagram in one call each** (`backend/tools_services.py`): "check my gmail", "check whatsapp", "check instagram dms", "send an email to ravi@x.com saying ...", "send whatsapp to Mom saying ...", "dm john on instagram saying ...". Reading is instant (no LLM round-trip for these phrasings); **sending always asks for approval** unless approval mode is `never`. The agent can also batch up to 4 tool calls per LLM turn.
* **Wake word** ("Ultron" / "Jarvis") said once opens a 45 s hands-free conversation (renewed after every reply; say "goodbye" to end it) and **air gestures**: optional, need `sounddevice`, `SpeechRecognition`, `opencv-python`, `mediapipe`.
* **Mission Log** in the HUD: every step with screenshots, approvals and results.
* **Local-only server**: binds to 127.0.0.1; Host/Origin checks block other sites from driving your PC.

## Setup
**Normal users (no Python needed)**
1. Download and run `ULTRON-NEXUS-Setup-4.1.0.exe` from [Releases](../../releases/latest), then launch ULTRON-NEXUS from the Start Menu or desktop shortcut.
2. Open **SETTINGS** in the HUD and paste an API key (NVIDIA Nemotron, Groq, Gemini, Claude, OpenAI, DeepSeek, or local Ollama). Without a key only fast-path commands work.
3. The browser tools use your installed Microsoft Edge (included with Windows 10/11).

Settings and browser data are stored in `%LOCALAPPDATA%\ULTRON-NEXUS`.

**Developers (run from source, needs Python 3.10+)**
1. Double-click `install_and_run.bat`. It builds a `.venv`, installs `requirements.txt` and `requirements-optional.txt` (voice/gesture, may be skipped) and starts the HUD. Do not copy `.venv` between machines.
2. If Edge is missing, run `.venv\Scripts\python.exe -m playwright install chromium`.
3. Build the installer with `build_installer.bat` (needs Inno Setup 7).
## Notes
* Browser login state is kept in `data/browser_profile` (delete it to sign out everywhere).
* Gmail / WhatsApp / Instagram: sign in once in the Ultron browser window (scan the QR for WhatsApp Web); it is remembered afterwards. These sites change their markup often, so the page selectors are best-effort; if a service stops working, ask Ultron to take a snapshot and it can fall back to the generic browser tools.
* Do not run the agent on windows holding unsaved work; it types and clicks in real apps.
* Tests: `.venv\Scripts\python.exe -m pytest`.

## Troubleshooting
* *LLM not ready* badge: set an API key in Settings.
* *Wake: unavailable*: install the optional voice packages above and allow microphone access.
* Browser tools fail: confirm Edge is installed or install Playwright Chromium.
