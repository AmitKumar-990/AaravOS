from threading import Event
import json
import httpx
import pytest
from core.routing import Router, Unavailable


def test_route():
    seen = []

    def response(req):
        seen.append(req.url.host)
        if req.url.host == "api.groq.com":
            return httpx.Response(429)
        assert req.headers["x-goog-api-key"] == "second"
        assert "Authorization" not in req.headers
        event = {"candidates": [{"content": {"parts": [{"text": '{"reply":"hello","steps":[]}'}]}}]}
        return httpx.Response(200, text="data: " + json.dumps(event) + "\n\n")

    r = Router(httpx.MockTransport(response))
    keys = {"groq": "first", "gemini": "second"}
    assert r.send(keys, "system", "hi", Event()) == ("hello", [])
    assert len(seen) == 2 and r.candidates(keys) == ["gemini"]
    assert r.candidates(keys, "vision") == ["gemini"]
    assert "hello" in r.stream


def test_exhaustion():
    calls = []

    def respond(req):
        calls.append(req)
        return httpx.Response(429)

    r = Router(httpx.MockTransport(respond))
    for _ in range(2):
        with pytest.raises(Unavailable):
            r.send(dict(groq="1", gemini="2", openrouter="3"), "", "", Event())
    assert len(calls) == 3
    assert json.loads(calls[-1].content)["provider"]["max_price"]["completion"] == 0


def test_stream_cancel():
    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        Router().send({"groq": "x"}, "", "", stop)


@pytest.mark.parametrize("code,count", [(502, 2), (503, 2), (504, 2), (401, 1), (402, 1), (429, 1)])
def test_retry_budget(code, count):
    calls = []

    def reply(req):
        calls.append(req.url.host)
        return httpx.Response(code)

    with pytest.raises(Unavailable):
        Router(httpx.MockTransport(reply)).send({"openrouter": "synthetic"}, "", "", Event())
    assert calls == ["openrouter.ai"] * count


def test_recover_connection():
    calls = []

    def reply(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            raise httpx.ConnectTimeout("temporary")
        event = {"choices": [{"delta": {"content": '{"reply":"OK","steps":[]}'}}]}
        return httpx.Response(200, text="data: " + json.dumps(event) + "\n\n")

    assert Router(httpx.MockTransport(reply)).send({"groq": "synthetic"}, "", "", Event()) == (
        "OK",
        [],
    )
    assert len(calls) == 2


def test_oversize_stream():
    def reply(req):
        return httpx.Response(200, content=b" " * 512001)

    with pytest.raises(Unavailable):
        Router(httpx.MockTransport(reply)).send({"gemini": "synthetic"}, "", "", Event())
