"""Flask web application for the RAG documentation chatbot."""

import os
import secrets

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, session
from werkzeug.utils import secure_filename

load_dotenv()

from rag_pipeline import ask  # noqa: E402 — loaded after dotenv
from worker import IngestWorker  # noqa: E402

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", secrets.token_hex(32))
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

_ALLOWED_EXTENSIONS = {".pdf", ".txt", ".url"}

# In-memory chat histories: {session_id: [{"role": "user"|"assistant", "content": "..."}]}
_histories: dict[str, list[dict]] = {}
_MAX_HISTORY = 20  # keep last 20 messages (10 turns) per session

worker = IngestWorker()
worker.start()


@app.route("/")
def index():
    if "session_id" not in session:
        session["session_id"] = secrets.token_hex(16)
    return render_template("index.html")


@app.route("/api/chat", methods=["POST"])
def chat():
    if worker.is_busy():
        return jsonify({
            "error": "Processando documentos. O chat está temporariamente bloqueado.",
            "busy": True,
        }), 503

    data = request.get_json(silent=True)
    if not data or not isinstance(data.get("question"), str):
        return jsonify({"error": "Missing or invalid 'question' field"}), 400

    question = data["question"].strip()
    if not question:
        return jsonify({"error": "Question cannot be empty"}), 400
    if len(question) > 2000:
        return jsonify({"error": "Question too long (max 2000 characters)"}), 400

    session_id = session.get("session_id")
    if not session_id:
        session_id = secrets.token_hex(16)
        session["session_id"] = session_id

    history = _histories.get(session_id, [])
    answer, sources = ask(question, history)

    updated_history = history + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    _histories[session_id] = updated_history[-_MAX_HISTORY:]

    return jsonify({"answer": answer, "sources": sources})


@app.route("/api/reset", methods=["POST"])
def reset():
    session_id = session.get("session_id")
    if session_id:
        _histories.pop(session_id, None)
    return jsonify({"status": "ok"})


# ── Admin routes ────────────────────────────────────────────────────────────

@app.route("/admin")
def admin():
    return render_template("admin.html")


@app.route("/admin/status")
def admin_status():
    return jsonify(worker.get_status())


@app.route("/admin/upload", methods=["POST"])
def admin_upload():
    if "file" not in request.files:
        return jsonify({"error": "Nenhum arquivo enviado"}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "Nome de arquivo vazio"}), 400

    filename = secure_filename(file.filename)
    ext = os.path.splitext(filename)[1].lower()

    if ext not in _ALLOWED_EXTENSIONS:
        return jsonify({
            "error": f"Tipo não permitido: '{ext}'. Use .pdf, .txt ou .url"
        }), 415

    from worker import INBOX_DIR
    os.makedirs(INBOX_DIR, exist_ok=True)
    dest = os.path.join(INBOX_DIR, filename)

    # Avoid overwriting — append a counter suffix if the name already exists
    if os.path.exists(dest):
        import time
        base, suffix = os.path.splitext(filename)
        dest = os.path.join(INBOX_DIR, f"{base}_{int(time.time())}{suffix}")
        filename = os.path.basename(dest)

    file.save(dest)
    os.chmod(dest, 0o644)  # no execute bit

    return jsonify({"status": "queued", "filename": filename})


if __name__ == "__main__":
    app.run(debug=False)
