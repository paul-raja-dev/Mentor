"""Tests for step verification runner."""

import sys
from pathlib import Path

from backend.evaluator import run_verification


def test_run_verification_pass_and_fail(tmp_path: Path) -> None:
    script = tmp_path / "check.py"
    script.write_text("import sys; sys.exit(0)", encoding="utf-8")
    res_ok = run_verification(tmp_path, f'"{sys.executable}" check.py')
    assert res_ok.passed is True
    assert res_ok.returncode == 0

    script.write_text("import sys; print('boom'); sys.exit(1)", encoding="utf-8")
    res_fail = run_verification(tmp_path, f'"{sys.executable}" check.py')
    assert res_fail.passed is False
    assert res_fail.returncode == 1
    assert "boom" in res_fail.combined_output
