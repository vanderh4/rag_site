"""Background worker that polls the inbox/ directory and ingests documents."""

import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone

from dotenv import load_dotenv
from langchain_ollama import OllamaEmbeddings
from langchain_postgres.vectorstores import PGVector

from ingest import (
    ingest_documents,
    load_file_documents,
    load_url_documents,
)

load_dotenv()

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

INBOX_DIR  = os.path.join(_BASE_DIR, "inbox")
BACKUP_DIR = os.path.join(_BASE_DIR, "backup")
LOG_PATH   = os.path.join(BACKUP_DIR, "processed.json")

_ALLOWED_EXTENSIONS = {".pdf", ".txt", ".url"}
_URL_RE = re.compile(r"^https?://\S+", re.IGNORECASE)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_log() -> list[dict]:
    if os.path.isfile(LOG_PATH):
        try:
            with open(LOG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return []
    return []


def _save_log(log: list[dict]) -> None:
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


class IngestWorker:
    def __init__(self) -> None:
        self._event = threading.Event()   # set = busy
        self._lock = threading.Lock()
        self._log: list[dict] = _load_log()
        self._thread: threading.Thread | None = None

        db_url = os.environ.get("DB_URL", "")
        ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        embed_model = os.environ.get("EMBED_MODEL", "nomic-embed-text")
        collection = os.environ.get("COLLECTION_NAME", "rag_docs")

        embeddings = OllamaEmbeddings(model=embed_model, base_url=ollama_url)
        self._vectorstore = PGVector(
            embeddings=embeddings,
            collection_name=collection,
            connection=db_url,
            use_jsonb=True,
        )
        self._db_url = db_url
        self._collection = collection

    # ── Public API ──────────────────────────────────────────────────────────

    def start(self) -> None:
        os.makedirs(INBOX_DIR, exist_ok=True)
        os.makedirs(BACKUP_DIR, exist_ok=True)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def is_busy(self) -> bool:
        return self._event.is_set()

    def get_status(self) -> dict:
        queue = sorted(
            f for f in os.listdir(INBOX_DIR)
            if os.path.splitext(f)[1].lower() in _ALLOWED_EXTENSIONS
        ) if os.path.isdir(INBOX_DIR) else []

        with self._lock:
            history = list(reversed(self._log[-50:]))

        return {
            "busy": self._event.is_set(),
            "current": getattr(self, "_current_file", None),
            "queue": queue,
            "history": history,
        }

    # ── Worker loop ─────────────────────────────────────────────────────────

    def _run(self) -> None:
        while True:
            try:
                pending = self._scan_inbox()
                if pending:
                    self._event.set()
                    for path in pending:
                        self._process_file(path)
                    self._event.clear()
                    self._current_file = None
            except Exception as exc:
                print(f"[worker] Unexpected error in worker loop: {exc}")
                self._event.clear()
                self._current_file = None
            time.sleep(5)

    def _scan_inbox(self) -> list[str]:
        if not os.path.isdir(INBOX_DIR):
            return []
        files = []
        for name in sorted(os.listdir(INBOX_DIR)):
            ext = os.path.splitext(name)[1].lower()
            if ext in _ALLOWED_EXTENSIONS:
                files.append(os.path.join(INBOX_DIR, name))
        return files

    def _process_file(self, path: str) -> None:
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        self._current_file = name
        print(f"[worker] Processing {name}")

        try:
            if ext in {".pdf", ".txt"}:
                docs = load_file_documents([path])
                file_type = ext.lstrip(".")
            elif ext == ".url":
                docs = self._load_url_file(path)
                file_type = "url"
            else:
                print(f"[worker] Skipping unsupported file: {name}")
                return

            ingest_documents(
                docs,
                self._vectorstore,
                self._db_url,
                self._collection,
                strategy=os.environ.get("CHUNKING_STRATEGY", "semantic_llm"),
            )

            # Move to backup
            dest = os.path.join(BACKUP_DIR, name)
            # Avoid overwriting an existing backup
            if os.path.exists(dest):
                base, suffix = os.path.splitext(name)
                dest = os.path.join(BACKUP_DIR, f"{base}_{int(time.time())}{suffix}")
            shutil.move(path, dest)

            entry = {
                "filename": name,
                "type": file_type,
                "processed_at": _now_iso(),
                "status": "ok",
            }
        except Exception as exc:
            print(f"[worker] Error processing {name}: {exc}")
            entry = {
                "filename": name,
                "type": ext.lstrip("."),
                "processed_at": _now_iso(),
                "status": "error",
                "error": str(exc),
            }

        with self._lock:
            self._log.append(entry)
            _save_log(self._log)

    def _load_url_file(self, path: str) -> list:
        """Parse a .url file (one URL per line) and crawl all valid URLs."""
        docs = []
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()

        urls = [line.strip() for line in lines if _URL_RE.match(line.strip())]
        if not urls:
            print(f"[worker] No valid URLs found in {os.path.basename(path)}")
            return docs

        delay = float(os.environ.get("DEFAULT_CRAWL_DELAY", "10"))
        depth = int(os.environ.get("DEFAULT_CRAWL_DEPTH", "3"))

        for url in urls:
            print(f"[worker] Crawling URL: {url}")
            try:
                url_docs = load_url_documents(url, depth=depth, delay=delay)
                docs.extend(url_docs)
            except Exception as exc:
                print(f"[worker] Failed to crawl {url}: {exc}")

        return docs
