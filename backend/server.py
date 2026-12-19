"""FastAPI server and WebSocket hub for Mentor."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.agent import MentorAgent
from backend.config import settings
from backend.db import Database
from backend.env_manager import open_in_vscode, setup_workspace, write_step_files
from backend.evaluator import WorkspaceWatcher, run_verification
from backend.models import (
    ChatRequest,
    EvaluationFeedback,
    QuizAnswerRequest,
    StartTrackRequest,
)


class AutoEvalToggle(BaseModel):
    enabled: bool


class ConnectionManager:
    """Manages active WebSocket clients per learning track."""

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = {}

    async def connect(self, track_id: int, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.setdefault(track_id, set()).add(ws)

    def disconnect(self, track_id: int, ws: WebSocket) -> None:
        conns = self._connections.get(track_id)
        if conns:
            conns.discard(ws)

    async def broadcast(self, track_id: int, payload: dict[str, Any]) -> None:
        conns = list(self._connections.get(track_id, set()))
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                self.disconnect(track_id, ws)


class AppState:
    """Holds shared backend services (injectable for testing)."""

    def __init__(
        self,
        db: Database | None = None,
        agent: MentorAgent | None = None,
        workspaces_dir: Path | None = None,
    ) -> None:
        self.db = db or Database(settings.db_path)
        self.agent = agent or MentorAgent()
        self.workspaces_dir = workspaces_dir or settings.workspaces_path
        self.watcher = WorkspaceWatcher()
        self.ws_manager = ConnectionManager()
        self.auto_eval_enabled: dict[int, bool] = {}
        self.loop: asyncio.AbstractEventLoop | None = None


def create_app(state: AppState | None = None) -> FastAPI:
    app_state = state or AppState()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        app_state.loop = asyncio.get_running_loop()
        yield
        app_state.watcher.stop()

    app = FastAPI(title="Mentor Backend", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.mentor = app_state

    def _read_target_code(workspace: Path, target_file: str) -> str:
        path = workspace / target_file
        if path.exists():
            return path.read_text(encoding="utf-8", errors="replace")
        return ""

    def _evaluate_track_sync(track_id: int) -> dict[str, Any]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        if track["status"] == "completed":
            return {
                "passed": True,
                "completed": True,
                "test_output": "All steps already completed!",
                "feedback": EvaluationFeedback(
                    passed=True,
                    summary="You have already completed all steps in this track.",
                    next_tip="Start a new topic whenever you are ready!",
                ).model_dump(),
                "track": track,
            }

        step_idx = track["current_step"]
        step = app_state.db.get_step(track_id, step_idx)
        if not step:
            raise HTTPException(status_code=404, detail="Active step not found")

        workspace = Path(track["workspace_path"])
        run_res = run_verification(workspace, step.verify_command)
        user_code = _read_target_code(workspace, step.target_file)

        try:
            feedback = app_state.agent.review_submission(
                step=step,
                user_code=user_code,
                test_output=run_res.combined_output,
                passed=run_res.passed,
            )
        except Exception:  # noqa: BLE001
            feedback = EvaluationFeedback(
                passed=run_res.passed,
                summary=(
                    "All checks passed! Great job."
                    if run_res.passed
                    else "Checks failed. Review the test output below and try again."
                ),
                next_tip="",
            )

        advance_info = {"completed": False, "next_step": step_idx}
        if run_res.passed:
            advance_info = app_state.db.advance_step(track_id, step_idx)
            if not advance_info["completed"]:
                next_step = app_state.db.get_step(track_id, advance_info["next_step"])
                if next_step:
                    write_step_files(workspace, next_step)
                    open_in_vscode(workspace, next_step.target_file)
                    if app_state.auto_eval_enabled.get(track_id, True):
                        _start_watcher(track_id, workspace, next_step.target_file)
            else:
                app_state.watcher.stop()

        updated_track = app_state.db.get_track(track_id)
        return {
            "passed": run_res.passed,
            "completed": advance_info["completed"],
            "test_output": run_res.combined_output,
            "feedback": feedback.model_dump(),
            "track": updated_track,
        }

    def _start_watcher(track_id: int, workspace: Path, target_file: str) -> None:
        def on_save() -> None:
            loop = app_state.loop
            if not loop or loop.is_closed():
                return

            async def _run_and_notify() -> None:
                await app_state.ws_manager.broadcast(
                    track_id, {"type": "eval_started", "source": "file_save"}
                )
                try:
                    result = await asyncio.to_thread(_evaluate_track_sync, track_id)
                    await app_state.ws_manager.broadcast(
                        track_id, {"type": "eval_result", "source": "file_save", **result}
                    )
                except Exception as exc:  # noqa: BLE001
                    await app_state.ws_manager.broadcast(
                        track_id, {"type": "eval_error", "detail": str(exc)}
                    )

            asyncio.run_coroutine_threadsafe(_run_and_notify(), loop)

        app_state.watcher.watch(workspace, target_file, on_save)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/tracks")
    def list_tracks() -> list[dict[str, Any]]:
        return app_state.db.list_tracks()

    @app.post("/tracks")
    def start_track(req: StartTrackRequest) -> dict[str, Any]:
        try:
            curriculum = app_state.agent.generate_curriculum(req.topic, req.level)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Curriculum generation failed: {exc}") from exc

        workspace = setup_workspace(curriculum, app_state.workspaces_dir)
        track_id = app_state.db.create_track(curriculum, workspace)
        app_state.auto_eval_enabled[track_id] = True

        first_target = curriculum.steps[0].target_file
        _start_watcher(track_id, workspace, first_target)
        vscode_opened = open_in_vscode(workspace, first_target)

        track = app_state.db.get_track(track_id)
        return {"track": track, "vscode_opened": vscode_opened}

    @app.get("/tracks/{track_id}")
    def get_track(track_id: int) -> dict[str, Any]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        return track

    @app.delete("/tracks/{track_id}")
    def delete_track(track_id: int) -> dict[str, bool]:
        app_state.watcher.stop()
        deleted = app_state.db.delete_track(track_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Track not found")
        return {"deleted": True}

    @app.post("/tracks/{track_id}/resume")
    def resume_track(track_id: int) -> dict[str, Any]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")

        workspace = Path(track["workspace_path"])
        step = app_state.db.get_step(track_id, track["current_step"])
        vscode_opened = False
        if step:
            write_step_files(workspace, step)
            if track["status"] != "completed" and app_state.auto_eval_enabled.get(track_id, True):
                _start_watcher(track_id, workspace, step.target_file)
            vscode_opened = open_in_vscode(workspace, step.target_file)

        return {"track": track, "vscode_opened": vscode_opened}

    @app.post("/tracks/{track_id}/open-vscode")
    def reopen_vscode(track_id: int) -> dict[str, bool]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        step = app_state.db.get_step(track_id, track["current_step"])
        opened = open_in_vscode(
            Path(track["workspace_path"]),
            step.target_file if step else None,
        )
        return {"vscode_opened": opened}

    @app.post("/tracks/{track_id}/quiz")
    def submit_quiz(track_id: int, req: QuizAnswerRequest) -> dict[str, Any]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        step_idx = track["current_step"]
        step = app_state.db.get_step(track_id, step_idx)
        if not step:
            raise HTTPException(status_code=404, detail="Active step not found")

        correct = req.selected_index == step.quiz.correct_index
        if correct:
            app_state.db.mark_quiz_answered(track_id, step_idx)

        return {
            "correct": correct,
            "correct_index": step.quiz.correct_index,
            "explanation": step.quiz.explanation,
        }

    @app.post("/tracks/{track_id}/evaluate")
    def evaluate_track(track_id: int) -> dict[str, Any]:
        return _evaluate_track_sync(track_id)

    @app.post("/tracks/{track_id}/auto-eval")
    def set_auto_eval(track_id: int, req: AutoEvalToggle) -> dict[str, bool]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        app_state.auto_eval_enabled[track_id] = req.enabled
        if req.enabled and track["status"] != "completed":
            step = app_state.db.get_step(track_id, track["current_step"])
            if step:
                _start_watcher(track_id, Path(track["workspace_path"]), step.target_file)
        else:
            app_state.watcher.stop()
        return {"enabled": req.enabled}

    @app.post("/tracks/{track_id}/chat")
    def chat_with_mentor(track_id: int, req: ChatRequest) -> dict[str, Any]:
        track = app_state.db.get_track(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        step_idx = track["current_step"]
        step = app_state.db.get_step(track_id, step_idx)
        if not step:
            raise HTTPException(status_code=404, detail="Active step not found")

        app_state.db.add_message(track_id, step_idx, "user", req.message)

        if req.is_hint and step.hints:
            # Pick next unseen hint or ask LLM if hints exhausted
            mentor_msgs = [
                m for m in track["messages"]
                if m["step_index"] == step_idx and m["role"] == "mentor"
            ]
            hint_idx = min(len(mentor_msgs), len(step.hints) - 1)
            reply = f"Hint: {step.hints[hint_idx]}"
        else:
            user_code = _read_target_code(Path(track["workspace_path"]), step.target_file)
            try:
                reply = app_state.agent.answer_question(
                    topic=track["topic"],
                    step=step,
                    question=req.message,
                    user_code=user_code,
                )
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc

        app_state.db.add_message(track_id, step_idx, "mentor", reply)
        return {"reply": reply}

    @app.websocket("/ws/{track_id}")
    async def track_ws(ws: WebSocket, track_id: int) -> None:
        await app_state.ws_manager.connect(track_id, ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            app_state.ws_manager.disconnect(track_id, ws)

    return app


app = create_app()
