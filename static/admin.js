(function () {
  'use strict';

  /* ── Theme (mirrors chat.js logic) ──────────────────────────────── */
  function applyTheme(dark) {
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
    document.getElementById('icon-dark').style.display = dark ? 'none' : '';
    document.getElementById('icon-light').style.display = dark ? '' : 'none';
  }
  function initTheme() {
    const stored = localStorage.getItem('theme');
    applyTheme(stored === 'dark' || (!stored && window.matchMedia('(prefers-color-scheme: dark)').matches));
  }
  initTheme();
  document.getElementById('btn-theme').addEventListener('click', function () {
    const dark = document.documentElement.getAttribute('data-theme') !== 'dark';
    localStorage.setItem('theme', dark ? 'dark' : 'light');
    applyTheme(dark);
  });

  /* ── Status polling ──────────────────────────────────────────────── */
  function loadStatus() {
    fetch('/admin/status')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        updateBadge(data.busy, data.current);
        updateQueue(data.queue || []);
        updateHistory(data.history || []);
      })
      .catch(function () { /* ignore transient errors */ });
  }

  function updateBadge(busy, current) {
    const badge = document.getElementById('status-badge');
    const text = document.getElementById('status-text');
    const currentEl = document.getElementById('status-current');

    badge.className = 'badge ' + (busy ? 'badge-busy' : 'badge-ready');
    text.textContent = busy ? 'Processando…' : 'Pronto';

    if (busy && current) {
      currentEl.textContent = 'Processando: ' + current;
      currentEl.style.display = '';
    } else {
      currentEl.style.display = 'none';
    }
  }

  function updateQueue(queue) {
    const list = document.getElementById('queue-list');
    const count = document.getElementById('queue-count');
    count.textContent = queue.length;
    if (queue.length === 0) {
      list.innerHTML = '<li class="file-list-empty">Nenhum arquivo aguardando</li>';
      return;
    }
    list.innerHTML = queue.map(function (name) {
      return '<li class="file-item file-item-queue">' + typeIcon(name) + escHtml(name) + '</li>';
    }).join('');
  }

  function updateHistory(history) {
    const list = document.getElementById('history-list');
    if (history.length === 0) {
      list.innerHTML = '<li class="file-list-empty">Nenhum arquivo processado ainda</li>';
      return;
    }
    list.innerHTML = history.map(function (entry) {
      const ok = entry.status === 'ok';
      const ts = entry.processed_at ? new Date(entry.processed_at).toLocaleString('pt-BR') : '';
      const errNote = ok ? '' : '<span class="history-error" title="' + escHtml(entry.error || '') + '">Erro</span>';
      return '<li class="file-item ' + (ok ? 'file-item-ok' : 'file-item-error') + '">'
        + typeIcon(entry.filename)
        + '<span class="file-item-name">' + escHtml(entry.filename) + '</span>'
        + (ts ? '<span class="file-item-ts">' + ts + '</span>' : '')
        + errNote
        + '</li>';
    }).join('');
  }

  function typeIcon(name) {
    const ext = (name || '').split('.').pop().toLowerCase();
    const icons = { pdf: '📕', txt: '📄', url: '🔗' };
    return '<span class="type-icon" aria-hidden="true">' + (icons[ext] || '📎') + '</span>';
  }

  function escHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  loadStatus();
  setInterval(loadStatus, 3000);

  /* ── Upload logic ────────────────────────────────────────────────── */
  const ALLOWED_EXTS = ['pdf', 'txt', 'url'];
  const dropZone = document.getElementById('drop-zone');
  const fileInput = document.getElementById('file-input');
  const feedback = document.getElementById('upload-feedback');

  dropZone.addEventListener('click', function () { fileInput.click(); });
  dropZone.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); }
  });
  dropZone.addEventListener('dragover', function (e) {
    e.preventDefault();
    dropZone.classList.add('drag-over');
  });
  dropZone.addEventListener('dragleave', function () {
    dropZone.classList.remove('drag-over');
  });
  dropZone.addEventListener('drop', function (e) {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
    handleFiles(Array.from(e.dataTransfer.files));
  });
  fileInput.addEventListener('change', function () {
    handleFiles(Array.from(fileInput.files));
    fileInput.value = '';
  });

  function handleFiles(files) {
    if (!files.length) return;
    feedback.innerHTML = '';
    files.forEach(uploadFile);
  }

  function uploadFile(file) {
    const ext = file.name.split('.').pop().toLowerCase();
    if (!ALLOWED_EXTS.includes(ext)) {
      addFeedback(file.name, 'error', 'Tipo não permitido: .' + escHtml(ext));
      return;
    }

    const id = 'fb-' + file.name.replace(/[^a-zA-Z0-9]/g, '_') + '-' + Date.now();
    addFeedback(file.name, 'uploading', 'Enviando…', id);

    const form = new FormData();
    form.append('file', file);

    fetch('/admin/upload', { method: 'POST', body: form })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, json: j }; }); })
      .then(function (res) {
        if (res.ok) {
          updateFeedback(id, 'ok', '✓ Na fila');
          loadStatus();
        } else {
          updateFeedback(id, 'error', res.json.error || 'Erro no envio');
        }
      })
      .catch(function () {
        updateFeedback(id, 'error', 'Falha de conexão');
      });
  }

  function addFeedback(filename, state, msg, id) {
    const li = document.createElement('li');
    li.className = 'upload-fb upload-fb-' + state;
    if (id) li.id = id;
    li.innerHTML = '<span class="upload-fb-name">' + escHtml(filename) + '</span>'
      + '<span class="upload-fb-msg">' + escHtml(msg) + '</span>';
    feedback.appendChild(li);
  }

  function updateFeedback(id, state, msg) {
    const el = document.getElementById(id);
    if (!el) return;
    el.className = 'upload-fb upload-fb-' + state;
    el.querySelector('.upload-fb-msg').textContent = msg;
  }
})();
