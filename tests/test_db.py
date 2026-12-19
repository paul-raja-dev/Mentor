"""Tests for SQLite Database persistence."""

from pathlib import Path

from backend.db import Database
from backend.models import Curriculum, QuizQuestion, TaskStep


def _sample_curriculum() -> Curriculum:
    return Curriculum(
        topic="Python Functions",
        slug="python-functions",
        runtime="python",
        dependencies=[],
        steps=[
            TaskStep(
                step_index=0,
                title="Write a Greeter",
                concept_markdown="Use `def greet(name):` to define a function.",
                quiz=QuizQuestion(
                    question="Which keyword defines a function in Python?",
                    options=["func", "def", "fn", "lambda"],
                    correct_index=1,
                    explanation="`def` defines a named function in Python.",
                ),
                task_instructions="Implement `greet(name)`.",
                target_file="greeter.py",
                starter_code="def greet(name: str) -> str:\n    return ''\n",
                test_file="test_step_0.py",
                test_code="from greeter import greet\ndef test_greet(): assert greet('Ada') == 'Hello, Ada!'\n",
                verify_command="pytest test_step_0.py",
                hints=["Use an f-string."],
            ),
            TaskStep(
                step_index=1,
                title="Default Arguments",
                concept_markdown="Parameters can have default values.",
                quiz=QuizQuestion(
                    question="Where do default parameters go?",
                    options=["Before required ones", "After required ones"],
                    correct_index=1,
                    explanation="Parameters with defaults must follow required parameters.",
                ),
                task_instructions="Add a default name.",
                target_file="greeter.py",
                starter_code="def greet(name: str = 'world') -> str:\n    return f'Hello, {name}!'\n",
                test_file="test_step_1.py",
                test_code="from greeter import greet\ndef test_default(): assert greet() == 'Hello, world!'\n",
                verify_command="pytest test_step_1.py",
                hints=["Set `name: str = 'world'`."],
            ),
        ],
    )


def test_track_lifecycle(tmp_path: Path) -> None:
    db = Database(tmp_path / "mentor.db")
    curriculum = _sample_curriculum()
    track_id = db.create_track(curriculum, tmp_path / "ws")

    tracks = db.list_tracks()
    assert len(tracks) == 1
    assert tracks[0]["topic"] == "Python Functions"
    assert tracks[0]["current_step"] == 0

    db.mark_quiz_answered(track_id, 0)
    track = db.get_track(track_id)
    assert track is not None
    assert track["steps"][0]["quiz_answered"] is True
    assert track["steps"][0]["status"] == "active"
    assert track["steps"][1]["status"] == "locked"

    res1 = db.advance_step(track_id, 0)
    assert res1 == {"completed": False, "next_step": 1}

    res2 = db.advance_step(track_id, 1)
    assert res2 == {"completed": True, "next_step": 1}

    completed_track = db.get_track(track_id)
    assert completed_track is not None
    assert completed_track["status"] == "completed"
