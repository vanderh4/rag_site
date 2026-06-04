"""LangGraph RAG pipeline: retrieve relevant chunks then generate a structured answer."""

import os
from typing import TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_postgres.vectorstores import PGVector
from langgraph.graph import END, START, StateGraph

load_dotenv()

_db_url = os.environ.get("DB_URL", "")
_ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
_embed_model = os.environ.get("EMBED_MODEL", "nomic-embed-text")
_chat_model = os.environ.get("CHAT_MODEL", "gemma3n")
_collection = os.environ.get("COLLECTION_NAME", "rag_docs")
_threshold = float(os.environ.get("SIMILARITY_THRESHOLD", "0.5"))

_embeddings = OllamaEmbeddings(model=_embed_model, base_url=_ollama_url)
_llm = ChatOllama(model=_chat_model, base_url=_ollama_url)
_vectorstore = PGVector(
    embeddings=_embeddings,
    collection_name=_collection,
    connection=_db_url,
    use_jsonb=True,
)


class RAGState(TypedDict):
    question: str
    history: list[dict]   # [{"role": "user"|"assistant", "content": "..."}]
    context: list         # [(Document, score), ...]
    answer: str
    sources: list[dict]


def retrieve(state: RAGState) -> dict:
    results = _vectorstore.similarity_search_with_relevance_scores(
        state["question"], k=10
    )
    filtered = sorted(
        [(doc, score) for doc, score in results if score > _threshold],
        key=lambda x: x[1],
        reverse=True,
    )[:5]
    return {"context": filtered}


def generate(state: RAGState) -> dict:
    context = state.get("context", [])

    if not context:
        return {
            "answer": (
                "Não encontrei informações suficientes na documentação "
                "para responder sua pergunta."
            ),
            "sources": [],
        }

    context_text = "\n\n---\n\n".join(doc.page_content for doc, _ in context)

    system_prompt = f"""Você é um assistente especializado em responder perguntas com base na documentação fornecida.

Contexto da documentação:
{context_text}

INSTRUÇÕES OBRIGATÓRIAS:
- Responda SOMENTE com base no contexto acima.
- Estruture sua resposta SEMPRE nas seguintes seções:

**Resposta:**
[Resposta direta e objetiva ao que foi perguntado]

**Tópicos relacionados:**
[Mencione brevemente outros assuntos presentes no contexto que possam ser úteis ao usuário. Omita esta seção caso não haja tópicos relacionados relevantes.]

- Não invente informações que não estejam no contexto.
- Responda no mesmo idioma da pergunta do usuário."""

    messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    for msg in state.get("history", []):
        if msg["role"] == "user":
            messages.append(HumanMessage(content=msg["content"]))
        else:
            messages.append(AIMessage(content=msg["content"]))
    messages.append(HumanMessage(content=state["question"]))

    response = _llm.invoke(messages)

    seen: set[str] = set()
    sources: list[dict] = []
    for doc, score in context:
        src = doc.metadata.get("source", "")
        if src not in seen:
            seen.add(src)
            sources.append({
                "source": src,
                "score": round(score * 100, 1),
                "ingested_at": doc.metadata.get("ingested_at", ""),
                "updated_at": doc.metadata.get("updated_at", ""),
                "pdf_images": doc.metadata.get("pdf_images", []),
            })

    return {"answer": response.content, "sources": sources}


_builder = StateGraph(RAGState)
_builder.add_node("retrieve", retrieve)
_builder.add_node("generate", generate)
_builder.add_edge(START, "retrieve")
_builder.add_edge("retrieve", "generate")
_builder.add_edge("generate", END)
_graph = _builder.compile()


def ask(question: str, history: list[dict]) -> tuple[str, list[dict]]:
    """Run the RAG pipeline and return (answer, sources)."""
    result = _graph.invoke({
        "question": question,
        "history": history,
        "context": [],
        "answer": "",
        "sources": [],
    })
    return result["answer"], result["sources"]
