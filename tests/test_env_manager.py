"""Tests for workspace scaffolding and VS Code launching."""

from pathlib import Path
from unittest.mock import patch

import pytest

from backend.env_manager import open_in_vscode, setup_workspace, write_step_files
from backend.models import Curriculum, QuizQuestion, TaskStep


def _shell_curriculum() -> Curriculum:
    return Curriculum(
        topic="Shell Basics",
        slug="shell-basics",
        runtime="shell",
        dependencies=[],
        steps=[
            TaskStep(
                step_index=0,
                title="Hello File",
                concept_markdown="Write a file.",
                quiz=QuizQuestion(
                    question="Which command prints text?",
                    options=["echo", "cd"],
                    correct_index=0,
                    explanation="`echo` prints text to stdout.",
                ),
                task_instructions="Create hello.txt",
                target_file="hello.py",
                starter_code="VALUE = 1\n",
                test_file="test_hello.py",
                test_code="from hello import VALUE\nassert VALUE == 1\n",
                verify_command="python3 test_hello.py",
                hints=[],
            )
        ],
    )


def test_setup_workspace_and_path_guard(tmp_path: Path) -> None:
    curriculum = _shell_curriculum()
    ws = setup_workspace(curriculum, tmp_path)
    assert ws.exists()
    assert (ws / "README.md").exists()
    assert (ws / "hello.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    assert (ws / "test_hello.py").exists()

    bad_step = curriculum.steps[0].model_copy(update={"target_file": "../escape.py"})
    with pytest.raises(ValueError):
        write_step_files(ws, bad_step)


def test_open_in_vscode_invokes_code(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("print('hi')\n", encoding="utf-8")

    with patch("backend.env_manager.shutil.which", return_value="/usr/bin/code"), patch(
        "backend.env_manager.subprocess.Popen"
    ) as mock_popen:
        opened = open_in_vscode(tmp_path, "app.py")
        assert opened is True
        assert mock_popen.call_count == 2
