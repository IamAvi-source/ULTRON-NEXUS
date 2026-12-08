import time

from backend import tools_hermes
from backend.background_listener import BackgroundVoiceListener, INTERRUPT_RE, is_incomplete


def test_incomplete_detection():
    assert is_incomplete("open chrome and")
    assert is_incomplete("send a message to,")
    assert not is_incomplete("open chrome")


def test_fragment_merge_and_flush():
    got = []
    lst = BackgroundVoiceListener(got.append)
    lst._dispatch("open notepad and")
    assert got == []
    lst._dispatch("type hello")
    assert got == ["open notepad and type hello"]
    lst._dispatch("search for the")
    lst._held_until = time.time() - 1
    lst._flush_held()
    assert got[-1] == "search for the"


def test_barge_in_interrupts():
    hits = []
    cmds = []
    lst = BackgroundVoiceListener(cmds.append, on_interrupt=lambda: hits.append(1))
    lst._handle_barge_in("stop")
    lst._handle_barge_in("random background chatter")
    lst._handle_barge_in("ultron play music")
    assert len(hits) == 2 and cmds == ["play music"]
    assert INTERRUPT_RE.match("wait a second")


def test_memory_skills_schedule(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(tools_hermes, "MEMORY_FILE", tmp_path / "m.json")
    monkeypatch.setattr(tools_hermes, "SKILLS_FILE", tmp_path / "s.json")
    monkeypatch.setattr(tools_hermes, "SCHEDULE_FILE", tmp_path / "t.json")
    run = asyncio.run
    run(tools_hermes.t_remember({"fact": "User prefers dark mode"}))
    assert "dark mode" in run(tools_hermes.t_recall({"query": "dark"}))
    run(tools_hermes.t_save_skill({"name": "Daily Brief", "description": "d", "steps": "1. news"}))
    assert "news" in run(tools_hermes.t_use_skill({"name": "daily-brief"}))
    run(tools_hermes.t_schedule({"task": "say hi", "in_minutes": 0}))
    assert tools_hermes.due_tasks() == ["say hi"]
    assert tools_hermes.due_tasks() == []
