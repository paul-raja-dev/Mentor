"""Pydantic models for curriculum generation, quizzes, evaluation, and API payloads."""

from typing import Literal

from pydantic import BaseModel, Field


class QuizQuestion(BaseModel):
    """Single multiple-choice concept check with clickable options."""

    question: str
    options: list[str] = Field(min_length=2, max_length=5)
    correct_index: int = Field(ge=0)
    explanation: str


class TaskStep(BaseModel):
    """One progressive learning step combining concept, quiz, and coding task."""

    step_index: int = Field(ge=0)
    title: str
    concept_markdown: str
    quiz: QuizQuestion
    task_instructions: str
    target_file: str
    starter_code: str
    test_file: str
    test_code: str
    verify_command: str
    hints: list[str] = Field(default_factory=list)


class Curriculum(BaseModel):
    """Complete structured syllabus generated for a learning topic."""

    topic: str
    slug: str
    runtime: Literal["python", "node", "shell"]
    dependencies: list[str] = Field(default_factory=list)
    steps: list[TaskStep] = Field(min_length=1)


class EvaluationFeedback(BaseModel):
    """AI-synthesized feedback after running step verification."""

    passed: bool
    summary: str
    next_tip: str = ""


class StartTrackRequest(BaseModel):
    """Request payload to start a new learning track."""

    topic: str = Field(min_length=1, max_length=200)
    level: Literal["beginner", "intermediate", "advanced"] = "beginner"


class QuizAnswerRequest(BaseModel):
    """Request payload when learner clicks a quiz option."""

    selected_index: int = Field(ge=0)


class ChatRequest(BaseModel):
    """Request payload for asking Mentor a question or requesting a hint."""

    message: str = Field(min_length=1, max_length=2000)
    is_hint: bool = False
