import httpx
import time
import pytest
from core.voice import wav, level, transcribe
from core.store import Store


def test_voice_limits():
    from threading import Event

    stop = Event()
    stop.set()

    def response(req):
        assert not stop.is_set()
        return httpx.Response(200, json={"text": "x" * 68000})

    transport = httpx.MockTransport(response)
    with pytest.raises(InterruptedError):
        transcribe(b"OggS", "test", "auto", transport, stop=stop)
    stop.clear()
    with pytest.raises(ValueError, match="budget"):
        transcribe(b"OggS", "test", "auto", transport, stop=stop)


def test_audio():
    assert level(bytes(80)) == 0
    assert level(b"\xff\x7f" * 100) == 1
    with pytest.raises(ValueError):
        wav(b"")
    blob = wav(bytes(6400))
    assert blob[:4] == b"RIFF"

    def check(req):
        assert b"whisper-large-v3-turbo" in req.content and b"hi" in req.content
        return httpx.Response(200, json={"text": "नमस्ते Aarav"})

    assert transcribe(blob, "test", "hi", httpx.MockTransport(check)) == "नमस्ते Aarav"


def test_recurrence_memory(tmp_path):
    s = Store(tmp_path)
    s.message("a", "project", "Apollo")
    for i in range(10):
        s.message("a", "user", str(i))
    assert s.context("a", "how")[0]["body"] == "Apollo"
    s.revise("b", 1, "bad")
    assert s.history("a", "Apollo")
    s.revise("a", 1, "Artemis")
    assert s.history("a", "Artemis")
    key = s.schedule("a", "remember", 60)
    with s.db:
        s.db.execute("UPDATE tasks SET due=?", (time.time() - 200,))
    s.db.close()
    s = Store(tmp_path)
    s.deliver()
    s.deliver()
    assert len(s.history("a", "remember")) == 1
    assert s.get(key)["due"] > time.time()
    s.revise("a", 1, "")
    assert not s.history("a", "Artemis")
    s.db.close()
