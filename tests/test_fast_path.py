from threading import Event
import json
import httpx
import pytest
from core.engine import Engine
from core.store import Store
from core.routing import Router, classify, read_stream
from core import plans
from core.intent import resolve
from core.timing import Timings


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr("core.engine.credential", lambda provider: "")
    e = Engine(Store(tmp_path))
    yield e
    e.pool.shutdown()
    e.s.db.close()


def test_private_profile(engine):
    e = engine
    e.s.message("A", "preference", "Preferred name - Amit")
    key = e.converse("A", "What is my name?", "id")
    assert "Amit" in e.s.get(key)["result"]
    assert e.converse("A", "What is my name?", "id") == key
    assert "Amit" not in e.s.get(e.converse("B", "मेरा नाम क्या है?"))["result"]
    assert len(e.s.timeline("A")) == 3
    assert "Aarav" in e.s.get(e.converse("A", "Tumhara naam kya hai?"))["result"]
    assert not e.future and not e.preview


@pytest.mark.parametrize(
    "q",
    [
        "Open Calculator and Notepad",
        "Set volume to 105%",
        "Open Calculator.exe",
        "Who are you and delete files?",
    ],
)
def test_ambiguous(engine, q):
    assert resolve(engine.s, "A", q)[0] == "chat"


def test_cooldown_local_review(engine):
    e = engine
    e.router.cooldown["openrouter"] = float("inf")
    k = e.converse("Home", "Set volume to 50%")
    e.tick()
    assert e.preview == (k, "Home", "volume", "50%")
    assert e.future is None
    e.cancel()
    assert not e.s.context("Home", "volume")


def test_fast_stream(engine):
    e = engine
    e.s.message("A", "project", "private project")
    k = e.submit("A", "chat", "Hello Aarav")
    assert "private" not in e.s.get(k)["payload"]

    def send(req):
        body = json.loads(req.content)
        assert "response_format" not in body and body["max_tokens"] == 512
        assert body["provider"]["max_price"]["completion"] == 0
        assert body["messages"][1]["content"] == "Hello Aarav"
        return httpx.Response(
            200, text='data: {"choices":[{"delta":{"content":"Hi!"}}]}\n\ndata: [DONE]\n'
        )

    r = Router(httpx.MockTransport(send))
    assert r.send({"openrouter": "fake"}, "unused", e.s.get(k)["payload"], Event()) == ("Hi!", [])
    assert r.health["openrouter"]["first_ms"] is not None


def test_reopen_cloud_scope(engine, monkeypatch):
    e = engine
    monkeypatch.setattr(
        "core.engine.credential", lambda provider: "fake" if provider == "openrouter" else ""
    )
    e.s.message("Home", "project", "confidential")
    e.converse("Home", "Hello Aarav")
    e.tick()
    e.consent.grant(e.consent.scope(e.preview, e.routes), "always")
    e.cancel()
    root = e.s.root
    e.s.db.close()
    e2 = Engine(Store(root))
    monkeypatch.setattr("core.engine.cloud.request", lambda *a, **kw: ("Hello", []))
    try:
        e2.converse("Home", "Good morning")
        e2.tick()
        assert e2.future and not e2.preview
        e2.future.result(2)
        e2.tick()
        e2.converse("Home", "Explain my password")
        e2.tick()
        assert e2.preview and not e2.consent.scope(e2.preview, e2.routes)
    finally:
        e2.pool.shutdown()
        e2.s.db.close()


def test_unverified_blocks_followup(engine, monkeypatch):
    from core.results import Output, Evidence

    def dispatch(*args):
        output = Output("Dispatch only")
        output.evidence = Evidence("search", "workspace.read", "reported", "no-readback", 13)
        return output

    monkeypatch.setattr("core.engine.checked", dispatch)
    e = engine
    k = e.s.enqueue("Home", "chat", "inspect")
    e.s.transition(k, "verifying")
    plans.save(
        e.s,
        k,
        "",
        [dict(action="search", payload="abc"), dict(action="create", payload="unsafe.txt\nbad")],
    )
    plans.start(e.s, k)
    e.tick()
    e.approve(e.key)
    e.future.result(4)
    e.tick()
    assert e.s.get(k)["state"] == "unverified"
    assert (
        e.s.db.execute("SELECT state FROM tasks WHERE action='create'").fetchone()[0] == "cancelled"
    )


def test_budget_types():
    for size, expires, reason in [(512001, None, "byte"), (10, -1, "timed out")]:
        with pytest.raises(ValueError) as error:
            read_stream(
                httpx.Response(200, content=b"x" * size),
                "groq",
                Event(),
                lambda _: None,
                expires=expires,
            )
        assert reason in classify(error.value)


def test_percentiles():
    t = Timings()
    for i in range(150):
        t.mark(str(i), "submit", 1.0)
        t.mark(str(i), "ack", 1.01)
    assert len(t.rows) == 128 and "p95 10.0" in t.summary()


def test_review_minimisation():
    from core.permissions import cloud_review

    prompt = 'Recent messages: [{"role":"project","body":"hidden project text"}]\nRequest: Review context'
    summary = cloud_review(prompt, ("openrouter",))
    assert "1 project notes" in summary and "hidden project text" not in summary
    assert "Review context" in summary and "openrouter" in summary
    assert not cloud_review("unexpected envelope", ("openrouter",))


def test_editor_env(monkeypatch):
    from core.desktop import editor_environment

    for name in ("ELECTRON_RUN_AS_NODE", "VSCODE_PID", "NODE_OPTIONS", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "fixture")
        assert name not in editor_environment()
    assert "SYSTEMROOT" in editor_environment()


def test_windows_speech_cancel():
    from core.voice import windows_transcript

    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        windows_transcript(b"", stop)
    with pytest.raises(ValueError):
        windows_transcript(b"invalid", Event())


def test_note_exact(engine):
    e = engine
    k = e.converse("Home", "Open Notepad and type Hello Amit")
    e.tick()
    assert e.preview == (k, "Home", "notepad-text", "Hello Amit")
    assert not e.consent.scope(e.preview, e.routes)
    e.cancel()


@pytest.mark.parametrize("kind", ["requests", "tokens"])
def test_quota_reason(kind):
    r = httpx.Response(
        429,
        headers={"x-ratelimit-remaining-" + kind: "0"},
        request=httpx.Request("POST", "https://example.test"),
    )
    with pytest.raises(httpx.HTTPStatusError) as error:
        r.raise_for_status()
    assert kind.rstrip("s") in classify(error.value).lower()


def test_search_evidence(engine):
    from core.results import verify

    folder = engine.s.root / "workspace"
    folder.mkdir()
    (folder / "real.txt").write_text("test")
    assert verify(engine.s.root, "search", "real", "real.txt").evidence.level == "verified"
    with pytest.raises(ValueError):
        verify(engine.s.root, "search", "real", "No matches")
