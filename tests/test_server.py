"""End-to-end FastAPI tests with mocked LLM and VS Code."""

import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.db import Database
from backend.models import Curriculum, EvaluationFeedback, QuizQuestion, TaskStep
from backend.server import AppState, create_app


class FakeAgent:
    """Deterministic in-memory agent for API testing."""

    def generate_curriculum(self, topic: str, level: str = "beginner") -> Curriculum:
        return Curriculum(
            topic=topic,
            slug="add-numbers",
            runtime="shell",
            dependencies=[],
            steps=[
                TaskStep(
                    step_index=0,
                    title="Implement add()",
                    concept_markdown="Return `a + b`.",
                    quiz=QuizQuestion(
                        question="What does `+` do on ints?",
                        options=["Subtracts", "Adds"],
                        correct_index=1,
                        explanation="`+` adds two integers.",
                    ),
                    task_instructions="Implement `add(a, b)` in `math_utils.py`.",
                    target_file="math_utils.py",
                    starter_code="def add(a: int, b: int) -> int:\n    return 0\n",
                    test_file="test_step_0.py",
                    test_code="from math_utils import add\nassert add(2, 3) == 5\n",
                    verify_command=f'"{sys.executable}" test_step_0.py',
                    hints=["Return a + b."],
                )
            ],
        )

    def review_submission(
        self,
        step: TaskStep,
        user_code: str,
        test_output: str,
        passed: bool,
    ) -> EvaluationFeedback:
        return EvaluationFeedback(
            passed=passed,
            summary="Nice work!" if passed else "Not returning a + b yet.",
            next_tip="Keep going!",
        )

    def answer_question(self, topic: str, step: TaskStep, question: str, user_code: str) -> str:
        return "Try using the + operator."


def test_end_to_end_track_quiz_and_eval(tmp_path: Path) -> None:
    state = AppState(
        db=Database(tmp_path / "mentor.db"),
        agent=FakeAgent(),  # type: ignore[arg-type]
        workspaces_dir=tmp_path / "workspaces",
    )
    app = create_app(state)

    with patch("backend.server.open_in_vscode", return_value=True), TestClient(app) as client:
        # 1. Start track
        start_res = client.post("/tracks", json={"topic": "Python Math", "level": "beginner"})
        assert start_res.status_code == 200
        track = start_res.json()["track"]
        track_id = track["id"]
        ws = Path(track["workspace_path"])

        # 2. Quiz: wrong then right
        wrong_quiz = client.post(f"/tracks/{track_id}/quiz", json={"selected_index": 0})
        assert wrong_quiz.status_code == 200
        assert wrong_quiz.json()["correct"] is False

        right_quiz = client.post(f"/tracks/{track_id}/quiz", json={"selected_index": 1})
        assert right_quiz.status_code == 200
        assert right_quiz.json()["correct"] is True

        # 3. Hint
        hint_res = client.post(
            f"/tracks/{track_id}/chat",
            json={"message": "Need a hint", "is_hint": True},
        )
        assert hint_res.status_code == 200
        assert "Return a + b." in hint_res.json()["reply"]

        # 4. Evaluate failing starter code
        fail_res = client.post(f"/tracks/{track_id}/evaluate")
        assert fail_res.status_code == 200
        assert fail_res.json()["passed"] is False

        # 5. Fix code and evaluate passing
        (ws / "math_utils.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8",
        )
        pass_res = client.post(f"/tracks/{track_id}/evaluate")
        assert pass_res.status_code == 200
        assert pass_res.json()["passed"] is True
        assert pass_res.json()["completed"] is True
