# RAG Site — Project Guidelines

## Stack
- **Python 3.13** — interpreter at `venv/bin/python`
- **LangChain + LangGraph** — RAG pipeline and graph orchestration
- **Ollama** — local LLMs (`nomic-embed-text` for embeddings, `gemma3n` for chat)
- **PostgreSQL + pgvector** — vector store via Docker (`pgvector/pgvector:pg17`)
- **Flask 3** — web server and REST API

## Project Structure
```
ingest.py          CLI ingestor: crawl websites or load TXT files into pgvector
rag_pipeline.py    LangGraph RAG graph (retrieve → generate)
app.py             Flask server with /api/chat endpoint
templates/         Jinja2 HTML templates
static/            CSS and JS assets
docker-compose.yml PostgreSQL + pgvector service
.env               Runtime configuration (do not commit)
```

## Key Design Decisions
- **Incremental ingestion**: `ingest.py` computes SHA256 of raw page content; skips unchanged
  sources, deletes+reinserts changed ones, preserving original `ingested_at` timestamps.
- **Source metadata**: each vector chunk stores `source` (URL or file path), `content_hash`,
  `ingested_at` (first collection), `updated_at` (last change).
- **Similarity threshold**: configurable via `SIMILARITY_THRESHOLD` env var (default `0.5`);
  queries with no results above threshold return a "not found" message instead of hallucinating.
- **Structured answers**: LLM is prompted to always return two sections —
  **Resposta:** (direct answer) and **Tópicos relacionados:** (related topics, omitted if none).
- **Chat history**: session-scoped, anonymous, in-memory, last 20 messages retained.

## Infrastructure
```bash
# Start database
docker compose up -d

# Install dependencies (inside venv)
pip install -r requirements.txt

# Run web app
flask run
```

## CLI Usage
```bash
# Crawl a website (recursive, same domain, default depth=3)
python ingest.py --url https://docs.example.com

# Crawl with custom depth
python ingest.py --url https://docs.example.com --depth 2

# Ingest TXT or PDF files
python ingest.py --files doc1.txt doc2.txt
python ingest.py --files manual.pdf relatorio.pdf

# Custom collection and chunk settings
python ingest.py --url https://docs.example.com \
  --collection my_docs --chunk-size 1500 --chunk-overlap 300
```

## Environment Variables
See `.env.example` for all variables. Key ones:
- `DB_URL` — PostgreSQL connection string (`postgresql+psycopg://...`)
- `OLLAMA_BASE_URL` — Ollama server URL (default: `http://localhost:11434`)
- `EMBED_MODEL` — Ollama embedding model (default: `nomic-embed-text`)
- `CHAT_MODEL` — Ollama chat model (default: `gemma3n`)
- `COLLECTION_NAME` — pgvector collection name (default: `rag_docs`)
- `SIMILARITY_THRESHOLD` — minimum relevance score 0–1 (default: `0.5`)
- `FLASK_SECRET_KEY` — Flask session secret (change in production)

## Conventions
- **Never commit `.env`** — use `.env.example` as template
- All vector DB access goes through `PGVector` from `langchain_postgres`
- Direct PostgreSQL queries (incremental logic in `ingest.py`) use `psycopg` v3
- Connection string conversion for direct psycopg3: strip `+psycopg` from scheme
- Timestamps stored as ISO 8601 UTC strings
- Input validation happens at the Flask boundary (`/api/chat`); pipeline trusts its inputs
