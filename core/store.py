import json
import re
import sqlite3
import time
from pathlib import Path
from uuid import uuid4
from .registry import registry


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.db = sqlite3.connect(root / "memory.sqlite", timeout=2)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE VIRTUAL TABLE IF NOT EXISTS messages USING fts5(session UNINDEXED, role UNINDEXED, body);
        CREATE TABLE IF NOT EXISTS tasks(
          id TEXT PRIMARY KEY, session TEXT, action TEXT, payload TEXT,
          state TEXT, due REAL, expires REAL DEFAULT 0, result TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(at REAL, id TEXT, state TEXT);
        CREATE TABLE IF NOT EXISTS turns(client TEXT PRIMARY KEY,request TEXT UNIQUE,task TEXT UNIQUE,mid INTEGER UNIQUE,created REAL,signature TEXT);
        CREATE TABLE IF NOT EXISTS drafts(session TEXT PRIMARY KEY,body TEXT);
        CREATE TABLE IF NOT EXISTS message_times(mid INTEGER PRIMARY KEY,created REAL);
        CREATE TABLE IF NOT EXISTS responses(mid INTEGER PRIMARY KEY,summary TEXT);
        CREATE TRIGGER IF NOT EXISTS remove_response AFTER DELETE ON message_times BEGIN DELETE FROM responses WHERE mid=OLD.mid; END;
        CREATE TRIGGER IF NOT EXISTS purge_turn AFTER DELETE ON tasks BEGIN DELETE FROM turns WHERE task=OLD.id; END;
        CREATE TABLE IF NOT EXISTS evidence(task TEXT PRIMARY KEY,scope TEXT,level TEXT,method TEXT,size INTEGER);
        CREATE TRIGGER IF NOT EXISTS remove_evidence AFTER DELETE ON tasks
            BEGIN DELETE FROM evidence WHERE task=OLD.id; END;
        CREATE TABLE IF NOT EXISTS dependencies(child TEXT PRIMARY KEY, parent TEXT);
        CREATE INDEX IF NOT EXISTS tasks_due ON tasks(state,due);
        CREATE TABLE IF NOT EXISTS plan_steps(root TEXT,child TEXT PRIMARY KEY,position INTEGER,role TEXT,scope TEXT);
        CREATE TABLE IF NOT EXISTS read_pairs(first_id TEXT PRIMARY KEY,second_id TEXT UNIQUE);
        CREATE TRIGGER IF NOT EXISTS remove_pair AFTER DELETE ON plan_steps
            BEGIN DELETE FROM read_pairs WHERE first_id=OLD.child OR second_id=OLD.child; END;
        CREATE TABLE IF NOT EXISTS step_policy(child TEXT PRIMARY KEY,action TEXT,role TEXT,scope TEXT,risk TEXT,seconds INTEGER,retries INTEGER,verification TEXT);
        CREATE TRIGGER IF NOT EXISTS remove_policy AFTER DELETE ON plan_steps
            BEGIN DELETE FROM step_policy WHERE child=OLD.child; END;
        CREATE TABLE IF NOT EXISTS quota(provider TEXT PRIMARY KEY,until REAL);
        CREATE TABLE IF NOT EXISTS offline_retry(task TEXT PRIMARY KEY,attempts INTEGER NOT NULL);
        CREATE TRIGGER IF NOT EXISTS remove_offline_retry AFTER DELETE ON tasks
            BEGIN DELETE FROM offline_retry WHERE task=OLD.id; END;
        CREATE TABLE IF NOT EXISTS repairs(request TEXT PRIMARY KEY, failed TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS repair_inputs(request TEXT PRIMARY KEY,source_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS replans(original TEXT PRIMARY KEY,request TEXT UNIQUE);
        CREATE TRIGGER IF NOT EXISTS remove_replan AFTER DELETE ON tasks
            BEGIN DELETE FROM replans WHERE original=OLD.id OR request=OLD.id; END;
        CREATE TRIGGER IF NOT EXISTS remove_repair_input AFTER DELETE ON repairs
            BEGIN DELETE FROM repair_inputs WHERE request=OLD.request; END;
        CREATE TABLE IF NOT EXISTS disabled(tool TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS repeats(task TEXT PRIMARY KEY, seconds INTEGER);
        """)
        with self.db:
            for row in self.db.execute(
                "SELECT id FROM tasks WHERE state IN ('planning','executing','verifying','approval')"
            ).fetchall():
                self.transition(row["id"], "interrupted")

    def message(self, session: str, role: str, body: str, *, summary: str = "") -> None:
        with self.db:
            mid = self.db.execute(
                "INSERT INTO messages VALUES(?,?,?)", (session, role, body)
            ).lastrowid
            self.db.execute("INSERT OR REPLACE INTO message_times VALUES(?,?)", (mid, time.time()))
            if summary:
                self.db.execute("INSERT OR REPLACE INTO responses VALUES(?,?)", (mid, summary))

    def chat(
        self,
        session: str,
        body: str,
        prompt: str,
        client: str,
        signature: str,
        delay: int,
        *,
        operation: str = "chat",
        answer: str = "",
        preference: str = "",
        reminder: tuple[int, str] | None = None,
    ) -> str:
        if len(prompt) > 16000 or not body.strip() or len(client) > 128:
            raise ValueError("Check message length")
        key = uuid4().hex
        now = time.time()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            prior = self.db.execute(
                "SELECT task,signature FROM turns WHERE client=?", (client,)
            ).fetchone()
            if prior:
                if prior["signature"] != signature:
                    raise ValueError("Message ID reused with different content")
                return prior["task"]
            self.db.execute(
                "INSERT INTO tasks VALUES(?,?,?,?,?,?,0,'')",
                (key, session, operation, prompt, "queued", now + delay),
            )
            mid = self.db.execute(
                "INSERT INTO messages VALUES(?,?,?)", (session, "user", body)
            ).lastrowid
            self.db.execute("INSERT OR REPLACE INTO message_times VALUES(?,?)", (mid, now))
            self.db.execute(
                "INSERT INTO turns VALUES(?,?,?,?,?,?)",
                (client, uuid4().hex, key, mid, now, signature),
            )
            self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, key, "queued"))
            self.db.execute("DELETE FROM drafts WHERE session=? AND body=?", (session, body))
            if reminder:
                delay_seconds, message = reminder
                timer_key = uuid4().hex
                self.db.execute(
                    "INSERT INTO tasks VALUES(?,?,?,?,?,?,0,'')",
                    (timer_key, session, "remind", message, "queued", now + delay_seconds),
                )
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, timer_key, "queued"))
            if answer:
                if preference:
                    pin = self.db.execute(
                        "INSERT INTO messages VALUES(?,?,?)",
                        (session, "preference", "Preferred name - " + preference),
                    ).lastrowid
                    self.db.execute("INSERT OR REPLACE INTO message_times VALUES(?,?)", (pin, now))
                aid = self.db.execute(
                    "INSERT INTO messages VALUES(?,?,?)", (session, "assistant", answer)
                ).lastrowid
                self.db.execute("INSERT OR REPLACE INTO message_times VALUES(?,?)", (aid, now))
                self.db.execute(
                    "UPDATE tasks SET state='completed',result=? WHERE id=?", (answer, key)
                )
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, key, "completed"))
        return key

    def timeline(self, session: str, query: str = "") -> list[dict]:
        sql = """SELECT m.rowid,m.role,m.body,strftime('%H:%M',d.created,'unixepoch','localtime') clock,
            t.id task,t.action,t.state,t.result,r.summary FROM messages m LEFT JOIN message_times d ON d.mid=m.rowid
            LEFT JOIN responses r ON r.mid=m.rowid
            LEFT JOIN turns u ON u.mid=m.rowid LEFT JOIN tasks t ON t.id=u.task WHERE m.session=?"""
        args = [session]
        if query:
            sql += " AND messages MATCH ?"
            args.append('"' + query[:100].replace('"', '""') + '"')
        rows = self.db.execute(sql + " ORDER BY m.rowid DESC LIMIT 200", args)
        return list(reversed([dict(r) for r in rows]))

    def history(self, session: str, query: str = "", limit: int = 100) -> list[dict]:
        sql = "SELECT rowid,role,body FROM messages WHERE session=?"
        args: list = [session]
        if query:
            sql += " AND messages MATCH ?"
            args.append('"' + query[:100].replace('"', '""') + '"')
        rows = self.db.execute(sql + " ORDER BY rowid DESC LIMIT ?", (*args, limit))
        return list(reversed([dict(row) for row in rows]))

    def revise(self, session: str, mid: int, text: str) -> None:
        if len(text) > 8000:
            raise ValueError("Message too long")
        with self.db:
            if not self.db.execute(
                "SELECT 1 FROM messages WHERE rowid=? AND session=?", (mid, session)
            ).fetchone():
                return  # Stale or cross-session edits have no effect.
            self.db.execute(
                "DELETE FROM message_times WHERE mid IN (SELECT rowid FROM messages WHERE session=? AND role='extracts' AND rowid!=?)",
                (session, mid),
            )
            self.db.execute(
                "DELETE FROM messages WHERE session=? AND role='extracts' AND rowid!=?",
                (session, mid),
            )
            if not text:
                self.db.execute("UPDATE turns SET mid=NULL WHERE mid=?", (mid,))
                self.db.execute("DELETE FROM message_times WHERE mid=?", (mid,))
            if text:
                self.db.execute(
                    "UPDATE messages SET body=? WHERE session=? AND rowid=?",
                    (redact(text), session, mid),
                )
            else:
                self.db.execute("DELETE FROM messages WHERE session=? AND rowid=?", (session, mid))

    def digest(self, session: str) -> str:
        """Local extractive timeline. Keep durable decisions and cover early and recent turns."""
        eligible = "session=? AND role IN ('user','assistant','project','preference')"
        select = "SELECT rowid,role,substr(body,1,600) body FROM messages WHERE "
        pins = self.db.execute(
            select + "session=? AND role IN ('project','preference') ORDER BY rowid DESC LIMIT 6",
            (session,),
        )
        chosen = {r["rowid"]: r for r in pins}
        count = self.db.execute(
            "SELECT count(*) FROM messages WHERE " + eligible, (session,)
        ).fetchone()[0]
        if not count:
            return ""
        rows = self.db.execute(
            select + eligible + " ORDER BY rowid DESC LIMIT 500", (session,)
        ).fetchall()
        # Bounded samples for very long histories, always include the opening exchange.
        if count > 500:
            rows.extend(
                self.db.execute(
                    select + eligible + " ORDER BY rowid LIMIT 2", (session,)
                ).fetchall()[::-1]
            )
        offsets = set(range(min(5, len(rows)))) | {round(i * (len(rows) - 1) / 8) for i in range(9)}
        for offset in offsets:
            row = rows[offset]
            chosen[row["rowid"]] = row
        lines = [f"Local extracts from {count} retained messages"]
        for ident, row in sorted(chosen.items()):
            snippet = " ".join(redact(row["body"]).split())[:180]
            if snippet:
                lines.append(f"#{ident} {row['role']} — {snippet}")
        return "\n".join(lines)

    def context(self, session: str, text: str) -> list[dict]:
        from .intent import conversational

        if conversational(text):
            return []
        pinned = self.db.execute(
            "SELECT rowid,role,body FROM messages WHERE session=? AND role IN ('project','preference') ORDER BY rowid DESC LIMIT 4",
            (session,),
        )
        records = [dict(r) for r in pinned]
        words = sorted(set(re.findall(r"\w{4,}", text)), key=lambda w: (-len(w), w))[:2]
        for word in words:
            records += self.history(session, word, 2)
        records += self.history(session, limit=6)
        excluded = (
            {
                r[0]
                for r in self.db.execute(
                    """SELECT u.mid FROM turns u JOIN tasks t ON t.id=u.task WHERE u.mid IN ("""
                    + ",".join("?" for _ in records)
                    + ") AND (t.state!='completed' OR t.action!='chat' OR EXISTS(SELECT 1 FROM plan_steps p WHERE p.root=t.id))",
                    [r["rowid"] for r in records],
                )
            }
            if records
            else set()
        )
        return list(
            {
                m["rowid"]: m
                for m in records
                if m["rowid"] not in excluded
                if m["role"] in ("user", "assistant", "project", "preference")
            }.values()
        )[:14]

    def schedule(self, session: str, body: str, seconds: int) -> str:
        if not 60 <= seconds <= 604800:
            raise ValueError("Invalid interval")
        key = self.enqueue(session, "remind", body, seconds)
        with self.db:
            self.db.execute("INSERT INTO repeats VALUES (?,?)", (key, seconds))
        return key

    def deliver(self) -> None:
        now = time.time()
        with self.db:
            for (key,) in self.db.execute(
                "SELECT id FROM tasks WHERE state='offline' AND due<=? LIMIT 10", (now,)
            ).fetchall():
                self.db.execute(
                    "UPDATE tasks SET state='queued',result='Renew cloud approval' WHERE id=?",
                    (key,),
                )
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, key, "queued"))
            rows = self.db.execute(
                "SELECT t.*,r.seconds FROM tasks t LEFT JOIN repeats r ON r.task=t.id WHERE t.action='remind' AND t.state='queued' AND t.due<=? LIMIT 10",
                (now,),
            ).fetchall()
            for row in rows:
                self.db.execute(
                    "INSERT INTO messages VALUES(?,?,?)",
                    (row["session"], "reminder", row["payload"]),
                )
                interval = row["seconds"]
                due = row["due"]
                if interval:
                    due += interval * (1 + int((now - due) // interval))
                self.db.execute(
                    "UPDATE tasks SET due=?,state=? WHERE id=?",
                    (due, "queued" if interval else "completed", row["id"]),
                )
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, row["id"], "delivered"))

    def disconnected(self, key: str) -> None:
        now = time.time()
        with self.db:
            self.db.execute(
                """INSERT INTO offline_retry VALUES(?,1)
                ON CONFLICT(task) DO UPDATE SET attempts=attempts+1""",
                (key,),
            )
            attempts = self.db.execute(
                "SELECT attempts FROM offline_retry WHERE task=?", (key,)
            ).fetchone()[0]
            delay = (30, 120, 600)[attempts - 1] if attempts <= 3 else 0
            state = "offline" if delay else "paused"
            message = (
                f"Connection failed. New review in {delay}s ({attempts}/3)."
                if delay
                else "Automatic review budget exhausted. Resume manually."
            )
            self.db.execute(
                "UPDATE tasks SET state=?,due=?,result=?,expires=0 WHERE id=?",
                (state, now + delay, message, key),
            )
            self.db.execute("INSERT INTO events VALUES(?,?,?)", (now, key, state))

    def export(self, session: str) -> Path:
        path = self.root / f"export-{uuid4().hex}.json"
        with path.open("x", encoding="utf8") as f:
            json.dump(self.history(session, limit=-1), f, ensure_ascii=False)
        return path

    def forget(self, session: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM drafts WHERE session=?", (session,))
            self.db.execute(
                "DELETE FROM message_times WHERE mid IN (SELECT rowid FROM messages WHERE session=?)",
                (session,),
            )
            self.db.execute("DELETE FROM messages WHERE session=?", (session,))
            self.db.execute(
                "DELETE FROM repairs WHERE request IN (SELECT id FROM tasks WHERE session=?)",
                (session,),
            )
            self.db.execute(
                "DELETE FROM plan_steps WHERE root IN (SELECT id FROM tasks WHERE session=?)",
                (session,),
            )
            self.db.execute(
                "DELETE FROM repeats WHERE task IN (SELECT id FROM tasks WHERE session=?)",
                (session,),
            )
            self.db.execute(
                "DELETE FROM dependencies WHERE child IN (SELECT id FROM tasks WHERE session=?)",
                (session,),
            )
            self.db.execute("DELETE FROM tasks WHERE session=?", (session,))

    def enqueue(self, session: str, action: str, payload: str, delay: int = 0) -> str:
        if action not in {"chat", "remind", *registry.tools} or not 0 < len(payload) <= 16000:
            raise ValueError("Invalid task")
        key = uuid4().hex
        with self.db:
            self.db.execute(
                "INSERT INTO tasks VALUES(?,?,?,?,?,?,0,'')",
                (key, session, action, payload, "queued", time.time() + delay),
            )
            self.transition(key, "queued")
        return key

    def transition(self, key: str, state: str, result: str = "") -> None:
        with self.db:
            if self.db.execute(
                "UPDATE tasks SET state=?,result=?,expires=? WHERE id=?",
                (state, result, time.time() + 120 if state == "approval" else 0, key),
            ).rowcount:
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (time.time(), key, state))

    def get(self, key: str) -> sqlite3.Row:
        return self.db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()

    def approved(self, key: str, session: str, action: str, payload: str) -> bool:
        row = self.get(key)
        return bool(
            row
            and row["state"] == "approval"
            and row["expires"] > time.time()
            and (row["session"], row["action"], row["payload"]) == (session, action, payload)
        )


def redact(value: str) -> str:
    return re.sub(
        r"(?i)(?:\b(?:password|token|secret|api[_ -]?key|authorization)\s*[:=]\s*.*|(?:sk-|gsk_|AIza|ghp_)\S+)",
        "[redacted]",
        value,
    )
