"""Local, role-restricted tool workers. No implicit retries of side effects."""

from dataclasses import dataclass, astuple
from threading import Event, BoundedSemaphore
from time import monotonic
from .registry import registry
from .tools import run


@dataclass(frozen=True)
class Contract:
    action: str
    role: str
    scope: str
    risk: str
    seconds: int
    retries: int
    verification: str


# Capture the built-in capability sets before any runtime changes.
CAPABILITIES = {
    role: frozenset((t.name, t.scope) for t in registry.tools.values() if t.role == role)
    for role in {t.role for t in registry.tools.values()}
}


def policy(action: str) -> Contract:
    tool = registry.require(action)
    if (action, tool.scope) not in CAPABILITIES.get(tool.role, ()):
        raise ValueError("Specialist capability denied")
    risk, seconds = {
        "workspace.read": ("read", 30),
        "workspace.create": ("write", 60),
        "workspace.replace": ("destructive", 60),
        "developer.execute": ("execution", 120),
        "desktop.launch": ("interactive", 30),
        "desktop.control": ("interactive", 30),
        "network.wikipedia": ("external", 45),
        "network.public-pages": ("external", 120),
        "mail.read": ("private", 60),
        "mail.send": ("external", 60),
    }[tool.scope]
    return Contract(action, tool.role, tool.scope, risk, seconds, 0, tool.verification)


def persist(db, child, action):
    db.execute("INSERT INTO step_policy VALUES(?,?,?,?,?,?,?,?)", (child, *astuple(policy(action))))


def load(db, child, action):
    row = db.execute(
        """SELECT p.role,p.scope,b.* FROM plan_steps p
        LEFT JOIN step_policy b ON p.child=b.child WHERE p.child=?""",
        (child,),
    ).fetchone()
    if row is None:
        return None
    expected = policy(action)
    # Older stores saved a generic text contract. Strengthen it on execution.
    if (
        tuple(row[:2]) != (expected.role, expected.scope)
        or tuple(row[3:-1]) != astuple(expected)[:-1]
        or row[-1] not in (expected.verification, "tool-success-and-text")
    ):
        raise ValueError("Step contract changed or absent. Review a new plan.")
    return expected


class Deadline(Event):
    def __init__(self, stop, seconds):
        super().__init__()
        self.stop = stop
        self.end = monotonic() + seconds

    def is_set(self):
        return self.stop.is_set() or monotonic() >= self.end or super().is_set()

    def wait(self, timeout=None):
        until = self.end if timeout is None else min(self.end, monotonic() + timeout)
        while not self.is_set() and (remaining := until - monotonic()) > 0:
            self.stop.wait(min(0.05, remaining))
        return self.is_set()


@dataclass(frozen=True)
class Specialist:
    role: str
    capabilities: frozenset[tuple[str, str]]

    def perform(self, contract, root, payload, deadline, log, expected=None):
        if self.role != contract.role or (contract.action, contract.scope) not in self.capabilities:
            raise ValueError("Wrong specialist")
        if expected is not None:
            if contract.action != "edit":
                raise ValueError("Expected a repair edit")
            result = run(root, contract.action, payload, deadline, log, expected=expected)
        else:
            result = run(root, contract.action, payload, deadline, log)
        if not isinstance(result, str) or (not result.strip() and contract.action != "read"):
            raise ValueError("Missing tool evidence")
        if contract.verification == "exit-zero-or-json":
            if contract.action == "check" and payload.endswith(".json"):
                verified = result == "JSON parsed"
            else:
                verified = result.startswith("Exit 0\n")
            if not verified:
                raise ValueError("Runner did not confirm success")
        if contract.action in ("edit", "restore") and not result.startswith(
            "Verified replacement. Backup: "
        ):
            raise ValueError("Missing backup confirmation")
        if contract.action == "project":
            from .projects import parse_project

            name, files = parse_project(payload)
            if result != f"Verified {len(files)} files in {name}\n" + "\n".join(files):
                raise ValueError("Manifest verification failed")
        if contract.action == "install-pins" and not result.startswith(
            "Verified isolated packages: "
        ):
            raise ValueError("Missing package metadata")
        if contract.action == "create":
            name, _, body = payload.partition("\n")
            if result != f"Created and verified {name} ({len(body.encode())} bytes)":
                raise ValueError("Missing file readback confirmation")
        return result


_read_slots = BoundedSemaphore(2)
SPECIALISTS = {role: Specialist(role, allowed) for role, allowed in CAPABILITIES.items()}


def read_with_recovery(contract, root, payload, deadline, log, expected):
    """Only retry a bounded, side-effect-free source read. Ignore late completions."""
    from concurrent.futures import Future
    from threading import Thread
    from .coding import location
    from .files import read
    import time

    primary = Deadline(deadline, contract.seconds)
    result: Future = Future()

    def attempt():
        try:
            result.set_result(
                SPECIALISTS[contract.role].perform(contract, root, payload, primary, log, expected)
            )
        except Exception as exc:
            result.set_exception(exc)
        finally:
            _read_slots.release()

    if _read_slots.acquire(blocking=False):
        Thread(target=attempt, name="Aarav source reader", daemon=True).start()
        until = time.monotonic() + min(3, contract.seconds / 2)
        while not result.done() and time.monotonic() < until:
            if deadline.wait(0.025):
                primary.set()
                raise InterruptedError
        if result.done():
            return result.result()
        primary.set()
    if deadline.is_set():
        raise InterruptedError
    if contract != policy("read"):
        raise PermissionError
    workspace = root / "workspace"
    if workspace.resolve() != workspace:
        raise PermissionError
    path = location(workspace, payload)
    if path.stat().st_size > 64000:
        raise ValueError("Source too large")
    data = read(path)
    if len(data) > 64000 or deadline.is_set():
        raise InterruptedError
    log("Recovery: bounded source read completed independently.")
    return data.decode("utf8")


def execute(contract, root, action, payload, stop, log, *, expected=None):
    if contract != policy(action):
        raise ValueError("Changed worker policy")
    deadline = Deadline(stop, contract.seconds)
    if deadline.is_set():
        raise InterruptedError
    try:
        if action == "read" and expected is None:
            result = read_with_recovery(contract, root, payload, deadline, log, expected)
        else:
            result = SPECIALISTS[contract.role].perform(
                contract, root, payload, deadline, log, expected
            )
    finally:
        if monotonic() >= deadline.end:
            raise TimeoutError("Step exceeded deadline")
    if deadline.is_set():
        raise InterruptedError
    return result
