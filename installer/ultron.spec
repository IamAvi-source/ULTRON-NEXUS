# PyInstaller spec: builds dist\ULTRON-NEXUS\ULTRON-NEXUS.exe (one-folder, windowed)
from PyInstaller.utils.hooks import collect_all

import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = [(ROOT + "/frontend", "frontend"), (ROOT + "/config/settings.example.json", "config")]
binaries, hiddenimports = [], ["backend.server"]
for pkg in ("playwright", "edge_tts", "ddgs", "uvicorn", "pywinauto", "mediapipe", "speech_recognition", "sounddevice"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception as exc:
        print(f"skip {pkg}: {exc}")

a = Analysis([ROOT + "/main.py"], pathex=[ROOT], binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=["tkinter", "matplotlib", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ULTRON-NEXUS", console=False, icon=ROOT + "/installer/ultron.ico", version=ROOT + "/installer/version_info.txt")
coll = COLLECT(exe, a.binaries, a.datas, name="ULTRON-NEXUS")
