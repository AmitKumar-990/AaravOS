from threading import Event, Timer
from unittest.mock import patch
import httpx
import pytest
from core import delegation, voice
from core.engine import Engine
from core.store import Store
from core.tools import run, validate


def test_voice_transport():
    stop = Event()

    def respond(req):
        assert (
            req.url.host == "api.elevenlabs.io" and req.url.params["output_format"] == "pcm_16000"
        )
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=b"\x00\x01" * 80)

    assert (
        len(voice.neural_pcm("Hello", "fake", "a" * 20, stop, httpx.MockTransport(respond))) == 160
    )
    with (
        patch("core.voice.transcribe", side_effect=httpx.ReadTimeout("timeout")),
        patch("core.voice.windows_transcript", return_value="local") as local,
    ):
        assert voice.recognize(b"wav", "test", "auto", stop) == "local"
        local.assert_called_once()
    stop.set()
    with pytest.raises(InterruptedError):
        voice.neural_pcm("Hello", "fake", "a" * 20, stop, httpx.MockTransport(respond))


def test_recoverable_context(tmp_path):
    store = Store(tmp_path)
    e = Engine(store)
    try:
        for phrase in (
            "Create file resume.txt containing original",
            "Find my resume",
            "Read it",
            "Delete that file",
            "Restore that file",
            "Read it",
        ):
            key = e.converse("Home", phrase)
            e.tick()
            assert e.preview and e.preview[0] == key
            e.approve(key)
            e.future.result(5)
            e.tick()
            assert store.get(key)["state"] == "completed"
            if phrase == "Delete that file":
                assert not (tmp_path / "workspace/resume.txt").exists()
        assert store.get(key)["result"] == "original"
        run(tmp_path, "trash", "resume.txt")
        run(tmp_path, "create", "resume.txt\nsecond")
        with pytest.raises(FileExistsError):
            run(tmp_path, "recover-file", "resume.txt")
        assert (tmp_path / "workspace/resume.txt").read_text() == "second"
        for name in ("../local.txt", "a/b/../../x.txt", "config.env"):
            with pytest.raises(ValueError):
                validate("trash", name)
    finally:
        e.pool.shutdown()
        store.db.close()


@pytest.mark.parametrize("cancel", [False, True])
def test_hung_reader(tmp_path, cancel):
    stop = Event()
    gate = Event()
    logs = []
    run(tmp_path, "create", "a.txt\nok")
    task = delegation.policy("read")

    def hang(*args):
        gate.wait(7)
        return "stale"

    try:
        with patch.object(delegation.Specialist, "perform", side_effect=hang) as primary:
            if cancel:
                Timer(0.12, stop.set).start()
                with pytest.raises(InterruptedError):
                    delegation.execute(task, tmp_path, "read", "a.txt", stop, logs.append)
                assert not logs
            else:
                assert (
                    delegation.execute(task, tmp_path, "read", "a.txt", stop, logs.append) == "ok"
                )
                assert logs and primary.call_count == 1
    finally:
        gate.set()


def test_navigation_restricted():
    with pytest.raises(ValueError):
        validate("reading-tab", "javascript:alert(1)")
