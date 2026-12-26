import os
from unittest.mock import patch
import pytest
from core.engine import Engine
from core.store import Store


def close(e):
    e.pool.shutdown()
    e.s.db.close()


def complete(e):
    assert e.future
    result = e.future.result(15)
    e.tick()
    return result


def submit(e, action, payload, session="Home"):
    k = e.submit(session, action, payload, local=True)
    e.tick()
    return k


def test_consent_restart(tmp_path):
    (tmp_path / "workspace").mkdir()
    (tmp_path / "workspace/test.txt").write_text("local")
    e = Engine(Store(tmp_path))
    try:
        k = submit(e, "read", "test.txt")
        assert e.preview
        e.approve(k, "always")
        assert complete(e) == "local"
        assert b"test.txt" not in e.s.db.execute("SELECT sealed FROM grants").fetchone()[0]
        close(e)
        e = Engine(Store(tmp_path))
        submit(e, "read", "test.txt")
        assert complete(e) == "local"
        for op, payload in [
            ("read", "other.txt"),
            ("edit", "test.txt\nnew"),
            ("test", "test.py"),
            ("install-pins", "demo\ncolorama==0.4.6"),
        ]:
            k = submit(e, op, payload)
            assert e.preview and not e.future
            if op != "read":
                with pytest.raises(ValueError):
                    e.approve(k, "always")
            e.cancel()
        submit(e, "read", "test.txt", "Other")
        assert e.preview
        e.cancel()
        e.consent.manage("revoke", e.consent.view()["grants"][0]["id"])
        submit(e, "read", "test.txt")
        assert e.preview
        e.cancel()
        assert any(r["decision"] == "automatic" for r in e.consent.view()["history"])
    finally:
        close(e)


def test_cloud_scope(tmp_path):
    e = Engine(Store(tmp_path))
    keys = {"openrouter": "synthetic"}
    with (
        patch("core.engine.credential", side_effect=lambda provider: keys.get(provider, "")),
        patch("core.engine.cloud.request", return_value=("reply", [])) as cloud,
    ):
        try:
            k = submit(e, "chat", "hello")
            assert e.submit("Home", "chat", "hello", local=True) == k
            e.approve(k, "session")
            complete(e)
            submit(e, "chat", "another turn")
            complete(e)
            assert cloud.call_count == 2
            e.submit("Home", "chat", "remote")
            e.tick()
            assert e.preview
            with pytest.raises(ValueError):
                e.approve(e.key, "always")
            e.cancel()
            keys["groq"] = "fake"
            submit(e, "chat", "provider changed")
            assert e.preview
            e.cancel()
            del keys["groq"]
            submit(e, "chat", "My password: never send")
            assert e.preview and not e.consent.scope(e.preview, e.routes)
            e.cancel(True)
            assert not e.consent.temporary and cloud.call_count == 2
        finally:
            close(e)


def test_modes(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        e.consent.manage("mode", "Strict")
        k = submit(e, "search", "app")
        with pytest.raises(ValueError):
            e.approve(k, "session")
        e.cancel()
        e.consent.manage("mode", "Autonomous")
        e.approve(submit(e, "search", "app"), "session")
        complete(e)
        e.consent.remaining = 1
        submit(e, "search", "app")
        complete(e)
        submit(e, "search", "app")
        assert e.preview
        e.cancel(True)
        e.consent.manage("reset", "")
        assert e.consent.mode == "Smart" and not e.consent.view()["grants"]
    finally:
        close(e)


def test_volume_readback(tmp_path):
    from core.tools import run

    assert "Verified volume" in run(tmp_path, "volume", "0")
    with pytest.raises(ValueError):
        run(tmp_path, "volume", "+100")


def test_proof_is_scoped(tmp_path):
    from core.results import verify

    e = Engine(Store(tmp_path))
    try:
        k = submit(e, "create", "a.py\nx=1")
        e.approve(k)
        complete(e)
        row = e.s.db.execute("SELECT * FROM evidence WHERE task=?", (k,)).fetchone()
        assert row["level"] == "verified" and "x=1" not in str(tuple(row))
        with pytest.raises(ValueError):
            verify(tmp_path, "create", "a.py\nx=2", "OK")
        with pytest.raises(ValueError):
            verify(tmp_path, "launch", "Calculator", "Window unverified")
        e.s.forget("Home")
        assert not e.s.db.execute("SELECT 1 FROM evidence").fetchone()
    finally:
        close(e)


def test_directory_scope(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        k = submit(e, "create", "demo/a.py\nx=1")
        e.approve(k, "folder")
        complete(e)
        submit(e, "create", "demo/b.py\nx=2")
        complete(e)
        for name in ("a.py", "demo/a.txt", "demo/sub/x.py", "other/a.py"):
            submit(e, "create", name + "\nx=3")
            assert e.preview
            e.cancel()
        e.consent.forget("Home")
        assert not e.consent.view()["grants"]
    finally:
        close(e)


def test_profile_and_scope(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        k = submit(e, "search", "abc")
        e.approve(k, "always")
        complete(e)
        e.consent.manage("mode", "Strict")
        submit(e, "search", "abc")
        assert e.preview
        e.cancel()
        e.consent.manage("mode", "Smart")
        e.s.db.execute("UPDATE grants SET sealed=? WHERE id!='mode'", (b"broken",))
        e.s.db.commit()
        close(e)
        e = Engine(Store(tmp_path))
        submit(e, "search", "abc")
        assert e.preview and not e.future
    finally:
        close(e)


def test_identity_all_routes():
    from core.identity import instructions
    from core.routing import PROVIDERS, packet

    for provider, p in PROVIDERS.items():
        system = instructions(provider, p.model)
        assert "You are Aarav" in system and "Hinglish" in system and p.model in system
        assert system in str(packet(provider, "synthetic", system, "message")[1]).replace(
            "\\n", "\n"
        ) or "You are Aarav" in str(packet(provider, "synthetic", system, "message")[1])


@pytest.mark.skipif(os.getenv("AARAV_LAUNCH") != "1", reason="visible application")
def test_calculator(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        k = submit(e, "launch", "Calculator")
        e.approve(k, "always")
        assert "Verified visible" in complete(e)
        close(e)
        e = Engine(Store(tmp_path))
        submit(e, "launch", "Calculator")
        assert not e.preview and "Verified visible" in complete(e)
        e.consent.manage("reset", "")
        submit(e, "launch", "Calculator")
        assert e.preview and not e.future
        e.cancel(True)
    finally:
        close(e)
