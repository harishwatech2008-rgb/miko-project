"""Persistent SQLite memory store for Project Miko (Phase 8)."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from src.personality.mood import MoodState


@dataclass(slots=True, frozen=True)
class MemoryEntry:
    """A remembered user fact or preference stored in SQLite."""

    key: str
    fact_text: str
    category: str
    importance: int
    updated_at: float


@dataclass(slots=True, frozen=True)
class ConversationRecord:
    """A persisted chat turn."""

    role: str
    content: str
    mood_label: str
    expression: str
    used_llm: bool
    created_at: float


@dataclass(slots=True, frozen=True)
class InteractionStats:
    """Cumulative interaction counts and last-seen timestamp."""

    pet_count: int = 0
    treat_count: int = 0
    tap_count: int = 0
    poke_count: int = 0
    chat_count: int = 0
    last_seen_at: float = 0.0


class MemoryStore:
    """Thread-safe SQLite store for Miko's mood, conversations, user facts, and stats."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS mood_snapshot (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    affection REAL NOT NULL,
                    energy REAL NOT NULL,
                    playfulness REAL NOT NULL,
                    curiosity REAL NOT NULL,
                    annoyance REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    mood_label TEXT NOT NULL DEFAULT '',
                    expression TEXT NOT NULL DEFAULT 'neutral',
                    used_llm INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fact_key TEXT NOT NULL UNIQUE,
                    fact_text TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'note',
                    importance INTEGER NOT NULL DEFAULT 3,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS interaction_stats (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    pet_count INTEGER NOT NULL DEFAULT 0,
                    treat_count INTEGER NOT NULL DEFAULT 0,
                    tap_count INTEGER NOT NULL DEFAULT 0,
                    poke_count INTEGER NOT NULL DEFAULT 0,
                    chat_count INTEGER NOT NULL DEFAULT 0,
                    last_seen_at REAL NOT NULL DEFAULT 0
                );
                """
            )
            self._conn.execute(
                """
                INSERT OR IGNORE INTO interaction_stats
                (id, pet_count, treat_count, tap_count, poke_count, chat_count, last_seen_at)
                VALUES (1, 0, 0, 0, 0, 0, ?)
                """,
                (time.time(),),
            )
            self._conn.commit()

    def load_mood_state(self) -> MoodState | None:
        """Load the last persisted MoodState, or None if not saved yet."""
        with self._lock:
            row = self._conn.execute(
                "SELECT affection, energy, playfulness, curiosity, annoyance, updated_at "
                "FROM mood_snapshot WHERE id = 1"
            ).fetchone()
        if row is None:
            return None

        # Gentle real-time recovery when returning after time away
        elapsed_hours = max(0.0, (time.time() - float(row["updated_at"])) / 3600.0)
        energy = float(row["energy"]) + min(0.4, elapsed_hours * 0.15)
        annoyance = max(0.0, float(row["annoyance"]) - min(1.0, elapsed_hours * 0.5))

        state = MoodState(
            affection=float(row["affection"]),
            energy=energy,
            playfulness=float(row["playfulness"]),
            curiosity=float(row["curiosity"]),
            annoyance=annoyance,
        )
        state.clamp_all()
        return state

    def save_mood_state(self, state: MoodState) -> None:
        """Persist Miko's current MoodState snapshot."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO mood_snapshot
                (id, affection, energy, playfulness, curiosity, annoyance, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    affection = excluded.affection,
                    energy = excluded.energy,
                    playfulness = excluded.playfulness,
                    curiosity = excluded.curiosity,
                    annoyance = excluded.annoyance,
                    updated_at = excluded.updated_at
                """,
                (
                    state.affection,
                    state.energy,
                    state.playfulness,
                    state.curiosity,
                    state.annoyance,
                    time.time(),
                ),
            )
            self._conn.commit()

    def append_conversation(
        self,
        role: str,
        content: str,
        mood_label: str = "",
        expression: str = "neutral",
        used_llm: bool = False,
    ) -> None:
        """Save a user or assistant conversation turn."""
        cleaned = content.strip()
        if not cleaned:
            return
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO conversations (role, content, mood_label, expression, used_llm, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (role, cleaned, mood_label, expression, int(bool(used_llm)), time.time()),
            )
            self._conn.commit()

    def recent_conversations(self, limit: int = 12) -> list[ConversationRecord]:
        """Return the most recent conversation turns in chronological order."""
        limit = max(1, int(limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT role, content, mood_label, expression, used_llm, created_at
                FROM conversations
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        records = [
            ConversationRecord(
                role=str(r["role"]),
                content=str(r["content"]),
                mood_label=str(r["mood_label"]),
                expression=str(r["expression"]),
                used_llm=bool(r["used_llm"]),
                created_at=float(r["created_at"]),
            )
            for r in reversed(rows)
        ]
        return records

    def clear_conversations(self) -> None:
        """Delete stored conversation history while preserving remembered facts."""
        with self._lock:
            self._conn.execute("DELETE FROM conversations")
            self._conn.commit()

    def remember_fact(
        self,
        key: str,
        fact_text: str,
        category: str = "note",
        importance: int = 3,
    ) -> MemoryEntry:
        """Insert or update a remembered fact keyed by `key`."""
        norm_key = re.sub(r"[^a-z0-9_]+", "_", key.strip().lower()).strip("_")
        if not norm_key:
            digest = hashlib.sha1(fact_text.encode("utf-8")).hexdigest()[:10]
            norm_key = f"fact_{digest}"
        cleaned_text = re.sub(r"\s+", " ", fact_text).strip()
        importance = max(1, min(5, int(importance)))
        now = time.time()

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO facts (fact_key, fact_text, category, importance, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(fact_key) DO UPDATE SET
                    fact_text = excluded.fact_text,
                    category = excluded.category,
                    importance = MAX(facts.importance, excluded.importance),
                    updated_at = excluded.updated_at
                """,
                (norm_key, cleaned_text, category, importance, now, now),
            )
            self._conn.commit()
        return MemoryEntry(
            key=norm_key,
            fact_text=cleaned_text,
            category=category,
            importance=importance,
            updated_at=now,
        )

    def get_fact(self, key: str) -> MemoryEntry | None:
        """Fetch a single remembered fact by exact key."""
        norm_key = re.sub(r"[^a-z0-9_]+", "_", key.strip().lower()).strip("_")
        with self._lock:
            row = self._conn.execute(
                "SELECT fact_key, fact_text, category, importance, updated_at "
                "FROM facts WHERE fact_key = ?",
                (norm_key,),
            ).fetchone()
        if row is None:
            return None
        return MemoryEntry(
            key=str(row["fact_key"]),
            fact_text=str(row["fact_text"]),
            category=str(row["category"]),
            importance=int(row["importance"]),
            updated_at=float(row["updated_at"]),
        )

    def list_facts(self, limit: int = 50) -> list[MemoryEntry]:
        """Return remembered facts ordered by importance and recency."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT fact_key, fact_text, category, importance, updated_at
                FROM facts
                ORDER BY importance DESC, updated_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            MemoryEntry(
                key=str(r["fact_key"]),
                fact_text=str(r["fact_text"]),
                category=str(r["category"]),
                importance=int(r["importance"]),
                updated_at=float(r["updated_at"]),
            )
            for r in rows
        ]

    def fact_count(self) -> int:
        """Return total number of stored user facts."""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM facts").fetchone()
        return int(row["cnt"]) if row is not None else 0

    def search_relevant_facts(self, query_text: str, limit: int = 5) -> list[MemoryEntry]:
        """Score stored facts by keyword overlap with query_text plus importance."""
        all_facts = self.list_facts(limit=100)
        if not all_facts:
            return []

        query_tokens = {
            tok
            for tok in re.findall(r"[a-z0-9]{3,}", query_text.lower())
            if tok not in {"the", "and", "for", "with", "you", "are", "what", "that", "this", "miko"}
        }

        def _score(entry: MemoryEntry) -> tuple[int, int, float]:
            if entry.category == "identity":
                identity_bonus = 2
            else:
                identity_bonus = 0
            fact_tokens = set(re.findall(r"[a-z0-9]{3,}", entry.fact_text.lower()))
            overlap = len(query_tokens & fact_tokens)
            return (overlap + identity_bonus, entry.importance, entry.updated_at)

        ranked = sorted(all_facts, key=_score, reverse=True)
        return ranked[: max(1, int(limit))]

    def forget_fact(self, key: str) -> bool:
        """Delete a remembered fact by key; returns True if deleted."""
        norm_key = re.sub(r"[^a-z0-9_]+", "_", key.strip().lower()).strip("_")
        with self._lock:
            cur = self._conn.execute("DELETE FROM facts WHERE fact_key = ?", (norm_key,))
            self._conn.commit()
            return cur.rowcount > 0

    def clear_all_memories(self) -> None:
        """Erase all stored facts and conversation history."""
        with self._lock:
            self._conn.execute("DELETE FROM facts")
            self._conn.execute("DELETE FROM conversations")
            self._conn.commit()

    def record_interaction(self, kind: str) -> None:
        """Increment an interaction counter and refresh last_seen_at."""
        column_map = {
            "pet": "pet_count",
            "treat": "treat_count",
            "tap": "tap_count",
            "rapid_poke": "poke_count",
            "chat": "chat_count",
        }
        col = column_map.get(kind)
        now = time.time()
        with self._lock:
            if col is not None:
                self._conn.execute(
                    f"UPDATE interaction_stats SET {col} = {col} + 1, last_seen_at = ? WHERE id = 1",
                    (now,),
                )
            else:
                self._conn.execute(
                    "UPDATE interaction_stats SET last_seen_at = ? WHERE id = 1",
                    (now,),
                )
            self._conn.commit()

    def get_stats(self) -> InteractionStats:
        """Return cumulative interaction counters."""
        with self._lock:
            row = self._conn.execute(
                "SELECT pet_count, treat_count, tap_count, poke_count, chat_count, last_seen_at "
                "FROM interaction_stats WHERE id = 1"
            ).fetchone()
        if row is None:
            return InteractionStats()
        return InteractionStats(
            pet_count=int(row["pet_count"]),
            treat_count=int(row["treat_count"]),
            tap_count=int(row["tap_count"]),
            poke_count=int(row["poke_count"]),
            chat_count=int(row["chat_count"]),
            last_seen_at=float(row["last_seen_at"]),
        )

    def close(self) -> None:
        """Close the SQLite connection cleanly."""
        with self._lock:
            self._conn.close()
