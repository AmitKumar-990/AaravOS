import pytest
from core.tools import run, validate
from core.engine import Engine
from core.store import Store


def test_offline_pins(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        run(tmp_path, "create", "local/test.py\nimport colorama;print(colorama.__version__)")
        key = e.submit("home", "install-pins", "local\ncolorama==0.4.6")
        e.tick()
        dst = tmp_path / "workspace/local/.aarav-packages"
        assert not dst.exists() and e.preview[0] == key
        e.approve(key)
        try:
            result = e.future.result(30)
        except Exception:
            print(e.terminal)
            raise
        e.tick()
        assert "colorama==0.4.6" in result and dst.is_dir()
        assert "0.4.6" in run(tmp_path, "test-installed", "local/test.py")
        with pytest.raises(ValueError):
            run(tmp_path, "install-pins", "local\ncolorama==0.4.6")
    finally:
        e.pool.shutdown()
        e.s.db.close()


@pytest.mark.parametrize(
    "spec",
    [
        "-e test",
        "abc>=1.0",
        "abc==1.0\nabc==2.0",
        "file:///x",
        "x==1.0 --index-url url",
        "../../x==1.0",
    ],
)
def test_bad_pins(spec):
    with pytest.raises(ValueError):
        validate("install-pins", "local\n" + spec)


def test_js_json(tmp_path):
    run(tmp_path, "create", 'app/config.json\n{"answer":42}')
    assert run(tmp_path, "check", "app/config.json") == "JSON parsed"
    run(
        tmp_path,
        "create",
        "app/sample.js\nrequire('node:assert/strict').equal(require('./config.json').answer,42)",
    )
    log = []
    assert "Exit 0" in run(tmp_path, "test", "app/sample.js", log=log.append)
    assert "--test" in log[-1] and "sample.js" in log[-1]


def test_missing_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    run(tmp_path, "create", "sample.js\nvoid 0")
    with pytest.raises(ValueError, match="toolchain"):
        run(tmp_path, "test", "sample.js")


def test_typescript_and_outline(tmp_path):
    run(
        tmp_path,
        "create",
        "client/verify.ts\nconst value: number = 42; if(value!==42) throw Error();",
    )
    run(tmp_path, "create", "client/info.ps1\nfunction Get-ProjectName { 'client' }")
    run(tmp_path, "create", "client/init.sql\nCREATE TABLE events(id INTEGER)")
    summary = run(tmp_path, "outline", "client")
    assert all(s in summary for s in ("value", "Get-ProjectName", "events"))
    assert "Exit 0" in run(tmp_path, "test", "client/verify.ts")
    assert "Exit 0" in run(tmp_path, "check", "client/verify.ts")
    run(tmp_path, "create", "client/inert.ts\nthrow Error('check must not execute')")
    assert "Exit 0" in run(tmp_path, "check", "client/inert.ts")
    with pytest.raises(ValueError):
        run(tmp_path, "test", "client/info.ps1")


@pytest.mark.parametrize(
    "action,payload",
    [
        ("test", "test.py"),
        ("check", "config.json"),
        ("project", 'demo\n{"test.py":"pass"}'),
        ("edit", "test.py\npass"),
        ("install-pins", "demo\ncolorama==0.4.6"),
    ],
)
def test_reject_unverified_result(tmp_path, monkeypatch, action, payload):
    from core import delegation
    from threading import Event

    monkeypatch.setattr(delegation, "run", lambda *args: "looks fine")
    with pytest.raises(ValueError):
        delegation.execute(delegation.policy(action), tmp_path, action, payload, Event(), print)


def test_capabilities():
    from core.registry import registry

    for tool in registry.tools.values():
        assert tool.rollback and tool.verification
        assert ("verified backup" in tool.rollback) == (tool.name in ("edit", "restore"))
