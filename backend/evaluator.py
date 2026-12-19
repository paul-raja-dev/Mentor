"""Automated step verification runner and Ctrl+S file-save watcher."""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer


@dataclass
class EvalRunResult:
    """Result of executing a step's verification command."""

    passed: bool
    returncode: int
    stdout: str
    stderr: str

    @property
    def combined_output(self) -> str:
        parts = [p for p in (self.stdout.strip(), self.stderr.strip()) if p]
        return "\n".join(parts)


def run_verification(workspace: Path, command: str, timeout: int = 30) -> EvalRunResult:
    """Run the verification command inside the learner's workspace."""
    try:
        proc = subprocess.run(
            command,
            cwd=workspace,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return EvalRunResult(
            passed=proc.returncode == 0,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
    except subprocess.TimeoutExpired as exc:
        return EvalRunResult(
            passed=False,
            returncode=124,
            stdout=exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            stderr=f"Verification timed out after {timeout}s.",
        )


class _DebouncedSaveHandler(FileSystemEventHandler):
    """Triggers callback after a short debounce when target_file is saved."""

    def __init__(
        self,
        target_path: Path,
        on_save: Callable[[], None],
        debounce_seconds: float = 1.2,
    ) -> None:
        self.target_path = target_path.resolve()
        self.on_save = on_save
        self.debounce_seconds = debounce_seconds
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._last_trigger = 0.0

    def _matches(self, event: FileSystemEvent) -> bool:
        if event.is_directory:
            return False
        src = Path(event.src_path).resolve()
        dest = Path(getattr(event, "dest_path", "")).resolve() if getattr(event, "dest_path", None) else None
        return src == self.target_path or dest == self.target_path

    def _schedule(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_seconds, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self) -> None:
        now = time.monotonic()
        if now - self._last_trigger < 0.8:
            return
        self._last_trigger = now
        self.on_save()

    def on_modified(self, event: FileSystemEvent) -> None:
        if self._matches(event):
            self._schedule()

    def on_created(self, event: FileSystemEvent) -> None:
        if self._matches(event):
            self._schedule()

    def on_moved(self, event: FileSystemEvent) -> None:
        if self._matches(event):
            self._schedule()


class WorkspaceWatcher:
    """Watches a single active task file for Ctrl+S saves."""

    def __init__(self) -> None:
        self._observer: Observer | None = None
        self._lock = threading.Lock()

    def watch(self, workspace: Path, target_file: str, on_save: Callable[[], None]) -> None:
        self.stop()
        target_path = (workspace / target_file).resolve()
        watch_dir = target_path.parent
        watch_dir.mkdir(parents=True, exist_ok=True)

        handler = _DebouncedSaveHandler(target_path=target_path, on_save=on_save)
        observer = Observer()
        observer.schedule(handler, str(watch_dir), recursive=False)
        observer.daemon = True
        observer.start()
        with self._lock:
            self._observer = observer

    def stop(self) -> None:
        with self._lock:
            if self._observer is not None:
                self._observer.stop()
                self._observer.join(timeout=2)
                self._observer = None
