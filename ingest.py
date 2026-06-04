#!/usr/bin/env python3
"""CLI tool to ingest website documentation or TXT files into a pgvector database."""

import argparse
import hashlib
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

import psycopg
import fitz  # pymupdf
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFLoader, RecursiveUrlLoader, TextLoader
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_postgres.vectorstores import PGVector

from chunking import chunk_documents

load_dotenv()


def bs4_extractor(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()
    return soup.get_text(separator=" ", strip=True)


def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def direct_conn_url(db_url: str) -> str:
    """Convert SQLAlchemy-style URL to plain psycopg3 connection URL."""
    return db_url.replace("postgresql+psycopg://", "postgresql://")


def get_collection_id(conn, collection_name: str):
    row = conn.execute(
        "SELECT uuid FROM langchain_pg_collection WHERE name = %s",
        (collection_name,),
    ).fetchone()
    return row[0] if row else None


def get_source_info(conn, collection_id, source: str):
    """Return (content_hash, ingested_at) for an existing source, or None."""
    row = conn.execute(
        "SELECT cmetadata->>'content_hash', cmetadata->>'ingested_at' "
        "FROM langchain_pg_embedding "
        "WHERE collection_id = %s AND cmetadata->>'source' = %s LIMIT 1",
        (str(collection_id), source),
    ).fetchone()
    return row


def get_source_chunk_ids(conn, collection_id, source: str) -> list[str]:
    """Return IDs of all chunks belonging to the given source."""
    rows = conn.execute(
        "SELECT id FROM langchain_pg_embedding "
        "WHERE collection_id = %s AND cmetadata->>'source' = %s",
        (str(collection_id), source),
    ).fetchall()
    return [str(r[0]) for r in rows]


def load_url_documents(url: str, depth: int, delay: float = 10.0) -> list:
    """Crawl a website recursively within the same domain."""
    requests_per_second = 1.0 / delay if delay > 0 else 100.0
    print(f"Crawling {url} (depth={depth}, delay={delay}s between requests)...")
    loader = RecursiveUrlLoader(
        url=url,
        max_depth=depth,
        extractor=bs4_extractor,
        use_async=False,
        timeout=10,
        requests_per_second=requests_per_second,
    )
    docs = loader.load()

    base_domain = urlparse(url).netloc
    docs = [
        d for d in docs
        if urlparse(d.metadata.get("source", "")).netloc == base_domain
    ]
    print(f"  Found {len(docs)} pages from {base_domain}")
    return docs


def extract_pdf_images_all(pdf_path: str) -> dict[int, list[str]]:
    """Extract images from all pages of a PDF. Returns {page_index: [web_paths]}."""
    output_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "static", "pdf_images"
    )
    os.makedirs(output_dir, exist_ok=True)

    short_id = hashlib.md5(pdf_path.encode()).hexdigest()[:8]
    result: dict[int, list[str]] = {}

    pdf = fitz.open(pdf_path)
    for page_idx in range(len(pdf)):
        page = pdf[page_idx]
        images: list[str] = []
        for img_idx, img_info in enumerate(page.get_images(full=True)):
            xref = img_info[0]
            try:
                base_image = pdf.extract_image(xref)
                img_bytes = base_image["image"]
                ext = base_image["ext"]
                filename = f"{short_id}_p{page_idx}_i{img_idx}.{ext}"
                filepath = os.path.join(output_dir, filename)
                with open(filepath, "wb") as f:
                    f.write(img_bytes)
                images.append(f"/static/pdf_images/{filename}")
            except Exception as exc:
                print(
                    f"  Warning: could not extract image {img_idx} on page {page_idx}: {exc}",
                    file=sys.stderr,
                )
        if images:
            result[page_idx] = images
    pdf.close()
    return result


def load_file_documents(file_paths: list[str]) -> list:
    """Load TXT and PDF files as documents, dispatching by extension."""
    docs = []
    for path in file_paths:
        if not os.path.isfile(path):
            print(f"  Warning: file not found: {path}", file=sys.stderr)
            continue
        ext = os.path.splitext(path)[1].lower()
        abs_path = os.path.abspath(path)
        if ext == ".pdf":
            loader = PyPDFLoader(abs_path)
            file_docs = loader.load()
            images_by_page = extract_pdf_images_all(abs_path)
            for doc in file_docs:
                doc.metadata["source"] = abs_path
                page_idx = doc.metadata.get("page", 0)
                if page_idx in images_by_page:
                    doc.metadata["pdf_images"] = images_by_page[page_idx]
            img_count = sum(len(v) for v in images_by_page.values())
            if img_count:
                print(f"    Extracted {img_count} image(s) from {len(images_by_page)} page(s)")
        else:
            loader = TextLoader(path, encoding="utf-8")
            file_docs = loader.load()
            for doc in file_docs:
                doc.metadata["source"] = abs_path
        docs.extend(file_docs)
        print(f"  Loaded {path} ({len(file_docs)} page(s)/document(s))")
    return docs


def ingest_documents(
    docs: list,
    vectorstore: PGVector,
    db_url: str,
    collection_name: str,
    strategy: str = "semantic_llm",
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> None:
    """
    Incremental ingestion:
    - New source     → insert chunks with ingested_at = updated_at = now
    - Changed source → delete old chunks, reinsert with preserved ingested_at
    - Unchanged      → skip entirely
    """
    if not docs:
        print("No documents to ingest.")
        return

    ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    embed_model = os.environ.get("EMBED_MODEL", "nomic-embed-text")
    chat_model  = os.environ.get("CHAT_MODEL", "gemma3n")
    embeddings  = OllamaEmbeddings(model=embed_model, base_url=ollama_url)
    llm         = ChatOllama(model=chat_model, base_url=ollama_url)

    # Group raw documents by source URL/path
    sources: dict[str, list] = {}
    for doc in docs:
        src = doc.metadata.get("source", "unknown")
        sources.setdefault(src, []).append(doc)

    new_count = updated_count = unchanged_count = 0

    with psycopg.connect(direct_conn_url(db_url), autocommit=True) as conn:
        collection_id = get_collection_id(conn, collection_name)

        for source, source_docs in sources.items():
            raw_text = "\n\n".join(d.page_content for d in source_docs)
            content_hash = compute_hash(raw_text)

            existing = get_source_info(conn, collection_id, source) if collection_id else None

            if existing and existing[0] == content_hash:
                unchanged_count += 1
                continue

            print(f"  Chunking {source} (strategy={strategy})…")
            chunks = chunk_documents(
                source_docs, embeddings, llm,
                strategy=strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
            timestamp = now_iso()

            if existing:
                # Source changed: preserve original ingested_at, remove stale chunks
                ingested_at = existing[1]
                chunk_ids = get_source_chunk_ids(conn, collection_id, source)
                if chunk_ids:
                    vectorstore.delete(chunk_ids)
                updated_count += 1
            else:
                ingested_at = timestamp
                new_count += 1

            for chunk in chunks:
                chunk.metadata.update({
                    "source": source,
                    "content_hash": content_hash,
                    "ingested_at": ingested_at,
                    "updated_at": timestamp,
                })

            vectorstore.add_documents(chunks)

            # On first insert the collection is created; refresh the cached ID
            if collection_id is None:
                collection_id = get_collection_id(conn, collection_name)

    print(
        f"\nIngestion complete: "
        f"{new_count} new · {updated_count} updated · {unchanged_count} unchanged"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest website documentation or TXT files into the RAG vector database."
    )
    parser.add_argument("--url", help="Website URL to crawl recursively (same domain)")
    parser.add_argument("--files", nargs="+", metavar="FILE", help="TXT or PDF files to ingest")
    parser.add_argument("--collection", default=None, help="Vector store collection name")
    parser.add_argument("--depth", type=int, default=3, help="Crawl depth (default: 3)")
    parser.add_argument(
        "--chunking-strategy",
        default=None,
        choices=["fixed", "semantic", "semantic_llm"],
        help="Chunking strategy: fixed | semantic | semantic_llm (default: env CHUNKING_STRATEGY or semantic_llm)",
    )
    parser.add_argument("--chunk-size", type=int, default=1000, help="Chunk size in chars, only used with --chunking-strategy=fixed (default: 1000)")
    parser.add_argument("--chunk-overlap", type=int, default=200, help="Chunk overlap in chars, only used with --chunking-strategy=fixed (default: 200)")
    parser.add_argument("--delay", type=float, default=10.0, help="Seconds to wait between URL requests during crawl (default: 10). Use 0 to disable.")
    args = parser.parse_args()

    if not args.url and not args.files:
        parser.error("Specify at least one of --url or --files")

    db_url = os.environ.get("DB_URL")
    if not db_url:
        sys.exit("Error: DB_URL environment variable is not set.")

    collection_name = args.collection or os.environ.get("COLLECTION_NAME", "rag_docs")
    embed_model = os.environ.get("EMBED_MODEL", "nomic-embed-text")
    ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

    strategy = args.chunking_strategy or os.environ.get("CHUNKING_STRATEGY", "semantic_llm")
    chat_model = os.environ.get("CHAT_MODEL", "gemma3n")

    print(f"Collection        : {collection_name}")
    print(f"Embed model       : {embed_model}")
    print(f"Chunking strategy : {strategy}")

    embeddings = OllamaEmbeddings(model=embed_model, base_url=ollama_base_url)
    vectorstore = PGVector(
        embeddings=embeddings,
        collection_name=collection_name,
        connection=db_url,
        use_jsonb=True,
    )

    docs = []
    if args.url:
        docs.extend(load_url_documents(args.url, args.depth, args.delay))
    if args.files:
        docs.extend(load_file_documents(args.files))

    ingest_documents(
        docs,
        vectorstore,
        db_url,
        collection_name,
        strategy=strategy,
        chunk_size=args.chunk_size,
        chunk_overlap=args.chunk_overlap,
    )


if __name__ == "__main__":
    main()
