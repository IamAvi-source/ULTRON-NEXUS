import asyncio
import json

import pytest

from backend import config_manager, fast_path
from backend.agent import AgentRun
from backend.background_listener import split_wake_word
from backend.personas import parse_agent_reply
from backend.tools_registry import REGISTRY, ToolOutput, tool


def test_parse_tool_and_final():
    t = parse_agent_reply('Sure!\n{"thought": "open", "tool": "open_app", "args": {"app": "calculator"}}')
    assert (t.kind, t.tool, t.args) == ("tool", "open_app", {"app": "calculator"})
    f = parse_agent_reply('```json\n{"final": "All done.", "mood": "AMUSED"}\n```')
    assert (f.kind, f.text, f.mood) == ("final", "All done.", "AMUSED")


def test_parse_plain_and_invalid():
    assert parse_agent_reply("Hello there").kind == "final"
    assert parse_agent_reply("").kind == "invalid"
    assert parse_agent_reply('{"tool": "x", "args": {').kind == "invalid"


def test_parse_braces_inside_strings():
    t = parse_agent_reply('{"tool": "type_text", "args": {"text": "a } b { c"}}')
    assert t.args["text"] == "a } b { c"


@pytest.mark.parametrize("text,tool_name", [
    ("open notepad", "open_app"),
    ("please open youtube.com", "browser_open"),
    ("pause the video", "media_control"),
    ("skip ad", "media_control"),
    ("play despacito", "youtube_play"),
])
def test_fast_path_matches(text, tool_name):
    acts = fast_path.infer_actions(text)
    assert acts and acts[0]["tool"] == tool_name


@pytest.mark.parametrize("text", [
    "what is the capital of france",
    "write a python script that backs up my files",
    "go back to the settings page and change my password",
])
def test_fast_path_ignores_complex(text):
    assert fast_path.infer_actions(text) is None


def test_stop_detection():
    assert fast_path.is_stop_command("Stop!")
    assert fast_path.is_stop_command("hey cancel")
    assert not fast_path.is_stop_command("stop the music and open notepad")


def test_wake_word_split():
    assert split_wake_word("Ultron open notepad") == "open notepad"
    assert split_wake_word("hey jarvis, what time is it") == "what time is it"
    assert split_wake_word("ultron") == ""
    assert split_wake_word("the electron service is running") is None
    assert split_wake_word("I told ultron to stop") is None


def test_sanitize_update_whitelists():
    clean = config_manager.sanitize_update({
        "provider": "evil", "persona": "JARVIS", "api_keys": {"groq": "********", "x": "k"},
        "autonomous": {"max_steps": 9999, "approval": "bogus", "headless": True},
        "unknown": 1,
    })
    assert clean == {"persona": "jarvis", "autonomous": {"max_steps": 60, "headless": True}}


@tool("t_echo", '{"v": str}', "test tool", readonly=True)
async def _echo(a):
    return ToolOutput(f"echo {a.get('v')}")


@tool("t_danger", "{}", "test risky tool", risk=lambda a: "dangerous")
async def _danger(a):
    return ToolOutput("boom")


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    async def __call__(self, messages, settings):
        return self.replies.pop(0) if self.replies else '{"final": "out of replies"}'


def _run(replies, approve=True, approval="risky", max_steps=10):
    events = []

    async def emit(ev):
        events.append(ev)

    async def approver(name, args, reason):
        return approve

    settings = {"autonomous": {"approval": approval, "max_steps": max_steps}}
    run = AgentRun("goal", settings, "sys", [], emit, approver, llm=FakeLLM(replies))
    return asyncio.run(run.run()), events


def test_agent_tool_then_final():
    res, events = _run([json.dumps({"thought": "t", "tool": "t_echo", "args": {"v": "hi"}}), '{"final": "ok", "mood": "NEUTRAL"}'])
    assert res.status == "done" and res.text == "ok" and res.actions == ["t_echo"]
    assert [e["status"] for e in events] == ["running", "ok"]


def test_agent_approval_denied():
    res, events = _run(['{"tool": "t_danger", "args": {}}', '{"final": "ok"}'], approve=False)
    assert "denied" in [e["status"] for e in events]
    assert res.actions == ["t_danger (denied)"]


def test_agent_unknown_tool_recovers():
    res, _ = _run(['{"tool": "nope", "args": {}}', '{"final": "recovered"}'])
    assert res.status == "done" and res.text == "recovered"


def test_agent_repeat_detection_aborts():
    same = '{"tool": "t_echo", "args": {"v": "x"}}'
    res, _ = _run([same] * 10)
    assert res.status == "failed" and "stuck" in res.text


def test_agent_invalid_replies_give_up():
    res, _ = _run(['{"tool": "x", "args": {'] * 5)
    assert res.status == "failed"


def test_agent_step_limit_wraps_up():
    replies = [json.dumps({"tool": "t_echo", "args": {"v": str(i)}}) for i in range(3)] + ['{"final": "partial"}']
    res, _ = _run(replies, max_steps=3)
    assert res.status == "max_steps" and res.text == "partial"


def test_registry_has_core_tools():
    for name in ("open_app", "browser_open", "browser_snapshot", "type_text", "youtube_play", "media_control", "run_command"):
        assert name in REGISTRY


@pytest.mark.parametrize("text,tool_name,args", [
    ("check my gmail", "gmail_inbox", {}),
    ("check whatsapp", "whatsapp_unread", {}),
    ("check instagram dms", "instagram_inbox", {}),
    ("send an email to ravi@x.com saying meeting at 5", "gmail_send", {"to": "ravi@x.com", "body": "meeting at 5"}),
    ("send whatsapp to Mom saying I will be late", "whatsapp_send", {"contact": "Mom", "text": "I will be late"}),
    ("send whatsapp to +91 98765 43210 saying hi", "whatsapp_send", {"phone": "+91 98765 43210", "text": "hi"}),
    ("dm john.doe on instagram saying hello there", "instagram_dm", {"username": "john.doe", "text": "hello there"}),
])
def test_fast_path_services(text, tool_name, args):
    acts = fast_path.infer_actions(text)
    assert acts and acts[0]["tool"] == tool_name
    assert all(acts[0]["args"].get(k) == v for k, v in args.items())


def test_service_tools_registered_and_sends_gated():
    for name in ("gmail_inbox", "gmail_send", "whatsapp_unread", "whatsapp_send", "instagram_inbox", "instagram_dm"):
        assert name in REGISTRY
    for name in ("gmail_send", "whatsapp_send", "instagram_dm"):
        assert REGISTRY[name].risk is not None


def test_parse_batched_actions():
    t = parse_agent_reply('{"thought": "x", "actions": [{"tool": "t_echo", "args": {"v": "1"}}, {"tool": "t_echo", "args": {"v": "2"}}]}')
    assert t.kind == "tool" and t.tool == "t_echo" and t.args == {"v": "1"}
    assert t.extra == [("t_echo", {"v": "2"})]


def test_agent_runs_batch_in_one_turn_and_stops_on_failure():
    batch = json.dumps({"actions": [{"tool": "t_echo", "args": {"v": "a"}}, {"tool": "nope", "args": {}}, {"tool": "t_echo", "args": {"v": "c"}}]})
    res, events = _run([batch, '{"final": "done"}'])
    assert res.status == "done"
    assert [(e["tool"], e["status"]) for e in events if e["status"] in ("ok", "error")][:2] == [("t_echo", "ok"), ("nope", "error")]
    assert "t_echo (c)" not in res.actions and not any(e["tool"] == "t_echo" and e.get("args") == '{"v": "c"}' for e in events)


def test_overlay_state_mapping():
    from backend import overlay

    overlay.notify({"type": "run_start"})
    overlay.notify({"type": "step", "n": 1, "tool": "gmail_inbox", "status": "running", "thought": "Reading inbox"})
    overlay.notify({"type": "approval_request", "id": "a1", "tool": "gmail_send", "args": "to=x", "reason": "Send an email"})
    s = overlay.public_state()
    assert s["busy"] and s["approval"]["id"] == "a1" and s["steps"][0]["tool"] == "gmail_inbox"
    overlay.notify({"type": "approval_closed", "id": "a1"})
    overlay.notify({"type": "reply", "text": "3 unread"})
    s = overlay.public_state()
    assert s["approval"] is None and not s["busy"] and s["reply"] == "3 unread"
    overlay.configure({"overlay": False})
    assert overlay.public_state()["enabled"] is False
    overlay.configure({"overlay": True})


def test_overlay_setting_whitelisted():
    assert config_manager.sanitize_update({"autonomous": {"overlay": False}}) == {"autonomous": {"overlay": False}}
