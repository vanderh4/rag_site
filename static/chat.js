(() => {
  'use strict';

  const chatArea  = document.getElementById('chat-area');
  const input     = document.getElementById('input');
  const btnSend   = document.getElementById('btn-send');
  const btnReset  = document.getElementById('btn-reset');
  const btnTheme  = document.getElementById('btn-theme');
  const iconDark  = document.getElementById('icon-dark');
  const iconLight = document.getElementById('icon-light');
  const welcome   = document.getElementById('welcome');

  // ── Theme toggle ────────────────────────────────────────────────────────

  const THEME_KEY = 'rag-theme';

  function applyTheme(theme) {
    if (theme === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
      iconDark.style.display  = 'none';
      iconLight.style.display = '';
      btnTheme.title = 'Alternar para tema claro';
    } else {
      document.documentElement.setAttribute('data-theme', 'light');
      iconDark.style.display  = '';
      iconLight.style.display = 'none';
      btnTheme.title = 'Alternar para tema escuro';
    }
  }

  function initTheme() {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved) {
      applyTheme(saved);
    } else {
      // Mirror OS preference but don't force a data-theme attribute —
      // just update the icon to reflect what the page currently shows.
      const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      iconDark.style.display  = prefersDark ? 'none' : '';
      iconLight.style.display = prefersDark ? '' : 'none';
    }
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute('data-theme');
    const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    const isDark = current === 'dark' || (!current && prefersDark);
    const next = isDark ? 'light' : 'dark';
    localStorage.setItem(THEME_KEY, next);
    applyTheme(next);
  }

  initTheme();

  // ── Helpers ────────────────────────────────────────────────────────────

  function hideWelcome() {
    if (welcome) welcome.remove();
  }

  function scrollToBottom() {
    chatArea.scrollTop = chatArea.scrollHeight;
  }

  /** Minimal markdown: **bold**, *italic*, section headers via newlines */
  function renderText(text) {
    const escaped = text
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');

    return escaped
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/\*(.+?)\*/g, '<em>$1</em>')
      .replace(/\n/g, '<br>');
  }

  function formatDate(iso) {
    if (!iso) return '';
    try {
      return new Date(iso).toLocaleString('pt-BR', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
      });
    } catch {
      return iso;
    }
  }

  function isUrl(str) {
    return /^https?:\/\//i.test(str);
  }

  // ── Append user message ─────────────────────────────────────────────────

  function appendUserMessage(text) {
    hideWelcome();
    const row = document.createElement('div');
    row.className = 'message-row user';
    row.innerHTML = `<div class="bubble">${renderText(text)}</div>`;
    chatArea.appendChild(row);
    scrollToBottom();
  }

  // ── Typing indicator ────────────────────────────────────────────────────

  function appendTyping() {
    const row = document.createElement('div');
    row.className = 'message-row bot';
    row.id = 'typing-indicator';
    row.innerHTML = `
      <div class="bubble typing">
        <span></span><span></span><span></span>
      </div>`;
    chatArea.appendChild(row);
    scrollToBottom();
    return row;
  }

  function removeTyping() {
    document.getElementById('typing-indicator')?.remove();
  }

  // ── Append bot message with optional sources ────────────────────────────

  function buildSourcesHtml(sources) {
    if (!sources || sources.length === 0) return '';

    const items = sources.map(s => {
      const label = isUrl(s.source)
        ? `<a class="source-link" href="${s.source}" target="_blank" rel="noopener noreferrer">${s.source}</a>`
        : `<span class="source-filename">${s.source}</span>`;

      const score = s.score != null
        ? `<span class="source-score">${s.score}% relevância</span>` : '';

      const collected = s.ingested_at
        ? `<span>Coletado: ${formatDate(s.ingested_at)}</span>` : '';

      const updated = s.updated_at && s.updated_at !== s.ingested_at
        ? `<span>Atualizado: ${formatDate(s.updated_at)}</span>` : '';

      const imagesHtml = (s.pdf_images && s.pdf_images.length > 0)
        ? `<div class="source-images">${
            s.pdf_images.map(src =>
              `<a href="${src}" target="_blank" rel="noopener noreferrer">
                <img src="${src}" alt="Imagem do PDF" class="source-thumb" loading="lazy">
              </a>`
            ).join('')
          }</div>`
        : '';

      return `
        <div class="source-item">
          ${label}
          <div class="source-meta">${score}${collected}${updated}</div>
          ${imagesHtml}
        </div>`;
    }).join('');

    return `
      <button class="sources-toggle" aria-expanded="false">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"
             stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m6 9 6 6 6-6"/>
        </svg>
        ${sources.length} fonte${sources.length > 1 ? 's' : ''}
      </button>
      <div class="sources-list">${items}</div>`;
  }

  function appendBotMessage(answer, sources) {
    const row = document.createElement('div');
    row.className = 'message-row bot';

    const sourcesHtml = buildSourcesHtml(sources);

    row.innerHTML = `
      <div class="bubble">${renderText(answer)}</div>
      ${sourcesHtml}`;

    // Wire up the toggle button if present
    const toggle = row.querySelector('.sources-toggle');
    if (toggle) {
      toggle.addEventListener('click', () => {
        const list = row.querySelector('.sources-list');
        const open = toggle.classList.toggle('open');
        toggle.setAttribute('aria-expanded', String(open));
        list.classList.toggle('open', open);
      });
    }

    chatArea.appendChild(row);
    scrollToBottom();
  }

  // ── Send message ────────────────────────────────────────────────────────

  async function sendMessage() {
    const question = input.value.trim();
    if (!question) return;

    input.value = '';
    autoResize();
    btnSend.disabled = true;

    appendUserMessage(question);
    const typingRow = appendTyping();

    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      });

      removeTyping();

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        appendBotMessage(`Erro: ${err.error || res.statusText}`, []);
        return;
      }

      const data = await res.json();
      appendBotMessage(data.answer || '', data.sources || []);
    } catch (err) {
      removeTyping();
      appendBotMessage('Erro de conexão. Tente novamente.', []);
    } finally {
      btnSend.disabled = !input.value.trim();
      input.focus();
    }
  }

  // ── Reset conversation ──────────────────────────────────────────────────

  async function resetConversation() {
    await fetch('/api/reset', { method: 'POST' }).catch(() => {});
    // Clear messages and restore welcome screen
    chatArea.innerHTML = `
      <div class="welcome" id="welcome">
        <div class="welcome-icon">
          <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor"
               stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>
          </svg>
        </div>
        <h2>Como posso ajudar?</h2>
        <p>Faça perguntas sobre a documentação indexada.</p>
      </div>`;
    input.focus();
  }

  // ── Auto-resize textarea ────────────────────────────────────────────────

  function autoResize() {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
    btnSend.disabled = !input.value.trim();
  }

  // ── Event listeners ─────────────────────────────────────────────────────

  input.addEventListener('input', autoResize);

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!btnSend.disabled) sendMessage();
    }
  });

  btnSend.addEventListener('click', sendMessage);
  btnReset.addEventListener('click', resetConversation);
  btnTheme.addEventListener('click', toggleTheme);

  input.focus();

  // ── Ingestion status polling ────────────────────────────────────────────

  const lockBanner = document.getElementById('lock-banner');
  let _ingestionLocked = false;

  async function checkIngestionStatus() {
    try {
      const res = await fetch('/admin/status');
      if (!res.ok) return;
      const data = await res.json();
      setIngestionLock(data.busy === true);
    } catch {
      // ignore transient errors
    }
  }

  function setIngestionLock(busy) {
    if (_ingestionLocked === busy) return;
    _ingestionLocked = busy;
    if (lockBanner) lockBanner.hidden = !busy;
    input.disabled = busy;
    if (busy) {
      btnSend.disabled = true;
    } else {
      btnSend.disabled = !input.value.trim();
      input.focus();
    }
  }

  checkIngestionStatus();
  setInterval(checkIngestionStatus, 5000);
})();
