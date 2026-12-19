const { apiBase, wsBase, minimizeToOrb, restoreFromEval, closeApp, togglePin } = window.mentorAPI;

const state = {
  track: null,
  ws: null,
  pinned: true,
};

const els = {
  viewHome: document.getElementById('view-home'),
  viewLesson: document.getElementById('view-lesson'),
  btnHome: document.getElementById('btn-home'),
  btnPin: document.getElementById('btn-pin'),
  btnOrb: document.getElementById('btn-orb'),
  btnClose: document.getElementById('btn-close'),
  startForm: document.getElementById('start-form'),
  topicInput: document.getElementById('topic-input'),
  levelSelect: document.getElementById('level-select'),
  btnStart: document.getElementById('btn-start'),
  tracksList: document.getElementById('tracks-list'),
  lessonTopic: document.getElementById('lesson-topic'),
  stepper: document.getElementById('stepper'),
  btnVscode: document.getElementById('btn-vscode'),
  stepTitle: document.getElementById('step-title'),
  conceptBody: document.getElementById('concept-body'),
  quizQuestion: document.getElementById('quiz-question'),
  quizOptions: document.getElementById('quiz-options'),
  quizFeedback: document.getElementById('quiz-feedback'),
  targetFileBadge: document.getElementById('target-file-badge'),
  taskInstructions: document.getElementById('task-instructions'),
  btnCheck: document.getElementById('btn-check'),
  btnHint: document.getElementById('btn-hint'),
  toggleAutoEval: document.getElementById('toggle-autoeval'),
  evalCard: document.getElementById('eval-card'),
  evalStatus: document.getElementById('eval-status'),
  evalSummary: document.getElementById('eval-summary'),
  evalTip: document.getElementById('eval-tip'),
  evalOutput: document.getElementById('eval-output'),
  chatMessages: document.getElementById('chat-messages'),
  chatForm: document.getElementById('chat-form'),
  chatInput: document.getElementById('chat-input'),
  toast: document.getElementById('toast'),
};

function showToast(msg) {
  els.toast.textContent = msg;
  els.toast.classList.remove('hidden');
  setTimeout(() => els.toast.classList.add('hidden'), 2800);
}

async function api(path, options = {}) {
  const res = await fetch(`${apiBase}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || 'Request failed');
  }
  return data;
}

function escapeHtml(str) {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function renderMarkdown(md) {
  // Minimal safe markdown renderer for code blocks, inline code, and line breaks
  const parts = md.split(/```([\s\S]*?)```/g);
  return parts
    .map((part, idx) => {
      if (idx % 2 === 1) {
        const lines = part.split('\n');
        const code = lines[0].match(/^[a-zA-Z0-9_-]+$/) ? lines.slice(1).join('\n') : part;
        return `<pre><code>${escapeHtml(code.trim())}</code></pre>`;
      }
      return escapeHtml(part)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\n/g, '<br>');
    })
    .join('');
}

function showView(name) {
  const isLesson = name === 'lesson';
  els.viewHome.classList.toggle('hidden', isLesson);
  els.viewLesson.classList.toggle('hidden', !isLesson);
  els.btnHome.classList.toggle('hidden', !isLesson);
}

async function loadTracks() {
  try {
    const tracks = await api('/tracks');
    if (!tracks.length) {
      els.tracksList.innerHTML = '<p class="muted">No saved tracks yet. Start something new above!</p>';
      return;
    }
    els.tracksList.innerHTML = '';
    tracks.forEach((t) => {
      const item = document.createElement('div');
      item.className = 'track-item';
      const stepLabel = t.status === 'completed'
        ? 'Completed'
        : `Step ${t.current_step + 1} of ${t.total_steps}`;
      item.innerHTML = `
        <div class="track-meta">
          <h3>${escapeHtml(t.topic)}</h3>
          <span>${stepLabel} • ${escapeHtml(t.runtime)}</span>
        </div>
        <div class="track-actions">
          <button class="btn primary small btn-resume">Resume</button>
          <button class="btn ghost small btn-del" title="Delete">✕</button>
        </div>
      `;
      item.querySelector('.btn-resume').addEventListener('click', () => resumeTrack(t.id));
      item.querySelector('.btn-del').addEventListener('click', async () => {
        await api(`/tracks/${t.id}`, { method: 'DELETE' });
        loadTracks();
      });
      els.tracksList.appendChild(item);
    });
  } catch (err) {
    els.tracksList.innerHTML = `<p class="muted">Backend starting... (${escapeHtml(err.message)})</p>`;
  }
}

function connectWebSocket(trackId) {
  if (state.ws) {
    state.ws.close();
  }
  const ws = new WebSocket(`${wsBase}/ws/${trackId}`);
  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === 'eval_started') {
      els.btnCheck.disabled = true;
      els.btnCheck.textContent = 'Checking...';
    } else if (msg.type === 'eval_result') {
      els.btnCheck.disabled = false;
      els.btnCheck.textContent = 'Check My Work';
      restoreFromEval();
      handleEvalResult(msg);
    } else if (msg.type === 'eval_error') {
      els.btnCheck.disabled = false;
      els.btnCheck.textContent = 'Check My Work';
      showToast(msg.detail || 'Evaluation error');
    }
  };
  state.ws = ws;
}

function renderQuiz(step) {
  const quiz = step.quiz;
  els.quizQuestion.textContent = quiz.question;
  els.quizOptions.innerHTML = '';
  els.quizFeedback.classList.add('hidden');
  els.quizFeedback.classList.remove('wrong-msg');

  quiz.options.forEach((optText, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'quiz-option';
    const label = document.createElement('span');
    label.textContent = optText;
    const icon = document.createElement('span');
    icon.className = 'quiz-check';
    btn.appendChild(label);
    btn.appendChild(icon);

    if (step.quiz_answered && idx === quiz.correct_index) {
      btn.classList.add('correct');
      icon.textContent = '✓';
      els.quizFeedback.textContent = quiz.explanation;
      els.quizFeedback.classList.remove('hidden');
    }

    btn.addEventListener('click', async () => {
      try {
        const res = await api(`/tracks/${state.track.id}/quiz`, {
          method: 'POST',
          body: JSON.stringify({ selected_index: idx }),
        });
        // Clear previous wrong states
        els.quizOptions.querySelectorAll('.quiz-option').forEach((b) => {
          b.classList.remove('wrong');
        });
        if (res.correct) {
          btn.classList.add('correct');
          icon.textContent = '✓';
          els.quizFeedback.textContent = res.explanation;
          els.quizFeedback.classList.remove('hidden', 'wrong-msg');
          step.quiz_answered = true;
        } else {
          btn.classList.add('wrong');
          els.quizFeedback.textContent = 'Not quite — try another option.';
          els.quizFeedback.classList.remove('hidden');
          els.quizFeedback.classList.add('wrong-msg');
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    els.quizOptions.appendChild(btn);
  });
}

function renderLesson(track) {
  state.track = track;
  showView('lesson');

  els.lessonTopic.textContent = track.topic;
  els.stepper.innerHTML = '';
  track.steps.forEach((s) => {
    const pill = document.createElement('div');
    pill.className = `step-pill ${s.status}`;
    pill.textContent = String(s.step_index + 1);
    els.stepper.appendChild(pill);
  });

  const activeStep = track.steps[track.current_step] || track.steps[track.steps.length - 1];
  els.stepTitle.textContent = activeStep.title;
  els.conceptBody.innerHTML = renderMarkdown(activeStep.concept_markdown);
  renderQuiz(activeStep);

  els.targetFileBadge.textContent = activeStep.target_file;
  els.taskInstructions.textContent = activeStep.task_instructions;

  // Render chat for current step
  els.chatMessages.innerHTML = '';
  track.messages
    .filter((m) => m.step_index === activeStep.step_index)
    .forEach((m) => appendChatMessage(m.role, m.content));

  if (track.status === 'completed') {
    els.evalCard.classList.remove('hidden', 'failed');
    els.evalCard.classList.add('passed');
    els.evalStatus.textContent = '🎉 Track Completed!';
    els.evalStatus.className = 'eval-status passed';
    els.evalSummary.textContent = 'You completed every step in this learning track.';
    els.evalTip.textContent = 'Return home to start a new topic.';
  }
}

function appendChatMessage(role, text) {
  const div = document.createElement('div');
  div.className = `chat-msg ${role}`;
  div.textContent = text;
  els.chatMessages.appendChild(div);
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

function handleEvalResult(res) {
  els.evalCard.classList.remove('hidden', 'passed', 'failed');
  els.evalCard.classList.add(res.passed ? 'passed' : 'failed');
  els.evalStatus.className = `eval-status ${res.passed ? 'passed' : 'failed'}`;
  els.evalStatus.textContent = res.passed ? '✓ Checks Passed' : '✕ Needs Another Look';
  els.evalSummary.textContent = res.feedback?.summary || '';
  els.evalTip.textContent = res.feedback?.next_tip || '';
  els.evalOutput.textContent = res.test_output || '(no output)';

  if (res.track) {
    renderLesson(res.track);
  }
}

async function resumeTrack(trackId) {
  try {
    const data = await api(`/tracks/${trackId}/resume`, { method: 'POST' });
    connectWebSocket(trackId);
    els.evalCard.classList.add('hidden');
    renderLesson(data.track);
  } catch (err) {
    showToast(err.message);
  }
}

els.startForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const topic = els.topicInput.value.trim();
  if (!topic) return;
  els.btnStart.disabled = true;
  els.btnStart.textContent = 'Preparing...';
  try {
    const data = await api('/tracks', {
      method: 'POST',
      body: JSON.stringify({ topic, level: els.levelSelect.value }),
    });
    els.topicInput.value = '';
    els.evalCard.classList.add('hidden');
    connectWebSocket(data.track.id);
    renderLesson(data.track);
  } catch (err) {
    showToast(err.message);
  } finally {
    els.btnStart.disabled = false;
    els.btnStart.textContent = 'Start Learning';
  }
});

els.btnCheck.addEventListener('click', async () => {
  if (!state.track) return;
  els.btnCheck.disabled = true;
  els.btnCheck.textContent = 'Checking...';
  try {
    const res = await api(`/tracks/${state.track.id}/evaluate`, { method: 'POST' });
    handleEvalResult(res);
  } catch (err) {
    showToast(err.message);
  } finally {
    els.btnCheck.disabled = false;
    els.btnCheck.textContent = 'Check My Work';
  }
});

els.btnHint.addEventListener('click', async () => {
  if (!state.track) return;
  try {
    const res = await api(`/tracks/${state.track.id}/chat`, {
      method: 'POST',
      body: JSON.stringify({ message: 'Can I have a hint?', is_hint: true }),
    });
    appendChatMessage('mentor', res.reply);
  } catch (err) {
    showToast(err.message);
  }
});

els.toggleAutoEval.addEventListener('change', async () => {
  if (!state.track) return;
  try {
    await api(`/tracks/${state.track.id}/auto-eval`, {
      method: 'POST',
      body: JSON.stringify({ enabled: els.toggleAutoEval.checked }),
    });
  } catch (err) {
    showToast(err.message);
  }
});

els.chatForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.track) return;
  const msg = els.chatInput.value.trim();
  if (!msg) return;
  els.chatInput.value = '';
  appendChatMessage('user', msg);
  try {
    const res = await api(`/tracks/${state.track.id}/chat`, {
      method: 'POST',
      body: JSON.stringify({ message: msg, is_hint: false }),
    });
    appendChatMessage('mentor', res.reply);
  } catch (err) {
    showToast(err.message);
  }
});

els.btnVscode.addEventListener('click', async () => {
  if (!state.track) return;
  await api(`/tracks/${state.track.id}/open-vscode`, { method: 'POST' });
});

els.btnHome.addEventListener('click', () => {
  if (state.ws) {
    state.ws.close();
    state.ws = null;
  }
  state.track = null;
  showView('home');
  loadTracks();
});

els.btnPin.addEventListener('click', () => {
  state.pinned = !state.pinned;
  els.btnPin.classList.toggle('active', state.pinned);
  togglePin(state.pinned);
});

els.btnOrb.addEventListener('click', minimizeToOrb);
els.btnClose.addEventListener('click', closeApp);

showView('home');
loadTracks();
