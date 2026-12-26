"""Local consent. No tool, cloud or messaging API exposes the grant writer."""

import json
import re
import time
from hashlib import sha256
from pathlib import Path
import win32crypt
from .store import Store, redact
from .registry import registry
from .routing import PROVIDERS
from .desktop import executable

MODES = ("Strict", "Smart", "Autonomous")
CHAT = "Local text and reviewed voice, up to 14 same-session messages (350 characters each), including pinned preferences. No files, project notes or screenshots."
PRIVATE = re.compile(
    r"(?i)\[redacted\]|@|(?:password|api.key|secret|credential|access.token|private.key|passport|bank.account|credit.card)\b|[a-z]:[\\/]|(?:\d[ -]?){9}|https?://\S+\?"
)
SAFE = {"read", "search", "inspect", "outline", "launch", "research", "create", "volume", "check"}


def cloud_review(payload: str, routes: tuple[str, ...]) -> str:
    """Summarise only recognised request envelopes. Preserve the full review otherwise."""
    head, sep, question = payload.partition("\nRequest: ")
    if not sep or not head.startswith("Recent messages: "):
        return ""
    try:
        records = json.loads(head.removeprefix("Recent messages: "))
        if not isinstance(records, list) or not all(
            isinstance(r, dict) and r.get("role") in ("assistant", "user", "preference", "project")
            for r in records
        ):
            return ""
    except ValueError:
        return ""
    labels = {
        "user": "your messages",
        "assistant": "replies",
        "preference": "saved preferences",
        "project": "project notes",
    }
    parts = [
        f"{sum(r['role'] == role for r in records)} {label}"
        for role, label in labels.items()
        if any(r["role"] == role for r in records)
    ]
    shared = ", ".join(parts) or "No history or saved preferences"
    return (
        "Destination  ·  " + " → ".join(routes) + "\n"
        "Risk  ·  External sharing. Sent data cannot be recalled.\n"
        "Only the conversation request is approved here. Tool permissions are separate.\n\n"
        + shared
        + "\n\nYour request\n"
        + question
    )


class Consent:
    def __init__(self, store: Store):
        self.store = store
        self.db = store.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS grants(id TEXT PRIMARY KEY, sealed BLOB);
        CREATE TABLE IF NOT EXISTS decisions(at REAL, action TEXT, decision TEXT, ref TEXT);
        """)
        self.entropy = str(store.root.resolve()).casefold().encode()
        self.temporary: dict[str, dict] = {}
        self.persisted: dict[str, dict] = {}
        self.local: dict[str, str] = {}
        self.remaining = 12
        self.mode = "Smart"
        for key, sealed in self.db.execute("SELECT id,sealed FROM grants"):
            try:
                obj = json.loads(
                    win32crypt.CryptUnprotectData(
                        sealed, self.entropy + key.encode(), None, None, 1
                    )[1]
                )
                if key == "mode":
                    self.mode = obj["mode"] if obj["mode"] in MODES else "Strict"
                else:
                    self.persisted[key] = obj
            except Exception:
                self.mode = "Strict"

    def save(self, key: str, data: dict) -> None:
        sealed = win32crypt.CryptProtectData(
            json.dumps(data).encode(), "AaravOS", self.entropy + key.encode(), None, None, 1
        )
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO grants VALUES (?,?)", (key, sealed))

    def audit(self, action: str, decision: str, ref: str = "") -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO decisions VALUES(?,?,?,?)", (time.time(), action, decision, ref)
            )
            self.db.execute(
                "DELETE FROM decisions WHERE rowid <= (SELECT max(rowid)-500 FROM decisions)"
            )

    def manage(self, command: str, value: str) -> None:
        if command == "mode" and value in MODES:
            self.save("mode", {"mode": value})
            self.mode = value
            self.temporary.clear()
            self.remaining = 12
        elif command == "reset":
            with self.db:
                self.db.execute("DELETE FROM grants")
            self.temporary.clear()
            self.persisted.clear()
            self.mode = "Smart"
            self.remaining = 12
        elif command == "revoke" and value in {**self.temporary, **self.persisted}:
            with self.db:
                self.db.execute("DELETE FROM grants WHERE id=?", (value,))
            self.temporary.pop(value, None)
            self.persisted.pop(value, None)
        else:
            raise ValueError("Invalid permission change")
        self.audit("settings", command, value)

    def remember_local(self, key: str) -> None:
        row = self.store.get(key)
        self.local[key] = self.signature(row["session"], row["action"], row["payload"])

    def forget(self, session: str) -> None:
        for key, item in {**self.persisted, **self.temporary}.items():
            if item["session"] == session:
                self.manage("revoke", key)

    @staticmethod
    def signature(*fields: str) -> str:
        return sha256(json.dumps(fields).encode()).hexdigest()

    def scope(self, preview: tuple[str, str, str, str], routes: tuple[str, ...]) -> dict | None:
        key, session, action, payload = preview
        if self.mode == "Strict" or self.local.get(key) != self.signature(session, action, payload):
            return None
        if action == "chat":
            if (
                not routes
                or self.db.execute("SELECT 1 FROM offline_retry WHERE task=?", (key,)).fetchone()
            ):
                return None
            head, sep, question = payload.partition("\nRequest: ")
            if (
                not sep
                or not head.startswith("Recent messages: ")
                or PRIVATE.search(payload)
                or redact(payload) != payload
            ):
                return None
            records = json.loads(head.removeprefix("Recent messages: "))
            if (
                len(records) > 14
                or len(question) > 2000
                or any(
                    r["role"] not in ("assistant", "user", "preference") or len(r["body"]) > 350
                    for r in records
                )
            ):
                return None
            target = ", ".join(f"{n}/{PROVIDERS[n].model}" for n in routes)
            detail = target + " • " + CHAT
        elif action in SAFE:
            registry.require(action)
            if PRIVATE.search(payload) or redact(payload) != payload:
                return None
            target = payload
            if action == "launch":
                path = executable(payload)
                if not path.is_file() or path.resolve() != path:
                    return None
                st = path.stat()
                target = str(path) + f" ({st.st_size}, {st.st_mtime_ns})"
            if action == "create":
                name = payload.partition("\n")[0]
                if Path(name).suffix not in {".py", ".txt", ".md", ".js", ".json", ".css", ".html"}:
                    return None
                target = name + " • identical contents only"
            detail = target
            if action == "launch":
                detail = "Open " + payload + " using " + str(path)
                payload = target
        else:
            return None
        folder = ""
        if action in ("read", "create", "check", "inspect"):
            file = Path(payload.partition("\n")[0])
            if file.suffix in (".py", ".txt", ".md", ".js", ".json", ".css", ".html", ".ts"):
                folder = (
                    f"{action} *{file.suffix} directly in workspace/{file.parent.as_posix()} only"
                )
        return dict(
            session=session,
            action=action,
            detail=detail,
            folder=folder,
            folder_key=self.signature("folder", self.mode, session, action, folder)
            if folder
            else "",
            match=self.signature(
                "v1", self.mode, session, action, detail, "" if action == "chat" else payload
            ),
        )

    def review_reason(self, preview: tuple[str, str, str, str], routes: tuple[str, ...]) -> str:
        key, session, action, payload = preview
        if self.mode == "Strict":
            return "Strict mode requires review every time."
        if self.local.get(key) != self.signature(session, action, payload):
            return "Remote, restored or retried request. Fresh approval required."
        if action == "chat" and not routes:
            return "No enabled provider. Configure one in Settings."
        if PRIVATE.search(payload) or redact(payload) != payload:
            return "Potentially private data requires one-time approval."
        if action == "chat":
            return "Project context, recovery or an extended request requires one-time approval."
        return "This operation requires explicit approval each time."

    def find(self, scope: dict | None) -> str:
        if not scope or (self.mode == "Autonomous" and self.remaining <= 0):
            return ""
        return next(
            (
                k
                for k, v in {**self.persisted, **self.temporary}.items()
                if v["match"] in (scope["match"], scope["folder_key"])
            ),
            "",
        )

    def grant(self, scope: dict | None, duration: str) -> None:
        if duration == "folder" and scope and scope["folder_key"]:
            scope = dict(scope, match=scope["folder_key"], detail=scope["folder"])
            duration = "always"
        if not scope or duration not in ("session", "always"):
            raise ValueError("Only narrowly scoped local operations can be remembered")
        key = scope["match"]
        data = dict(scope, duration=duration, mode=self.mode)
        if duration == "always":
            self.save(key, data)
            self.persisted[key] = data
        else:
            self.temporary[key] = data
        self.audit(scope["action"], duration, key)

    def view(self) -> dict:
        return dict(
            mode=self.mode,
            remaining=self.remaining,
            grants=[dict(v, id=k) for k, v in {**self.persisted, **self.temporary}.items()],
            history=[
                dict(r)
                for r in self.db.execute(
                    "SELECT datetime(at,'unixepoch','localtime') stamp,action,decision,substr(ref,1,8) ref FROM decisions ORDER BY rowid DESC LIMIT 40"
                )
            ],
        )
