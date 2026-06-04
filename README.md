# RAG Site — Chatbot de Documentação

Sistema de perguntas e respostas sobre documentação de sites, PDFs e arquivos TXT, usando RAG (Retrieval-Augmented Generation) com modelos locais via Ollama.

---

## Sumário

1. [Pré-requisitos](#pré-requisitos)
2. [Instalação](#instalação)
3. [Configuração](#configuração)
4. [Subindo a infraestrutura](#subindo-a-infraestrutura)
5. [Ingerindo documentação](#ingerindo-documentação)
6. [Rodando o chatbot](#rodando-o-chatbot)
7. [Deploy em sandbox (Docker)](#deploy-em-sandbox-docker)
8. [Variáveis de ambiente](#variáveis-de-ambiente)
9. [Referência do CLI](#referência-do-cli)
10. [Arquitetura](#arquitetura)

---

## Pré-requisitos

| Dependência | Versão mínima | Instalação |
|---|---|---|
| Python | 3.13 | [python.org](https://www.python.org/) |
| Docker + Docker Compose | Docker 24 | [docs.docker.com](https://docs.docker.com/get-docker/) |
| Ollama | qualquer | [ollama.com](https://ollama.com/) |

### Modelos Ollama necessários

```bash
ollama pull nomic-embed-text   # embeddings
ollama pull gemma3n            # geração de respostas
```

> Confirme os nomes disponíveis com `ollama list` após o pull.

---

## Instalação

```bash
# 1. Clone ou entre na pasta do projeto
cd rag_site

# 2. Crie e ative o ambiente virtual
python3.13 -m venv venv
source venv/bin/activate        # Linux/macOS
# venv\Scripts\activate         # Windows

# 3. Instale as dependências
pip install -r requirements.txt
```

---

## Configuração

Copie o arquivo de exemplo e ajuste os valores conforme necessário:

```bash
cp .env.example .env
```

Edite `.env` com as suas configurações (veja a seção [Variáveis de ambiente](#variáveis-de-ambiente) para detalhes).

> **Nunca comite o arquivo `.env`** — ele já está no `.gitignore`.

---

## Subindo a infraestrutura

O banco de dados PostgreSQL com extensão pgvector roda via Docker:

```bash
docker compose up -d
```

Para verificar se o serviço está saudável:

```bash
docker compose ps
# A coluna STATUS deve mostrar "healthy"
```

Para parar o banco (sem apagar os dados):

```bash
docker compose stop
```

Para apagar tudo, incluindo os dados:

```bash
docker compose down -v
```

---

## Ingerindo documentação

O comando `ingest.py` popula o banco de vetores com o conteúdo de sites ou arquivos TXT.

### Crawl de site (recursivo no mesmo domínio)

```bash
python ingest.py --url https://docs.exemplo.com
```

Por padrão navega até 3 níveis de profundidade. Para ajustar:

```bash
python ingest.py --url https://docs.exemplo.com --depth 2
```

### Arquivos TXT e PDF

```bash
python ingest.py --files manual.txt relatorio.txt
python ingest.py --files documento.pdf apresentacao.pdf
python ingest.py --files manual.txt documento.pdf   # misturado
```

Arquivos PDF são carregados página por página. Cada página vira um documento separado antes do chunking. As **imagens encontradas em cada página** são automaticamente extraídas, salvas em `static/pdf_images/` e exibidas como miniaturas clícaveis na seção **Fontes** do chatbot.

### Combinado

```bash
python ingest.py --url https://docs.exemplo.com --files extra.txt
```

### Opções avançadas de chunking

```bash
python ingest.py --url https://docs.exemplo.com \
  --chunk-size 1500 \
  --chunk-overlap 300 \
  --collection minha_colecao
```

### Intervalo entre requisições

Por padrão o crawler aguarda **10 segundos** entre cada requisição HTTP, evitando sobrecarregar o servidor. Para ajustar:

```bash
# Crawl mais agressivo (2 segundos entre requisições)
python ingest.py --url https://docs.exemplo.com --delay 2

# Sem limite de intervalo
python ingest.py --url https://docs.exemplo.com --delay 0
```

### Re-ingestão incremental

Rodar o comando novamente sobre a mesma fonte é seguro: o sistema calcula um hash SHA-256 do conteúdo de cada página/arquivo e:

- **Sem alteração** → pula a fonte (nenhum embedding novo gerado)
- **Conteúdo mudou** → remove os chunks antigos e reinsere os novos
- **Fonte nova** → insere normalmente

Ao final é exibido um resumo:

```
Ingestion complete: 5 new · 2 updated · 18 unchanged
```

---

## Rodando o chatbot

Com o banco rodando e pelo menos uma fonte ingerida:

```bash
flask run
```

Acesse em: **http://localhost:5000**

Para rodar em outra porta:

```bash
flask run --port 8080
```

Para aceitar conexões externas (ex: acesso pelo IP da máquina na rede local):

```bash
flask run --host 0.0.0.0
```

### Interface

- **Balão direito** — mensagens do usuário
- **Balão esquerdo** — respostas do assistente, divididas em:
  - **Resposta:** resposta direta e objetiva
  - **Tópicos relacionados:** outros assuntos presentes na documentação que podem ser úteis (omitido quando não há)
- **Fontes ▾** — seção colapsável abaixo de cada resposta com:
  - URL clicável (ou nome do arquivo TXT)
  - Percentual de similaridade com a pergunta
  - Data de coleta e última atualização
- **Botão lua/sol** (canto superior direito) — alterna entre tema claro e escuro (preferência salva no navegador)
- **Nova conversa** — reinicia o histórico da sessão

---

## Deploy em sandbox (Docker)

Para rodar o app em ambiente isolado, sem risco de contaminação ou acesso indevido ao sistema host:

### O que está protegido

| Proteção | Como | Resultado |
|---|---|---|
| Usuário não-root | `USER appuser` no Dockerfile | Processo não tem acesso root ao host |
| Sem capabilities | `cap_drop: [ALL]` | Não pode abrir portas privilegiadas, montar filesystems, etc. |
| Filesystem somente leitura | `read_only: true` | App não pode escrever fora dos volumes declarados |
| Sem escalada de privilégios | `no-new-privileges:true` | Binários setuid/setgid ignorados |
| Banco isolado na rede interna | `expose` em vez de `ports` no postgres | PostgreSQL não é acessível fora do Docker |
| App só exposto localmente | `127.0.0.1:5000:5000` | Não acessível por outros hosts da rede |
| Limite de recursos | `cpus: 1.0`, `memory: 512M` | Impede uso abusivo de CPU/memória |

### Pré-requisito: ajustar `.env` para o Ollama

Quando o app roda dentro do Docker, ele não consegue alcançar `localhost` do host. Altere no `.env`:

```bash
# Troque:
OLLAMA_BASE_URL=http://localhost:11434
# Por:
OLLAMA_BASE_URL=http://host.docker.internal:11434
```

### Subindo tudo com Docker

```bash
# Build e start (banco + app)
docker compose up -d --build

# Verificar status
docker compose ps

# Acessar logs do app
docker compose logs -f app
```

Acesse em: **http://localhost:5000**

> A ingestão de documentos (`ingest.py`) ainda deve ser executada **localmente** (fora do container), pois precisa acesso aos arquivos do sistema. O banco de dados é alcançado via `localhost:5432`.

### Parando tudo

```bash
docker compose down        # para e remove containers (dados preservados)
docker compose down -v     # apaga também os volumes (dados perdidos)
```

---

## Variáveis de ambiente

Todas definidas em `.env` (use `.env.example` como template):

| Variável | Padrão | Descrição |
|---|---|---|
| `DB_URL` | `postgresql+psycopg://raguser:ragpassword@localhost:5432/ragdb` | URL de conexão com o PostgreSQL |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | URL do servidor Ollama |
| `EMBED_MODEL` | `nomic-embed-text` | Modelo de embeddings |
| `CHAT_MODEL` | `gemma3n` | Modelo de chat |
| `COLLECTION_NAME` | `rag_docs` | Nome da coleção no pgvector |
| `SIMILARITY_THRESHOLD` | `0.5` | Score mínimo (0–1) para incluir um chunk na resposta |
| `FLASK_SECRET_KEY` | *(gerado automaticamente)* | Segredo das sessões Flask — **defina um valor fixo em produção** |

---

## Referência do CLI

```
python ingest.py [opções]

Opções:
  --url URL                     URL do site a ser crawleado (mesmo domínio, recursivo)
  --files FILE [FILE ...]        Arquivos TXT ou PDF a serem ingeridos
  --collection NOME             Nome da coleção no pgvector (padrão: valor de COLLECTION_NAME)
  --depth N                     Profundidade máxima do crawl (padrão: 3)
  --chunk-size N                Tamanho dos chunks em caracteres (padrão: 1000)
  --chunk-overlap N             Sobreposição entre chunks em caracteres (padrão: 200)
  --delay N                     Segundos de espera entre requisições durante o crawl (padrão: 10). Use 0 para desabilitar.
  -h, --help                    Exibe esta ajuda
```

Pelo menos um de `--url` ou `--files` deve ser fornecido.

---

## Arquitetura

```
┌─────────────────┐      ┌───────────────────────────────────────┐
│   ingest.py     │      │           rag_pipeline.py             │
│                 │      │                                       │
│  RecursiveUrl   │      │  LangGraph                            │
│  Loader         │      │  ┌──────────┐     ┌────────────────┐  │
│  TextLoader     │─────▶│  │ retrieve │────▶│    generate    │  │
│                 │      │  │ (PGVector│     │  (ChatOllama/  │  │
│  SHA-256 hash   │      │  │ score>0.5│     │   gemma3n)     │  │
│  (incremental)  │      │  └──────────┘     └────────────────┘  │
└────────┬────────┘      └───────────────────────────┬───────────┘
         │                                           │
         ▼                                           ▼
┌─────────────────┐      ┌───────────────┐  ┌───────────────────┐
│  PostgreSQL     │      │   app.py      │  │  index.html +     │
│  + pgvector     │◀─────│   Flask       │  │  chat.js          │
│                 │      │   /api/chat   │  │                   │
│  langchain_     │      │   /api/reset  │  │  tema claro/escuro│
│  pg_embedding   │      │   sessões     │  │  fontes colapsáv. │
└─────────────────┘      └───────────────┘  └───────────────────┘
```

### Fluxo de uma pergunta

1. Usuário digita a pergunta no browser
2. `chat.js` faz `POST /api/chat` com `{ "question": "..." }`
3. `app.py` recupera o histórico da sessão e chama `rag_pipeline.ask()`
4. Nó **retrieve**: busca os 10 chunks mais similares no pgvector, filtra os com score > 0.5, retorna os 5 melhores
5. Nó **generate**: monta o prompt com contexto + histórico e chama o Ollama (gemma3n)
6. Resposta retorna com `answer` (texto estruturado) e `sources` (lista com URL, score, datas)
7. `chat.js` renderiza a resposta e a seção de fontes colapsável

### Ingestão incremental

```
Para cada página/arquivo:
  SHA-256(conteúdo bruto)
       │
       ├─ hash igual ao armazenado  →  skip
       ├─ hash diferente            →  delete chunks antigos + reinsert (preserva ingested_at)
       └─ fonte nova                →  insert (ingested_at = updated_at = agora)
```
