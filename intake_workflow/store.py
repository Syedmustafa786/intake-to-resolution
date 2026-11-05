"""SQLite persistence: runs, the team queues, and the outbox. Survives restarts."""

import json
import sqlite3
import threading
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from .models import Decision, Extraction, Run


class Store:
    """Holds runs plus the two mock downstream systems (team queue, requester outbox)."""

    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)   # API serves from a thread pool
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, requester TEXT, text TEXT, state TEXT,
                    extraction TEXT, decision TEXT, final TEXT, history TEXT);
                CREATE TABLE IF NOT EXISTS queue (
                    n INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, team TEXT, priority TEXT, note TEXT);
                CREATE TABLE IF NOT EXISTS outbox (
                    n INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, to_user TEXT, message TEXT);
            """)

    # --- runs ---
    @staticmethod
    def _dump(obj: Any) -> Optional[str]:
        return None if obj is None else json.dumps(asdict(obj))

    def save(self, run: Run) -> None:
        """Insert or update a run."""
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?)",
                (run.id, run.requester, run.text, run.state, self._dump(run.extraction),
                 self._dump(run.decision), self._dump(run.final), json.dumps(run.history)))
            self.db.commit()

    def get(self, run_id: str) -> Optional[Run]:
        """Load a run by id, or None."""
        with self.lock:
            row = self.db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            return None
        rid, requester, text, state, ext, dec, fin, hist = row
        return Run(rid, requester, text, state,
                   Extraction(**json.loads(ext)) if ext else None,
                   Decision(**json.loads(dec)) if dec else None,
                   Decision(**json.loads(fin)) if fin else None,
                   json.loads(hist))

    def in_state(self, state: str) -> List[Run]:
        """All runs currently in a state, oldest first."""
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT id FROM runs WHERE state = ? ORDER BY rowid", (state,))]
        return [self.get(i) for i in ids]  # type: ignore[misc]

    def compare_and_set_state(self, run_id: str, expected: str, new: str) -> bool:
        """Atomically move a run between states. False if it was not in ``expected``.

        This is what stops two reviewers from executing the same run twice.
        """
        with self.lock:
            cur = self.db.execute("UPDATE runs SET state = ? WHERE id = ? AND state = ?", (new, run_id, expected))
            self.db.commit()
            return cur.rowcount == 1

    # --- mock downstream systems ---
    def enqueue(self, run_id: str, team: str, priority: str, note: str) -> None:
        """Put work on a team's queue."""
        with self.lock:
            self.db.execute("INSERT INTO queue (run_id, team, priority, note) VALUES (?,?,?,?)",
                            (run_id, team, priority, note))
            self.db.commit()

    def send(self, run_id: str, to_user: str, message: str) -> None:
        """Put a message in the requester's outbox."""
        with self.lock:
            self.db.execute("INSERT INTO outbox (run_id, to_user, message) VALUES (?,?,?)", (run_id, to_user, message))
            self.db.commit()

    def queue_for(self, run_id: str) -> List[Dict[str, str]]:
        """Queue entries created for a run."""
        with self.lock:
            rows = self.db.execute("SELECT team, priority, note FROM queue WHERE run_id = ? ORDER BY n", (run_id,)).fetchall()
        return [{"team": t, "priority": p, "note": n} for t, p, n in rows]

    def outbox_for(self, run_id: str) -> List[str]:
        """Messages sent for a run."""
        with self.lock:
            return [m for (m,) in self.db.execute("SELECT message FROM outbox WHERE run_id = ? ORDER BY n", (run_id,))]
