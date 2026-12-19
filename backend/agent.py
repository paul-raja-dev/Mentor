"""AI Tutor & Curriculum Generator powered by Google Gemini."""

from __future__ import annotations

import re

from google import genai
from google.genai import types

from backend.config import settings
from backend.models import Curriculum, EvaluationFeedback, TaskStep


class MentorAgent:
    """Handles curriculum generation, code review, hints, and Q&A."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.gemini_model
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self.api_key or self.api_key == "your_gemini_api_key_here":
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your key."
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def generate_curriculum(self, topic: str, level: str = "beginner") -> Curriculum:
        """Generate a 4-5 step hands-on curriculum with quizzes and runnable tests."""
        client = self._get_client()
        prompt = f"""
You are Mentor, a personal AI coding tutor.
Design a hands-on, step-by-step learning curriculum for:
- Topic: {topic}
- Skill level: {level}

Rules:
1. Create 4 to 5 progressive steps (step_index 0, 1, 2, ...).
2. Choose runtime: "python" (preferred for Python/AI/data/general), "node" (for JS/TS/web), or "shell".
3. For "python" runtime, verify_command MUST use `uv run pytest <test_file>`. Include `"pytest"` in dependencies if needed (or standard pytest).
4. For "node" runtime, verify_command MUST use `node --test <test_file>`.
5. Each step must have:
   - Short, clear `concept_markdown` with a concise code example.
   - A `quiz` with 4 clickable options, `correct_index` (0-3), and a 1-sentence `explanation`.
   - Practical `task_instructions` telling the learner what to implement in `target_file`.
   - Clean `starter_code` with `# TODO` (or `// TODO`) markers.
   - Self-contained `test_file` and `test_code` that imports from `target_file` and tests the task thoroughly.
   - 2-3 progressive `hints` that guide without giving away the full answer.
6. Ensure `slug` is lowercase kebab-case (e.g., "python-decorators").
"""
        response = client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=Curriculum,
                temperature=0.4,
            ),
        )
        curriculum = Curriculum.model_validate_json(response.text)
        # Normalize slug safely
        curriculum.slug = re.sub(r"[^a-z0-9-]+", "-", curriculum.slug.lower()).strip("-") or "lesson"
        return curriculum

    def review_submission(
        self,
        step: TaskStep,
        user_code: str,
        test_output: str,
        passed: bool,
    ) -> EvaluationFeedback:
        """Provide encouraging, specific feedback based on test results and learner code."""
        client = self._get_client()
        status_label = "PASSED" if passed else "FAILED"
        prompt = f"""
You are Mentor, a friendly and concise coding tutor.
The learner just ran verification for Step "{step.title}" and it {status_label}.

Task instructions:
{step.task_instructions}

Learner's code ({step.target_file}):
```
{user_code[:6000]}
```

Test output:
```
{test_output[:3000]}
```

Respond with:
- `passed`: {str(passed).lower()}
- `summary`: 1-3 crisp sentences. If PASSED, congratulate briefly and highlight what they did well. If FAILED, pinpoint the exact issue shown by the test output without writing the full solution for them.
- `next_tip`: A short 1-sentence nudge or takeaway.
"""
        response = client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=EvaluationFeedback,
                temperature=0.3,
            ),
        )
        return EvaluationFeedback.model_validate_json(response.text)

    def answer_question(
        self,
        topic: str,
        step: TaskStep,
        question: str,
        user_code: str,
    ) -> str:
        """Answer a learner's question using their current step and VS Code file as context."""
        client = self._get_client()
        prompt = f"""
You are Mentor, a concise, encouraging personal AI coding tutor.
Topic: {topic}
Current Step: {step.title}

Concept:
{step.concept_markdown}

Task:
{step.task_instructions}

Learner's current code in {step.target_file}:
```
{user_code[:6000]}
```

Learner's question:
{question}

Give a clear, short answer (under 150 words). Guide them toward the solution rather than dumping the complete answer unless they explicitly ask for it.
"""
        response = client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.4),
        )
        return (response.text or "").strip()
