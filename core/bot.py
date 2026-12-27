import re
import time
from email.utils import parsedate_to_datetime
import secrets
from threading import Event
from concurrent.futures import Future, ThreadPoolExecutor
from collections import deque

import httpx
from .telegram import Owner
from .engine import Engine
from .store import redact


REMOTE_REVIEW = {"launch", "volume", "audio-mute", "web-search", "research"}


class Bot:
    """HTTP runs off-thread. All authorization and task changes use the GUI thread."""

    def __init__(
        self,
        engine: Engine,
        owner: Owner,
        token: str,
        session: str,
        transport: httpx.BaseTransport | None = None,
    ):
        if not re.fullmatch(r"[1-9][0-9]{4,15}:[a-zA-Z0-9_-]{24,80}", token):
            raise ValueError("Invalid bot credential format")
        self.owner = owner
        self.engine = engine
        self.session = session
        self.url = "https://api.telegram.org/bot" + token + "/"
        self.transport = transport
        self.pool = ThreadPoolExecutor(1)
        self.future: Future | None = None
        self.offset = 0
        self.status = "Connecting"
        self.out: deque[str] = deque(maxlen=20)
        self.pending: dict[str, str] = {}
        self.challenge: tuple[str, str] | None = None
        self.stopped = False
        self.stop_audio = Event()
        self.emergency = lambda: self.engine.cancel(True)
        self.activation = 0.0
        self.connected_at = time.monotonic()
        self.clock: tuple[float, float] | None = None
        self.detail = "Send /status in private chat"
        self.sending = False
        self.retry_at = 0.0
        self.failures = 0

    def upload(self, name: str, data: bytes) -> str:
        if name == "spoken-reply.wav":
            from .voice import spoken_attachment

            data = spoken_attachment(data.decode("utf8"), self.stop_audio)
        if self.stopped or not data or len(data) > 6000000:
            raise ValueError("Invalid transfer")
        with httpx.Client(trust_env=False, timeout=20, transport=self.transport) as client:
            r = client.post(
                self.url + "sendDocument",
                data={"chat_id": str(self.owner.chat), "protect_content": "true"},
                files={"document": (name, data)},
            )
            r.raise_for_status()
            if not r.json().get("ok"):
                raise ValueError("Transfer failed")
            return "Telegram accepted " + name

    def close(self) -> None:
        self.stopped = True
        self.stop_audio.set()
        self.out.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.challenge = None

    def http(self, message: str) -> list:
        with httpx.Client(trust_env=False, timeout=10, transport=self.transport) as client:
            if message:
                r = client.post(
                    self.url + "sendMessage",
                    json={
                        "chat_id": self.owner.chat,
                        "text": message[:3800],
                        "protect_content": True,
                        "link_preview_options": {"is_disabled": True},
                    },
                )
            else:
                r = client.post(
                    self.url + "getUpdates",
                    json={
                        "offset": self.offset,
                        "timeout": 3,
                        "limit": 5,
                        "allowed_updates": ["message"],
                    },
                )
            r.raise_for_status()
            data = r.json()
            if data.get("ok") is not True:
                raise ValueError("Polling failed")
            if not message:
                self.clock = None
                try:
                    stamp = parsedate_to_datetime(r.headers.get("Date", ""))
                    if stamp.tzinfo is not None:
                        self.clock = (stamp.timestamp(), time.monotonic())
                except (ValueError, TypeError, OverflowError, OSError):
                    pass
            return [] if message else data["result"]

    def message_times(self) -> tuple[float, float]:
        # Use the HTTPS polling response's clock for both freshness and session age.
        if self.clock is None:
            return time.time(), self.activation
        server, received = self.clock
        now = server + (time.monotonic() - received)
        cutoff = server - (received - self.connected_at) if self.activation else 0.0
        return now, cutoff

    def handle(self, update: dict) -> None:
        now, cutoff = self.message_times()
        e = self.engine
        msg = update.get("message", {})
        if (
            self.stopped
            or "voice" in msg
            or (cutoff and msg.get("date", 0) < cutoff)
        ):
            raise PermissionError
        text = self.owner.accept(e.s.db, update, now=now)
        cmd, _, arg = text.partition(" ")
        if cmd == "/stopall":
            self.emergency()
            self.close()
            return
        if cmd == "/status":
            self.out.append(
                "Remote tasks: "
                + str(len(self.pending))
                + "\n"
                + "\n".join(key + " " + self.progress(key) for key in self.pending if e.s.get(key))
            )
        elif cmd == "/cancel":
            if arg in self.pending and e.key == arg:
                e.cancel()
            elif arg in self.pending and e.s.get(arg)["state"] in ("queued", "paused", "offline"):
                e.s.transition(arg, "cancelled")
        elif cmd in ("/pause", "/resume"):
            if arg in self.pending and e.s.get(arg)["state"] in (
                ("approval", "queued", "offline") if cmd == "/pause" else ("paused", "interrupted")
            ):
                e.toggle(arg)
                self.challenge = None
        elif cmd == "/approve":
            if (
                self.challenge
                and e.preview
                and self.challenge == (e.key, arg)
                and e.key in self.pending
                and e.preview[2] in REMOTE_REVIEW | {"chat"}
            ):
                self.challenge = None
                e.approve(e.key)
        elif text.startswith("/"):
            self.out.append("Commands: /status /cancel ID /pause ID /resume ID /approve CODE")
        elif len(self.pending) < 8:
            from .intent import resolve

            action, payload = resolve(e.s, self.session, text, e.windows.get(self.session))
            if action in ("answer", "launch", "app-window", "volume", "web-search", "research"):
                key = e.converse(self.session, text)
                e.consent.local.pop(key, None)
            else:
                key = e.submit(self.session, "chat", text)
            self.pending[key] = ""
            self.out.append("Queued " + key)

    def progress(self, key: str) -> str:
        store = self.engine.s
        row = store.get(key)
        state = row["state"]
        if state == "waiting":
            steps = store.db.execute(
                """SELECT p.position,t.state FROM plan_steps p
                JOIN tasks t ON t.id=p.child WHERE p.root=? ORDER BY p.position""",
                (key,),
            ).fetchall()
            done = sum(s["state"] == "completed" for s in steps)
            activity = ", ".join(
                f"{s['position']} {s['state']}"
                for s in steps
                if s["state"] in ("approval", "executing", "verifying", "interrupted")
            )
            return f"waiting {done}/{len(steps)} completed " + (activity or "Review on PC")
        if state == "failed":
            # Never forward stack traces, local paths, command output or model text.
            return "failed. Review Activity on PC."
        return state

    def notify(self) -> None:
        for key in list(self.pending):
            row = self.engine.s.get(key)
            if not row:
                del self.pending[key]
                continue
            state = row["state"]
            marker = self.progress(key)
            if marker == self.pending[key]:
                continue
            self.pending[key] = marker
            self.out.append(key + " " + marker)
            if state == "approval":
                preview = redact(row["payload"])
                if (
                    row["action"] in REMOTE_REVIEW
                    and preview == row["payload"]
                    and self.engine.preview
                    and self.engine.key == key
                ):
                    code = secrets.token_hex(8)
                    self.challenge = (key, code)
                    self.out.append(
                        f"Review {row['action']} on this PC: {preview}\n/approve {code}"
                    )
                elif (
                    row["action"] == "chat"
                    and len(preview) <= 3100
                    and preview == row["payload"]
                    and self.engine.routes
                ):
                    code = secrets.token_hex(8)
                    self.challenge = (key, code)
                    self.out.append(
                        "Untrusted request follows:\n"
                        + preview
                        + "\n\nSend above to "
                        + ", ".join(self.engine.routes)
                        + "? /approve "
                        + code
                    )
                else:
                    self.out.append("Review on PC")
            if state in ("completed", "failed", "cancelled", "unverified"):
                del self.pending[key]
                if state == "completed" and row["result"]:
                    self.out.append(redact(self.engine.summaries.get(key, row["result"])))

    def tick(self) -> None:
        if self.stopped:
            return
        if time.monotonic() < self.retry_at:
            return
        self.notify()
        if self.future:
            if not self.future.done():
                return
            try:
                updates = self.future.result()
                self.failures = 0
                if self.sending:
                    self.detail = "Reply accepted by Telegram"
                for update in updates:
                    if self.stopped:
                        return
                    self.offset = max(self.offset, update["update_id"] + 1)
                    try:
                        self.handle(update)
                        self.detail = "Owner message received"
                    except PermissionError:
                        now, cutoff = self.message_times()
                        msg = update.get("message", {})
                        if msg.get("from", {}).get("id") != self.owner.user:
                            self.detail = "Sender rejected. Check owner ID"
                        elif msg.get("chat", {}).get("type") != "private" or "text" not in msg:
                            self.detail = "Use private text only"
                        elif msg.get("date", 0) < cutoff:
                            self.detail = "Old message. Send /status again"
                        elif not 0 <= now - msg.get("date", 0) < 120:
                            self.detail = f"Message age {int(now - msg.get('date', 0))}s. Resend /status"
                        else:
                            self.detail = "Filtered. Wait 3s and resend new text"
                    except ValueError:
                        self.detail = "Command rejected. Check PC settings"
                self.status = "Polling • " + self.detail
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                reason = {
                    401: "Check bot token",
                    404: "Check bot token",
                    403: "Unblock bot and press Start",
                    409: "Check other bot instances or webhook",
                }.get(code, "Check Telegram settings")
                self.status = f"Stopped • HTTP {code} • {reason}"
                self.close()
                return
            except httpx.TransportError:
                self.future = None
                self.failures += 1
                if self.failures > 3:
                    self.status = "Stopped • Network unavailable. Reconnect"
                    self.close()
                    return
                if self.sending:
                    self.detail = "Reply unconfirmed. Send /status"
                self.retry_at = time.monotonic() + 2 ** self.failures
                self.status = "Network error • Retrying"
                return
            except Exception as exc:
                self.status = "Stopped • " + type(exc).__name__
                self.close()
                return
        if not self.stopped:
            self.sending = bool(self.out)
            self.future = self.pool.submit(self.http, self.out.popleft() if self.out else "")
