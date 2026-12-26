import argparse
import math
import os
import sys
from threading import Event, Thread
from concurrent.futures import ThreadPoolExecutor, Future
from core import voice
from core import vision
from core.bot import Bot, Owner
from pathlib import Path

from core.windows import credential, metrics, private_root, health
import time
from core.engine import Engine
from core import plans
from core.routing import PROVIDERS
from core.registry import registry
from core.desktop import APPS, INSTALLED, executable
from core.store import Store
from core.permissions import cloud_review

from PySide6.QtCore import QObject, Signal, Slot, QTimer, QLockFile, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow


class Bridge(QObject):
    workerReady = Signal()
    emergency = Signal()
    updated = Signal("QVariantMap")  # type: ignore[arg-type]
    notice = Signal(str)
    keySaved = Signal(str)
    sent = Signal()
    draftLoaded = Signal(str)

    def __init__(self, engine: Engine):
        super().__init__()
        self.e = engine
        self.watched: Future | None = None
        from PySide6.QtCore import Qt

        self.halted = Event()
        self.emergency.connect(lambda: self.act("stop", "", ""), Qt.ConnectionType.QueuedConnection)
        self.workerReady.connect(self.tick, Qt.ConnectionType.QueuedConnection)
        self.picture = ""
        self.vision_text = ""
        self.vision_stop = Event()
        self.scanning: Future | None = None
        self.vision_pool = ThreadPoolExecutor(1)
        self.targets: list[str] = []
        self.bot: Bot | None = None
        self.delivery: Future | None = None
        self.attachment: tuple[str, bytes, Bot] | None = None
        self.audio_pool = ThreadPoolExecutor(1)
        self.audio: Future | None = None
        self.sound_state = ""
        self.audio_stop = Event()
        self.discard = False
        self.muted = True
        self.enabled = False
        self.locked = False
        self.activation = 0.0
        self.last_reminder = engine.s.db.execute(
            "SELECT coalesce(max(rowid),0) FROM messages"
        ).fetchone()[0]
        self.until = 0.0
        self.voice_feedback = ""
        self.reprompted = False
        self.pending_voice = ""
        self.retry_audio = 0.0
        self.talk = False
        self.language = "windows"
        self.discard = True
        self.audio_stop = Event()
        self.prefs = dict(engine.s.db.execute("SELECT * FROM settings"))
        self.speech_volume = int(self.prefs.get("speechVolume", "85"))
        self.inputs = voice.inputs()
        self.voices = voice.installed_voices()
        self.voice_name = self.prefs.get("speaker", "Windows default")
        self.mic = int(self.prefs.get("mic", "-1"))
        if self.inputs.get(self.mic) != self.prefs.get("inputName"):
            self.mic = -1
        self.neural_id = ""
        self.neural_retry = 0.0
        self.timeout = int(self.prefs.get("voiceTimeout", "30"))
        self.rate = int(self.prefs.get("voiceRate", "0"))
        self.levels = [0.0] * 24
        self.session = "Home"
        self.query = ""
        self.stats = metrics()
        self.stats[0] = -1
        self.resources = health(self.stats)
        self.last_sample = time.monotonic()
        self.network = "N/A"
        self.routes = self.e.configured()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(350)
        self.monitor = QTimer(self)
        self.monitor.timeout.connect(self.sample)
        self.monitor.start(2500)
        self.last: dict = {}

    def sample(self):
        self.stats = metrics()
        old = self.resources["traffic"]
        self.resources = health(self.stats)
        now = time.monotonic()
        count = self.resources["traffic"]
        self.network = (
            f"{(count - old) / 1024 / max(0.01, now - self.last_sample):.1f} KiB/s"
            if count >= old >= 0
            else "N/A"
        )
        self.last_sample = now

    def halt(self):
        self.halted.set()
        self.e.stop.set()
        self.audio_stop.set()
        self.vision_stop.set()
        self.emergency.emit()

    def heard(self, text: str):
        import re

        if self.halted.is_set() or not self.enabled or self.muted or self.sound_state == "speaking":
            return
        text = re.sub(r"(?i)^(?:hey )?aarav\b[ ,.!]*", "", text.strip())
        phrase = text.casefold().rstrip(".!?")
        if phrase == "emergency stop":
            self.act("stop", "", "")
            return
        if phrase in ("take a screenshot", "capture the screen", "take a screen shot"):
            self.act("capture", "", "")
            return
        if phrase == "stop listening":
            self.until = 0
            self.talk = False
            return
        self.reprompted = False
        if not phrase:
            self.voice_feedback = "Yes, I'm listening."
            return
        self.until = time.monotonic() + self.timeout
        if (
            self.e.preview
            and self.e.key == self.pending_voice
            and phrase in ("confirm", "approve", "cancel", "deny")
        ):
            self.act("approve" if phrase in ("confirm", "approve") else "deny", self.e.key, "")
            return
        try:
            key = self.e.converse(self.session, text)
            self.pending_voice = key
            self.e.timings.mark(key, "ack")
            self.e.tick()
            if (
                self.e.preview
                and self.e.key == key
                and self.e.consent.mode == "Smart"
                and not self.halted.is_set()
            ):
                _, _, op, data = self.e.preview
                if (
                    (op == "launch" and data in ("Calculator", "Notepad", "VS Code"))
                    or op in ("volume", "audio-mute", "find")
                    or (
                        op == "app-window"
                        and __import__("json").loads(data)["operation"] != "close"
                    )
                ):
                    self.e.approve(key)
        except ValueError as exc:
            self.notice.emit(str(exc))
            self.e.s.message(self.session, "error", str(exc))
            self.voice_feedback = "I couldn't process that. Please check the dashboard."

    def narrate(self, text, stop, rate, volume):
        if stop.is_set() or self.halted.is_set():
            return
        done = Event()

        def monitor():
            try:
                voice.playback_controls(done, stop, self.halt)
            except OSError:
                self.notice.emit("Voice interruption unavailable. Use STOP ALL or the hotkey.")

        watcher = None
        if self.enabled and not self.muted and not stop.is_set():
            watcher = Thread(target=monitor, daemon=True)
            watcher.start()
        try:
            self._play_reply(text, stop, rate, volume)
        finally:
            done.set()
            if watcher:
                watcher.join(timeout=1)

    def _play_reply(self, text, stop, rate, volume):
        pcm = b""
        if self.neural_id and time.monotonic() >= self.neural_retry:
            from core.store import redact

            if redact(text) == text:
                try:
                    pcm = voice.neural_pcm(
                        text, credential(provider="elevenlabs"), self.neural_id, stop
                    )
                except InterruptedError:
                    return
                except Exception:
                    self.neural_retry = time.monotonic() + 300
                    self.notice.emit("Neural voice unavailable. Using Windows speech.")
        if not stop.is_set():
            voice.speak(text, stop, rate, volume, self.voice_name, pcm)

    def listen(self):
        now = time.monotonic()
        if not self.enabled or self.muted:
            return
        if self.e.future or self.e.preview or self.sound_state == "speaking":
            if self.until:
                self.until = now + self.timeout
        if self.audio or now < self.retry_audio:
            return
        if self.voice_feedback:
            reply, self.voice_feedback = self.voice_feedback, ""
            self.sound_state = "speaking"
            self.discard = False
            self.audio_stop = Event()
            self.audio = self.audio_pool.submit(
                self.narrate, reply, self.audio_stop, self.rate, self.speech_volume
            )
            return
        if self.pending_voice:
            row = self.e.s.get(self.pending_voice)
            if row and row["state"] in (
                "completed",
                "failed",
                "provider_wait",
                "offline",
                "cancelled",
                "paused",
                "unverified",
            ):
                self.pending_voice = ""
                reply = ""
                if row["state"] == "completed":
                    if row["action"] == "chat":
                        reply = row["result"]
                    elif row["action"] in ("web-search", "research"):
                        count = len(self.e.sources.get(row["session"], []))
                        reply = (
                            f"I found {count} sources. Would you like to open the first one?"
                            if count
                            else "I couldn't find a matching source."
                        )
                    elif row["action"] in (
                        "launch",
                        "app-window",
                        "notepad-text",
                        "volume",
                        "audio-mute",
                        "mkdir",
                        "open-document",
                        "trash",
                        "recover-file",
                        "reading-tab",
                        "public-site",
                        "settings-page",
                    ):
                        reply = self.e.summaries.pop(row["id"], "")
                elif row["state"] != "cancelled":
                    reply = (
                        "AI is unavailable right now. Local commands still work."
                        if row["action"] == "chat"
                        else "I couldn't verify that operation."
                    )
                if reply and not reply.lstrip().startswith(("{", "[")):
                    self.audio_stop = Event()
                    self.sound_state = "speaking"
                    self.discard = False
                    self.audio = self.audio_pool.submit(
                        self.narrate, reply[:550], self.audio_stop, self.rate, self.speech_volume
                    )
                    return
        reminder = self.e.s.db.execute(
            "SELECT rowid,body FROM messages WHERE rowid>? AND role='reminder' AND session=? ORDER BY rowid LIMIT 1",
            (self.last_reminder, self.session),
        ).fetchone()
        if reminder:
            self.last_reminder = reminder[0]
            self.sound_state = "speaking"
            self.audio_stop = Event()
            self.audio = self.audio_pool.submit(
                self.narrate,
                "Reminder. " + reminder[1][:300],
                self.audio_stop,
                self.rate,
                self.speech_volume,
            )
            return
        if self.e.future and not self.talk:
            self.audio_stop = Event()
            self.discard = False
            self.sound_state = "wake"
            self.audio = self.audio_pool.submit(voice.wake, self.audio_stop)
            return
        self.audio_stop = Event()
        self.discard = False
        if self.talk or now < self.until:
            self.talk = False
            self.sound_state = "listening"
            self.audio = self.audio_pool.submit(
                voice.record, self.audio_stop, self.meter, self.mic, max(0.1, self.until - now)
            )
        else:
            self.sound_state = "wake"
            self.audio = self.audio_pool.submit(voice.wake, self.audio_stop)

    @Slot()
    def tick(self):
        if self.delivery and self.delivery.done():
            try:
                self.notice.emit(self.delivery.result())
            except Exception as exc:
                self.notice.emit("Delivery • " + type(exc).__name__)
            self.delivery = None
        if self.scanning and self.scanning.done():
            try:
                answer = self.scanning.result()
                if not self.vision_stop.is_set():
                    if isinstance(answer, tuple):
                        self.picture, self.vision_text = answer
                        self.notice.emit("Capture ready for local review in Activity.")
                    else:
                        self.vision_text = answer
            except Exception as exc:
                self.notice.emit("Vision • " + type(exc).__name__)
            self.scanning = None
        if self.audio and self.audio.done():
            try:
                result = self.audio.result()
                if not self.discard and self.sound_state == "listening":
                    if not result:
                        self.audio = None
                    else:
                        self.sound_state = "transcribing"
                        self.audio_stop = Event()
                        key = (
                            credential(provider="groq")
                            if self.language != "windows" and "groq" in self.routes
                            else ""
                        )
                        self.audio = self.audio_pool.submit(
                            voice.recognize, result, key, self.language, self.audio_stop
                        )
                else:
                    if not self.discard and self.sound_state == "wake":
                        if result and result != "interrupt":
                            if result == "emergency":
                                self.audio = None
                                self.act("stop", "", "")
                                return
                            self.until = time.monotonic() + self.timeout
                            if not self.e.future:
                                self.heard(result if isinstance(result, str) else "Aarav")

                    if not self.discard and self.sound_state == "transcribing":
                        self.heard(result)
                    self.audio = None
            except Exception as exc:
                self.audio = None
                if not self.discard:
                    self.retry_audio = time.monotonic() + 3
                    if self.sound_state == "transcribing" and str(exc).startswith("No clear speech"):
                        self.retry_audio = 0
                        if self.reprompted:
                            self.until = 0
                        else:
                            self.reprompted = True
                            self.voice_feedback = "I didn't catch that. Please say it again."
                            self.until = time.monotonic() + self.timeout
                    self.notice.emit(
                        str(exc)
                        if self.sound_state == "transcribing"
                        and self.language == "windows"
                        and type(exc) is ValueError
                        else "Voice • " + type(exc).__name__
                    )
            if self.audio is None:
                self.sound_state = ""
                self.levels = [0.0] * 24
                self.timer.setInterval(350)
        if self.enabled and not self.halted.is_set():
            was_busy = bool(self.e.future)
            self.e.tick()
            due = self.e.s.db.execute(
                "SELECT 1 FROM messages WHERE rowid>? AND role='reminder' AND session=? LIMIT 1",
                (self.last_reminder, self.session),
            ).fetchone()
            if ((was_busy and not self.e.future) or due) and self.sound_state == "wake":
                self.discard = True
                self.audio_stop.set()
            self.listen()
        if self.timer.isActive():
            desired = (
                100
                if self.sound_state == "listening"
                else 200
                if self.e.future or self.audio or self.scanning
                else 350
                if self.bot or self.e.preview
                else 850
            )
            if self.timer.interval() != desired:
                self.timer.setInterval(desired)
        if self.e.future and self.e.future is not self.watched:
            self.watched = self.e.future
            self.watched.add_done_callback(lambda _: self.workerReady.emit())
        elif self.e.future is None:
            self.watched = None
        if self.enabled and not self.halted.is_set() and self.bot:
            self.bot.tick()
        s = self.e.s
        rows = [
            dict(r)
            for r in s.db.execute(
                "SELECT t.id,t.session,t.action,t.state,t.result,e.level,e.method FROM tasks t LEFT JOIN evidence e ON t.id=e.task ORDER BY t.state='approval' DESC,t.rowid DESC LIMIT 100"
            )
        ]
        sessions = sorted(
            {"Home", self.session}
            | {
                r[0]
                for r in s.db.execute(
                    "SELECT session FROM messages UNION SELECT session FROM tasks"
                )
            }
        )
        state = "Idle"
        for task in rows:
            task["agent"] = plans.agent(task["action"])
            task["title"] = {
                "chat": "Conversation",
                "research": "Public research",
                "launch": "Open application",
                "volume": "Playback volume",
                "browse": "Read web sources",
                "test": "Run developer test",
            }.get(task["action"], task["action"].replace("-", " ").title())
        if self.e.key:
            state = self.e.s.get(self.e.key)["state"]
        cooling = [self.e.router.cooldown.get(n, 0) for n in self.routes]
        now = time.monotonic()
        availability = (
            (", ".join(self.routes) + " configured")
            if self.routes and self.e.online == "No successful request yet"
            else self.e.online
        )
        if cooling and min(cooling) > now:
            availability = (
                f"Cloud cooldown · {math.ceil(min(cooling) - now)}s · Local controls ready"
            )
        elif cooling and ("Retry after" in availability or "cooldown" in availability):
            availability = "Cooldown ended · Retry from Chat"
        preview = list(self.e.preview or ())
        scope = None
        if self.e.preview:
            try:
                scope = self.e.consent.scope(self.e.preview, self.e.routes)
            except (ValueError, OSError):
                scope = None
        if preview and self.e.reserved:
            preview.append(
                "Independent read pair. Approve to start both reviewed reads. Deny cancels both."
            )
        summary = ""
        if preview and preview[2] == "chat":
            summary = cloud_review(preview[3], self.e.routes)
            preview.insert(3, "Approved fallback order: " + ", ".join(self.e.routes))
        if preview and preview[2] == "app-window":
            from core.lifecycle import parse

            op, target = parse(preview[3])
            summary = f"{op.title()} {target.app}\nWindow  ·  {target.title}\nThis approval applies only to the selected window."
            if op == "close":
                summary += "\nClosing may affect multiple tabs. Save your work first. Aarav will never dismiss a save prompt."
        if preview and self.e.preview and not scope:
            preview.append(self.e.consent.review_reason(self.e.preview, self.e.routes))
            if summary:
                summary += "\n\n" + preview[-1]
        if preview and preview[2] in registry.tools:
            preview.append("Permission: " + registry.tools[preview[2]].scope)
            tool = registry.tools[preview[2]]
            preview.append("Recovery: " + tool.rollback)
            if preview[2] == "install-pins":
                preview.append(
                    "Install exact cached wheels into a new .aarav-packages folder. Offline, no dependency resolution. Only approve trusted packages."
                )
            if preview[2] in ("test", "test-installed", "check", "git-init", "git-status"):
                preview.append(
                    "Developer command • runs on this PC with your user permissions. Test scripts can access personal data and the network. Review all source first."
                )
        if preview and preview[2] == "launch":
            preview.append(str(executable(preview[3])))
            if preview[3] in APPS[2:]:
                preview.append(
                    "Opens private workspace in external IDE. Check trust and extension settings."
                )
            if preview[3] == "Antigravity":
                preview.append("Signature unverified. Launch only if you trust this installation.")
        if preview and preview[2] in ("open-code", "open-antigravity"):
            preview.append(
                str(executable("VS Code" if preview[2] == "open-code" else "Antigravity"))
            )
            preview.append(
                "Verify this IDE and its extensions before sharing the selected file. Antigravity signature unverified."
            )
        timeline = s.timeline(self.session, self.query)
        from core.browser import report_links

        for row in timeline:
            if row["role"] == "workspace":
                row["sources"] = report_links(row["body"])
        data = dict(
            conversation=[
                r
                for r in timeline
                if r["role"] in ("user", "assistant", "workspace", "reminder", "error")
            ],
            memories=[
                r
                for r in timeline
                if r["role"]
                in ("preference", "project", "extracts", "reminder", "user", "assistant")
            ],
            activityRecords=[
                r for r in timeline if r["role"] in ("model", "proposal", "workspace", "error")
            ][-20:],
            activeTask=self.e.key,
            build="2026.12.25-r2 · " + ("Packaged" if getattr(sys, "frozen", False) else "Source"),
            timings=self.e.timings.summary(),
            diagnostics=[
                dict(
                    provider=n,
                    model=PROVIDERS[n].model,
                    status=self.e.router.status.get(n, "Untested"),
                    cooldown=max(0, math.ceil(self.e.router.cooldown.get(n, 0) - now)),
                    **self.e.router.health.get(n, {}),
                )
                for n in self.routes
            ],
            firstRun=not s.db.execute("SELECT 1 FROM settings WHERE name='setup'").fetchone(),
            recent=[
                dict(r)
                for r in s.db.execute("""SELECT strftime('%H:%M:%S',e.at,'unixepoch','localtime') AS clock,
             t.action,e.state FROM events e JOIN tasks t ON e.id=t.id ORDER BY e.rowid DESC LIMIT 30""")
            ],
            apps=list(APPS) + sorted(INSTALLED),
            image=self.picture,
            ocr=self.vision_text,
            scanning=bool(self.scanning),
            targets=self.targets,
            botStatus=self.bot.status if self.bot else "Disconnected",
            destination=str(self.bot.owner.chat) if self.bot and not self.bot.stopped else "",
            attachment=self.attachment[0] if self.attachment else "",
            spoken=self.attachment[1].decode("utf8")
            if self.attachment and self.attachment[0] == "spoken-reply.wav"
            else "",
            tools=[
                dict(
                    name=t.name,
                    scope=t.scope,
                    enabled=t.name not in registry.disabled,
                    blocked="agent:" + t.role in registry.disabled,
                )
                for t in registry.tools.values()
            ],
            agents=[
                dict(name="agent:" + role, enabled="agent:" + role not in registry.disabled)
                for role in sorted({t.role for t in registry.tools.values()})
            ],
            providers=[
                dict(name="provider:" + n, enabled="provider:" + n not in registry.disabled)
                for n in PROVIDERS
            ],
            stats=self.stats,
            resources=self.resources,
            network=self.network,
            session=self.session,
            sessions=sessions,
            tasks=rows,
            history=timeline,
            enabled=self.enabled,
            locked=self.locked,
            collapsed=self.prefs.get("sidebar") == "1",
            timeout=self.timeout,
            rate=self.rate,
            state=(
                state if self.e.future and self.sound_state == "wake" else self.sound_state or state
            )
            if self.enabled
            else ("Stopped" if self.locked else "Standby"),
            muted=self.muted,
            recognition=self.language,
            speechVolume=self.speech_volume,
            mic=self.mic,
            inputs=list(self.inputs.values()),
            inputIds=list(self.inputs),
            voices=self.voices,
            speaker=self.voice_name,
            neural=bool(self.neural_id),
            terminal=self.e.terminal,
            levels=self.levels[:],
            provider=availability
            if self.routes
            else "Enable a provider or add a key"
            if any("provider:" + n in registry.disabled for n in PROVIDERS)
            else "Key required",
            model=""
            if not self.e.router.active
            else self.e.router.active
            + " / "
            + (self.e.router.reported_model or PROVIDERS[self.e.router.active].model),
            policy=self.e.consent.view(),
            folderScope=scope["folder"] if scope else "",
            rememberScope=(scope["session"] + " • " + scope["detail"]) if scope else "",
            services="  •  ".join(
                n + " " + self.e.router.status.get(n, "untested") for n in self.routes
            ),
            stream=self.e.router.stream if state == "planning" else "",
            plainStream=self.e.router.plain and state == "planning",
            preview=preview,
            reviewSummary=summary,
            root=str(s.root),
        )
        if data != self.last:
            self.last = data
            self.updated.emit(data)

    @Slot(str, str, str)
    def act(self, action: str, value: str, extra: str):
        try:
            if action in ("chat", "connectVoice", "draft", "load-draft"):
                return
            if action == "start":
                if self.enabled or self.e.future and not self.e.future.done():
                    return
                if self.e.future:
                    self.e.tick()
                self.halted.clear()
                self.enabled = True
                self.activation = time.time()
                self.locked = self.muted = False
                self.retry_audio = self.until = 0
                owner = self.prefs.get("botOwner", "")
                if owner:
                    self.act("connect", "", owner)
                self.tick()
                return
            if action == "stop":
                self.neural_id = ""
                self.halted.set()
                self.enabled = False
                self.locked = self.muted = self.discard = True
                self.pending_voice = ""
                self.voice_feedback = ""
                self.picture = self.vision_text = ""
                self.talk = False
                self.until = 0
                self.audio_stop.set()
                self.vision_stop.set()
                self.e.stop.set()
                self.e.cancel(True)
            if action == "speaker":
                if value not in self.voices:
                    raise ValueError("Unknown voice")
                self.voice_name = value
                with self.e.s.db:
                    self.e.s.db.execute(
                        "INSERT OR REPLACE INTO settings VALUES('speaker',?)", (value,)
                    )
                self.tick()
                return
            if action == "neural":
                import re

                if value and (
                    extra != "consent"
                    or not re.fullmatch("[A-Za-z0-9]{12,48}", value)
                    or not credential(provider="elevenlabs")
                ):
                    raise ValueError("Save your free ElevenLabs key and enter a valid voice ID.")
                self.neural_id = value
                self.tick()
                return
            if action == "recognition":
                if value not in ("windows", "auto", "en", "hi") or (
                    value != "windows" and "groq" not in self.routes
                ):
                    raise ValueError("Configure an authorised Groq account first.")
                if self.enabled and (not self.muted or self.audio):
                    raise ValueError(
                        "Mute and wait for capture to finish before switching recognition."
                    )
                self.language = value
                self.tick()
                return
            if action in ("sidebar", "voiceTimeout", "voiceRate", "speechVolume", "mic"):
                n = int(value)
                if action == "speechVolume":
                    self.speech_volume = n = max(0, min(100, n))
                elif action == "mic":
                    if n not in self.inputs:
                        raise ValueError("Microphone unavailable")
                    self.mic = n
                    with self.e.s.db:
                        self.e.s.db.execute(
                            "INSERT OR REPLACE INTO settings VALUES('inputName',?)",
                            (self.inputs[n],),
                        )
                elif action == "voiceTimeout":
                    self.timeout = n = max(5, min(120, n))
                elif action == "voiceRate":
                    self.rate = n = max(-5, min(5, n))
                else:
                    n = int(bool(n))
                self.prefs[action] = str(n)
                with self.e.s.db:
                    self.e.s.db.execute(
                        "INSERT OR REPLACE INTO settings VALUES(?,?)", (action, str(n))
                    )
                self.tick()
                return
            if (not self.enabled or self.halted.is_set()) and action not in (
                "setup",
                "stop",
                "mode",
                "reset",
                "revoke",
                "key",
                "permission",
                "refresh-vault",
                "revoke-key",
                "session",
                "filter",
                "disconnect",
                "revokeBot",
                "cancelTransfer",
            ):
                self.notice.emit("Press START on this computer first.")
                return
            if action == "previewSpeech":
                self.audio_stop.set()
                self.discard = True
                self.audio_stop = Event()
                self.sound_state = "speaking"
                self.audio = self.audio_pool.submit(
                    self.narrate,
                    "Hello, I am Aarav. How can I help?",
                    self.audio_stop,
                    self.rate,
                    self.speech_volume,
                )
                return
            if action == "talk":
                self.audio_stop.set()
                self.discard = True
                self.reprompted = False
                self.talk = True
                self.until = time.monotonic() + self.timeout
                self.retry_audio = 0
                self.tick()
                return
            if action in ("stop", "disconnect", "revokeBot"):
                self.attachment = None
                if action == "stop":
                    self.vision_stop.set()
                if self.bot:
                    self.bot.close()
                self.bot = None
                if action == "revokeBot":
                    credential("", "telegram")
            if action in ("disconnect", "revokeBot"):
                self.prefs.pop("botOwner", None)
                with self.e.s.db:
                    self.e.s.db.execute("INSERT OR REPLACE INTO settings VALUES('botOwner','')")
                self.tick()
                return
            if action in ("stop", "mute", "interrupt"):
                self.discard = True
                self.audio_stop.set()
            if action == "clearCapture":
                self.vision_stop.set()
                self.picture = self.vision_text = ""
            elif action in ("capture", "describe"):
                if self.scanning:
                    raise ValueError("Vision is busy")
                self.vision_stop = Event()
                if action == "capture":
                    self.picture = self.vision_text = ""
                    pix = QGuiApplication.primaryScreen().grabWindow(0)
                    if pix.isNull():
                        raise ValueError("Capture unavailable")
                    self.scanning = self.vision_pool.submit(vision.ocr, pix.toImage())
                else:
                    if not self.picture or "gemini" not in self.routes:
                        raise ValueError("Requires capture and unbilled Gemini key")
                    self.scanning = self.vision_pool.submit(
                        vision.describe,
                        self.picture,
                        credential(provider="gemini"),
                        self.vision_stop,
                    )
            elif action == "cancelTransfer":
                self.attachment = None
            elif action == "transfer":
                if not self.bot or self.bot.stopped or self.delivery:
                    raise ValueError("Connect Telegram first")
                if value == "spoken":
                    if not extra.strip() or len(extra) > 280 or "\x00" in extra:
                        raise ValueError("Choose an assistant reply up to 280 characters")
                    self.attachment = ("spoken-reply.wav", extra.encode(), self.bot)
                elif value == "capture":
                    import base64

                    if not self.picture:
                        raise ValueError("Capture an image first")
                    self.attachment = ("capture.png", base64.b64decode(self.picture), self.bot)
                else:
                    from core.tools import validate

                    validate("preview", value)
                    folder = self.e.s.root / "workspace"
                    path = folder / value
                    if (
                        folder.resolve() != folder
                        or folder.is_junction()
                        or path.resolve() != path
                        or not path.is_file()
                        or path.stat().st_nlink != 1
                        or path.stat().st_file_attributes & 1024
                    ):
                        raise ValueError("Invalid file")
                    with path.open("rb") as src:
                        data = src.read(6000001)
                    if not 0 < len(data) <= 6000000:
                        raise ValueError("Empty file or over 6 MB")
                    self.attachment = (value, data, self.bot)
            elif action == "deliver":
                if (
                    not self.attachment
                    or not self.bot
                    or self.bot is not self.attachment[2]
                    or str(self.bot.owner.chat) != value
                ):
                    raise ValueError("Changed destination")
                self.delivery = self.bot.pool.submit(
                    self.bot.upload, self.attachment[0], self.attachment[1]
                )
                self.attachment = None
            elif action == "connect":
                self.attachment = None

                if self.bot:
                    self.bot.close()
                owner = Owner(int(extra), int(extra))
                self.bot = Bot(
                    self.e, owner, value or credential(provider="telegram"), self.session
                )
                self.bot.activation = self.activation
                self.bot.emergency = lambda: self.act("stop", "", "")
                self.prefs["botOwner"] = extra
                with self.e.s.db:
                    self.e.s.db.execute(
                        "INSERT OR REPLACE INTO settings VALUES('botOwner',?)", (extra,)
                    )
                if value:
                    credential(value, "telegram")
            elif action == "mute":
                self.muted = not self.muted
            elif action == "interrupt":
                pass
            elif action == "finishVoice":
                self.audio_stop.set()
            elif action in ("record", "speak", "wake"):
                if self.audio or self.muted:
                    raise ValueError("Unmute voice and wait for current audio")
                self.audio_stop = Event()
                self.discard = False
                if action == "wake":
                    self.sound_state = "wake"
                    self.audio = self.audio_pool.submit(voice.wake, self.audio_stop)
                elif action == "record":
                    if value != "windows" and "groq" not in self.routes:
                        raise ValueError("Configure an unbilled Groq key first")
                    self.language = value
                    self.sound_state = "listening"
                    self.timer.setInterval(100)
                    self.audio = self.audio_pool.submit(voice.record, self.audio_stop, self.meter)
                else:
                    self.sound_state = "speaking"
                    self.audio = self.audio_pool.submit(
                        self.narrate, value, self.audio_stop, int(extra), self.speech_volume
                    )
            elif action == "mail-key":
                import re

                if value and not re.fullmatch(r"[A-Za-z0-9_.+-]{1,64}@gmail\.com", extra):
                    raise ValueError("Enter Gmail address")
                if value and not re.fullmatch("[a-zA-Z0-9]{16}", value):
                    raise ValueError("Use 16-character app password")
                credential(extra + "|" + value if value else "", "gmail")
                self.notice.emit("Mailbox credential updated")
            elif action in ("send-mail", "inbox"):
                account = credential(provider="gmail").partition("|")[0]
                self.e.submit(self.session, action, account + "\n" + value)
            elif action == "windows":
                from core.control import targets

                self.targets = targets()
            elif action == "setup":
                with self.e.s.db:
                    self.e.s.db.execute("INSERT OR REPLACE INTO settings VALUES ('setup','done')")
            elif action == "permission":
                if extra not in ("enable", "disable"):
                    raise ValueError("Invalid permission operation")
                if value.startswith("provider:") and (self.audio or self.scanning):
                    raise ValueError("Stop voice and vision before changing providers")
                self.e.permission(value, extra == "enable")
                self.routes = self.e.configured()
                if value.startswith("provider:"):
                    self.e.router.active = ""
                    self.e.online = "No successful request yet"
            elif action == "refresh-vault":
                self.routes = self.e.configured()
            elif action in ("key", "revoke-key"):
                if extra not in ("openrouter", "groq", "gemini", "elevenlabs"):
                    raise ValueError("Confirm unbilled account")
                if (action == "key") != bool(value):
                    raise ValueError("Check credential action")
                credential(value, extra)
                self.routes = self.e.configured()
                self.e.router.status.pop(extra, None)
                self.e.online = "No successful request yet"
                if value:
                    self.keySaved.emit(extra)
                self.notice.emit(extra + (" saved and read back" if value else " revoked"))
            elif action == "session":
                if not value.strip() or len(value) > 48:
                    raise ValueError("Choose a session name of 1–48 characters")
                self.session = value.strip()
                self.query = ""
            elif action == "repeat":
                self.e.s.schedule(self.session, value, int(extra))
            elif action in ("pin-project", "preference"):
                from core.store import redact

                if value.strip():
                    self.e.s.message(self.session, action.removeprefix("pin-"), redact(value))
            elif action == "revise":
                self.e.s.revise(self.session, int(extra), value)
            elif action == "digest":
                digest = self.e.s.digest(self.session)
                if digest:
                    self.e.s.message(self.session, "extracts", digest)
            elif action == "filter":
                self.query = value
            elif action == "export":
                self.notice.emit(str(self.e.s.export(self.session)))
            elif action == "forget":
                if value != self.session or self.e.key:
                    raise ValueError("Wait for active work and confirm the session name")
                self.e.consent.forget(value)
                self.e.file_context.pop(value, None)
                self.e.sources.pop(value, None)
                self.e.page.pop(value, None)
                self.e.windows.pop(value, None)
                self.e.s.forget(value)
                self.session = "Home"
            elif action == "approve":
                self.e.approve(value, extra or "once")
            elif action in ("mode", "reset", "revoke"):
                self.e.consent.manage(action, value)
                self.notice.emit("Permissions updated")
            elif action == "repair":
                if not self.routes:
                    raise ValueError("Configure a free provider first")
                self.e.repair(value)
            elif action == "start-plan":
                plans.start(self.e.s, value)
            elif action == "replan":
                if not self.routes:
                    raise ValueError("Configure an unbilled provider before replanning")
                plans.replan(self.e.s, value)
            elif action == "retry":
                self.e.retry(value, self.session)
            elif action == "cancel-one":
                self.e.cancel_one(value, self.session)
            elif action == "toggle":
                self.e.toggle(value)
            elif action == "deny":
                self.e.cancel()
            elif action == "stop":
                pass
            else:
                if action == "chat" and not self.routes:
                    raise ValueError("Set an unbilled provider key in Settings")
                self.e.submit(self.session, action, value, int(extra or "0"), local=True)
            self.tick()
        except ValueError as exc:
            self.notice.emit(str(exc))
        except Exception as exc:
            self.notice.emit(type(exc).__name__)

    def meter(self, value: float) -> None:
        self.levels = self.levels[1:] + [value]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--data",
        type=Path,
        default=Path(sys.executable if getattr(sys, "frozen", False) else __file__)
        .resolve()
        .parent,
    )
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--verify-package", action="store_true")
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    root = private_root(args.data)
    for variable in ("TEMP", "TMP", "TMPDIR", "QML_DISK_CACHE_PATH", "PLAYWRIGHT_BROWSERS_PATH"):
        os.environ[variable] = str(root)
    os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QStyle

    app = QApplication(sys.argv[:1] + (["--native"] if args.native else []))
    lock = QLockFile(str(root / "instance.lock"))
    if not lock.tryLock(0):
        return 2
    bridge = Bridge(Engine(Store(root)))
    ui = QQmlApplicationEngine()
    ui.rootContext().setContextProperty("smokeMode", args.smoke)
    ui.rootContext().setContextProperty("backend", bridge)
    ui.load(QUrl.fromLocalFile(str(Path(__file__).parent / "app" / "Main.qml")))
    if not ui.rootObjects():
        return 1
    bridge.tick()
    if args.smoke:

        def capture():
            window = ui.rootObjects()[0]
            if isinstance(window, QQuickWindow) and window.grabWindow().save(
                str(root / "dashboard-test.png")
            ):
                if args.verify_package:
                    from tempfile import TemporaryDirectory
                    from core.tools import run

                    evidence = []
                    try:
                        _, recognized = vision.ocr(window.grabWindow())
                        if not ("Dashboard" in recognized or "Settings" in recognized):
                            raise ValueError("No OCR labels")
                        evidence.append("Windows OCR passed")
                        with TemporaryDirectory(dir=root) as temp:
                            for ext in ["pdf", "docx", "xlsx", "pptx"]:
                                if "Example" not in run(
                                    Path(temp), "document", "check." + ext + "\nExample"
                                ):
                                    raise ValueError("Missing text")
                                evidence.append(ext + " readback passed")
                        from playwright.sync_api import sync_playwright

                        with sync_playwright() as driver:
                            if driver.chromium.name != "chromium":
                                raise ValueError("Missing browser driver")
                        evidence.append("Playwright driver started")
                    except Exception as exc:
                        evidence.append(type(exc).__name__ + " " + str(exc)[:250])
                        app.exit(5)
                        return
                    finally:
                        (root / "package-check.txt").write_text(
                            "\n".join(evidence), encoding="utf8"
                        )
                app.exit(0)
            else:
                app.exit(3)

        QTimer.singleShot(1300, capture)
        QTimer.singleShot(30000, lambda: app.exit(4))
    from core.emergency import Hotkey

    hotkey = Hotkey(bridge.halt)
    if not args.smoke:
        hotkey.start()

        def check_hotkey():
            if not hotkey.registered:
                bridge.notice.emit("Ctrl+Alt+Esc unavailable. Use STOP ALL.")

        QTimer.singleShot(800, check_hotkey)
        window = ui.rootObjects()[0]
        assert isinstance(window, QQuickWindow)
        if QSystemTrayIcon.isSystemTrayAvailable():
            tray = QSystemTrayIcon(
                app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon), app
            )
            tray.setToolTip("AaravOS - click to restore")

            def restore(reason):
                if reason == QSystemTrayIcon.ActivationReason.Trigger:
                    window.showNormal()
                    window.requestActivate()

            tray.activated.connect(restore)
            tray.show()
    result = app.exec()
    hotkey.done.set()
    bridge.e.stop.set()
    bridge.vision_stop.set()
    bridge.vision_pool.shutdown(cancel_futures=True)
    if bridge.bot:
        bridge.bot.close()
    bridge.audio_stop.set()
    bridge.audio_pool.shutdown(cancel_futures=True)
    bridge.e.pool.shutdown(cancel_futures=True)
    bridge.e.reader.worker.submit(bridge.e.reader.reset).result()
    bridge.e.reader.worker.shutdown()
    bridge.e.router.close()
    bridge.e.s.db.close()
    return result


if __name__ == "__main__":
    sys.exit(main())
