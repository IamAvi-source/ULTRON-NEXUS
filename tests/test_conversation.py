from backend.background_listener import BackgroundVoiceListener, END_CONVERSATION_RE


def test_conversation_mode_skips_wake_word():
    got = []
    ln = BackgroundVoiceListener(got.append)
    ln._handle_text("what time is it")
    assert got == []
    ln._handle_text("ultron open notepad")
    ln._handle_text("and now type hello")
    assert got == ["open notepad", "and now type hello"]
    ln._handle_text("okay goodbye")
    ln._handle_text("ignored chatter")
    assert len(got) == 2 and END_CONVERSATION_RE.match("stop listening")
