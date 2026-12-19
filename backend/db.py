"""SQLite persistence for Mentor learning tracks, steps, quizzes, and chat history."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.models import Curriculum, TaskStep


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    """Lightweight SQLite store for learning tracks and step progress."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    runtime TEXT NOT NULL,
                    workspace_path TEXT NOT NULL,
                    current_step INTEGER NOT NULL DEFAULT 0,
                    total_steps INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                    step_index INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    concept_markdown TEXT NOT NULL,
                    quiz_json TEXT NOT NULL,
                    quiz_answered INTEGER NOT NULL DEFAULT 0,
                    task_instructions TEXT NOT NULL,
                    target_file TEXT NOT NULL,
                    starter_code TEXT NOT NULL,
                    test_file TEXT NOT NULL,
                    test_code TEXT NOT NULL,
                    verify_command TEXT NOT NULL,
                    hints_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'locked',
                    UNIQUE(track_id, step_index)
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                    step_index INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_track(self, curriculum: Curriculum, workspace_path: Path) -> int:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tracks (
                    topic, slug, runtime, workspace_path,
                    current_step, total_steps, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, ?, 'active', ?, ?)
                """,
                (
                    curriculum.topic,
                    curriculum.slug,
                    curriculum.runtime,
                    str(workspace_path),
                    len(curriculum.steps),
                    now,
                    now,
                ),
            )
            track_id = int(cur.lastrowid)
            for idx, step in enumerate(curriculum.steps):
                step_status = "active" if idx == 0 else "locked"
                conn.execute(
                    """
                    INSERT INTO steps (
                        track_id, step_index, title, concept_markdown, quiz_json,
                        quiz_answered, task_instructions, target_file, starter_code,
                        test_file, test_code, verify_command, hints_json, status
                    ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        track_id,
                        step.step_index,
                        step.title,
                        step.concept_markdown,
                        step.quiz.model_dump_json(),
                        step.task_instructions,
                        step.target_file,
                        step.starter_code,
                        step.test_file,
                        step.test_code,
                        step.verify_command,
                        json.dumps(step.hints),
                        step_status,
                    ),
                )
            return track_id

    def list_tracks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracks ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_track(self, track_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            track = conn.execute(
                "SELECT * FROM tracks WHERE id = ?", (track_id,)
            ).fetchone()
            if not track:
                return None
            steps_rows = conn.execute(
                "SELECT * FROM steps WHERE track_id = ? ORDER BY step_index ASC",
                (track_id,),
            ).fetchall()
            messages_rows = conn.execute(
                "SELECT * FROM messages WHERE track_id = ? ORDER BY id ASC",
                (track_id,),
            ).fetchall()

        steps = []
        for row in steps_rows:
            item = dict(row)
            item["quiz"] = json.loads(item.pop("quiz_json"))
            item["hints"] = json.loads(item.pop("hints_json"))
            item["quiz_answered"] = bool(item["quiz_answered"])
            steps.append(item)

        result = dict(track)
        result["steps"] = steps
        result["messages"] = [dict(m) for m in messages_rows]
        return result

    def get_step(self, track_id: int, step_index: int) -> TaskStep | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM steps WHERE track_id = ? AND step_index = ?",
                (track_id, step_index),
            ).fetchone()
        if not row:
            return None
        return TaskStep(
            step_index=row["step_index"],
            title=row["title"],
            concept_markdown=row["concept_markdown"],
            quiz=json.loads(row["quiz_json"]),
            task_instructions=row["task_instructions"],
            target_file=row["target_file"],
            starter_code=row["starter_code"],
            test_file=row["test_file"],
            test_code=row["test_code"],
            verify_command=row["verify_command"],
            hints=json.loads(row["hints_json"]),
        )

    def mark_quiz_answered(self, track_id: int, step_index: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE steps SET quiz_answered = 1 WHERE track_id = ? AND step_index = ?",
                (track_id, step_index),
            )
            conn.execute(
                "UPDATE tracks SET updated_at = ? WHERE id = ?",
                (_now_iso(), track_id),
            )

    def advance_step(self, track_id: int, completed_step_index: int) -> dict[str, Any]:
        """Mark current step passed and unlock next step (or complete track)."""
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE steps SET status = 'passed' WHERE track_id = ? AND step_index = ?",
                (track_id, completed_step_index),
            )
            next_index = completed_step_index + 1
            next_row = conn.execute(
                "SELECT id FROM steps WHERE track_id = ? AND step_index = ?",
                (track_id, next_index),
            ).fetchone()

            if next_row:
                conn.execute(
                    "UPDATE steps SET status = 'active' WHERE track_id = ? AND step_index = ?",
                    (track_id, next_index),
                )
                conn.execute(
                    "UPDATE tracks SET current_step = ?, updated_at = ? WHERE id = ?",
                    (next_index, now, track_id),
                )
                return {"completed": False, "next_step": next_index}

            conn.execute(
                "UPDATE tracks SET status = 'completed', updated_at = ? WHERE id = ?",
                (now, track_id),
            )
            return {"completed": True, "next_step": completed_step_index}

    def add_message(self, track_id: int, step_index: int, role: str, content: str) -> None:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (track_id, step_index, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (track_id, step_index, role, content, now),
            )
            conn.execute(
                "UPDATE tracks SET updated_at = ? WHERE id = ?",
                (now, track_id),
            )

    def delete_track(self, track_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            return cur.rowcount > 0
