"""
Chunking strategies for RAG ingestion.

Strategies
----------
fixed        — RecursiveCharacterTextSplitter (original behaviour, fast)
semantic     — SemanticChunker based on embedding similarity breakpoints
semantic_llm — SemanticChunker + LLM contextual enrichment prefix per chunk (best quality)
"""

import copy
import os

from langchain_core.documents import Document

# ── Lazy imports (avoid loading heavy libs at module level) ────────────────


def _get_semantic_chunker(embeddings):
    from langchain_experimental.text_splitter import SemanticChunker
    return SemanticChunker(
        embeddings,
        breakpoint_threshold_type="percentile",
        breakpoint_threshold_amount=90,
    )


def _get_fixed_splitter(chunk_size: int, chunk_overlap: int):
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )


# ── Context enrichment ─────────────────────────────────────────────────────

_ENRICH_PROMPT = """\
Below is the beginning of a document (for context) followed by a specific excerpt.
Write 1-2 sentences that describe what the excerpt is about within the document.
Be concise and factual. Output ONLY the description, nothing else.

=== Document beginning ===
{doc_context}

=== Excerpt ===
{chunk_text}

Description:"""


def _enrich_chunk(chunk_text: str, doc_context: str, llm) -> str:
    """Ask the LLM for a short contextual description and prepend it to the chunk."""
    prompt = _ENRICH_PROMPT.format(
        doc_context=doc_context[:2000],   # cap to avoid blowing context window
        chunk_text=chunk_text[:1500],
    )
    try:
        result = llm.invoke(prompt)
        description = result.content.strip() if hasattr(result, "content") else str(result).strip()
        if description:
            return f"{description}\n\n{chunk_text}"
    except Exception as exc:
        print(f"[chunking] LLM enrichment failed, using plain text: {exc}")
    return chunk_text


# ── Public API ─────────────────────────────────────────────────────────────

def chunk_documents(
    docs: list[Document],
    embeddings,
    llm,
    strategy: str = "semantic_llm",
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> list[Document]:
    """
    Split and optionally enrich a list of documents.

    Parameters
    ----------
    docs         : raw LangChain Documents (one per page / file)
    embeddings   : OllamaEmbeddings instance (used by SemanticChunker)
    llm          : ChatOllama instance (used by semantic_llm for enrichment)
    strategy     : "fixed" | "semantic" | "semantic_llm"
    chunk_size   : used only when strategy="fixed"
    chunk_overlap: used only when strategy="fixed"

    Returns
    -------
    List of Documents ready to be embedded and stored.
    Each Document has metadata["original_content"] with the raw chunk text
    (without the LLM prefix) so the chat UI can display clean sources.
    """
    strategy = strategy.lower().strip()

    if strategy == "fixed":
        splitter = _get_fixed_splitter(chunk_size, chunk_overlap)
        chunks = splitter.split_documents(docs)
        for chunk in chunks:
            chunk.metadata["original_content"] = chunk.page_content
        return chunks

    # --- Semantic or semantic_llm ---
    chunker = _get_semantic_chunker(embeddings)

    chunks: list[Document] = []
    for doc in docs:
        try:
            split = chunker.create_documents(
                [doc.page_content],
                metadatas=[copy.deepcopy(doc.metadata)],
            )
        except Exception as exc:
            # Fallback to fixed splitting if semantic fails for this doc
            print(f"[chunking] SemanticChunker failed for {doc.metadata.get('source','?')}, "
                  f"falling back to fixed: {exc}")
            fallback = _get_fixed_splitter(chunk_size, chunk_overlap)
            split = fallback.split_documents([doc])

        chunks.extend(split)

    # Preserve original text before enrichment
    for chunk in chunks:
        chunk.metadata["original_content"] = chunk.page_content

    if strategy == "semantic_llm":
        # Build a document context snippet from the first non-empty doc
        first_content = next((d.page_content for d in docs if d.page_content.strip()), "")

        print(f"[chunking] Enriching {len(chunks)} chunks with LLM context…")
        for i, chunk in enumerate(chunks):
            enriched = _enrich_chunk(chunk.page_content, first_content, llm)
            chunk.page_content = enriched
            if (i + 1) % 10 == 0:
                print(f"[chunking]   {i + 1}/{len(chunks)} enriched")
        print(f"[chunking] Enrichment complete ({len(chunks)} chunks)")

    return chunks
