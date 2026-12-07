<p align="center"><img src="installer/logo.png" width="140" alt="ULTRON-NEXUS logo" /></p>

# ULTRON-NEXUS v4 - Autonomous Windows + Web Agent

## Download
Get `ULTRON-NEXUS-Setup-4.0.0.exe` from the [Releases](../../releases/latest) page, double-click it and follow the installer. Windows may show a SmartScreen warning because the installer is unsigned: choose **More info > Run anyway**.

To build it yourself, run `build_installer.bat` (needs Python 3.10+ and Inno Setup 7).

**Author:** Avinash Narayan Bhalerao | **License:** MIT

A voice/text-driven agent with a HUD frontend. Give it a goal; it plans, acts with tools, observes the result and repeats until done (ReAct loop).

## Features
* **ReAct agent loop** (`backend/agent.py`): JSON tool calls, repeat-detection, step limit with wrap-up, instant STOP (button or `Esc`).
* **46 tools** (`backend/tools_*.py`): launch/focus apps, keyboard/mouse, UI Automation, files, shell, screenshots, web search, and a persistent-profile Edge/Chromium browser (snapshot/click/type, YouTube play, media control, ad skipping).
* **Approval layer**: risky actions (shell, file delete, etc.) ask for confirmation in the HUD. Modes: `risky` (default), `always`, `never`.
* **Fast path** (`backend/fast_path.py`): simple commands ("open example.com", "pause") run instantly with no LLM call.
* **NVIDIA Nemotron Ultra** provider (NIM API, key from build.nvidia.com) selectable in SETTINGS.
* **Liquid particle core**: a dot-swarm orb that ripples with the voice, reacts to the pointer and changes colour per state.
* **Wake word** ("Ultron" / "Jarvis") said once opens a 45 s hands-free conversation (renewed after every reply; say "goodbye" to end it) and **air gestures**: optional, need `sounddevice`, `SpeechRecognition`, `opencv-python`, `mediapipe`.
* **Mission Log** in the HUD: every step with screenshots, approvals and results.
* **Local-only server**: binds to 127.0.0.1; Host/Origin checks block other sites from driving your PC.

## Setup
**Normal users (no Python needed)**
1. Download and run `ULTRON-NEXUS-Setup-4.0.0.exe` from [Releases](../../releases/latest), then launch ULTRON-NEXUS from the Start Menu or desktop shortcut.
2. Open **SETTINGS** in the HUD and paste an API key (NVIDIA Nemotron, Groq, Gemini, Claude, OpenAI, DeepSeek, or local Ollama). Without a key only fast-path commands work.
3. The browser tools use your installed Microsoft Edge (included with Windows 10/11).

Settings and browser data are stored in `%LOCALAPPDATA%\ULTRON-NEXUS`.

**Developers (run from source, needs Python 3.10+)**
1. Double-click `install_and_run.bat`. It builds a `.venv`, installs `requirements.txt` and `requirements-optional.txt` (voice/gesture, may be skipped) and starts the HUD. Do not copy `.venv` between machines.
2. If Edge is missing, run `.venv\Scripts\python.exe -m playwright install chromium`.
3. Build the installer with `build_installer.bat` (needs Inno Setup 7).
## Notes
* Browser login state is kept in `data/browser_profile` (delete it to sign out everywhere).
* Do not run the agent on windows holding unsaved work; it types and clicks in real apps.
* Tests: `.venv\Scripts\python.exe -m pytest`.

## Troubleshooting
* *LLM not ready* badge: set an API key in Settings.
* *Wake: unavailable*: install the optional voice packages above and allow microphone access.
* Browser tools fail: confirm Edge is installed or install Playwright Chromium.
