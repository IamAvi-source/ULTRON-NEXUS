import os
import shutil
import subprocess
import threading
import time
import webbrowser
import socket
import sys
import uvicorn

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"


def open_hud_window():
    time.sleep(1.3)
    browsers = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for b in browsers:
        if b and os.path.exists(b):
            try:
                subprocess.Popen(
                    [b, f"--app={URL}", "--window-size=1360,820", "--autoplay-policy=no-user-gesture-required"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    webbrowser.open(URL)


if __name__ == "__main__":
    if sys.stdout is None or sys.stderr is None:
        # Windowed (no console) build: send output to a log file so print()/uvicorn do not crash.
        from backend.app_paths import DATA_ROOT
        DATA_ROOT.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(DATA_ROOT / "ultron.log", "a", encoding="utf-8", buffering=1)
    with socket.socket() as probe:
        if probe.connect_ex((HOST, PORT)) == 0:
            webbrowser.open(URL)
            sys.exit(0)
    print("=" * 66)
    print("  ULTRON-NEXUS v4 // FULL AUTONOMOUS AI + ALWAYS-ON WAKE WORD")
    print("  Created by Avinash Narayan Bhalerao")
    print(f"  HUD Interface: {URL}")
    print("  Say 'Ultron ...' or 'Jarvis ...' anytime, even over YouTube!")
    print("=" * 66)
    threading.Thread(target=open_hud_window, daemon=True).start()
    from backend.server import app

    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", log_config=None)
