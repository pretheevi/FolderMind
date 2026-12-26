# FolderMind

A document manager that AI assistants can search. Upload and organize files in a
React file explorer; Claude or another MCP client searches them by meaning and
keywords.

## How it works

- **client/**: React file explorer (upload files or whole folders, rename, move, copy, delete).
- **server/**: FastAPI. Splits documents into chunks, embeds them with a local
  Ollama model and stores them in PostgreSQL with pgvector.
- **server/mcp_server.py**: MCP tools for AI assistants: `search_documents`
  (closest matches) and `count_test_cases` (exact count and list of spreadsheet
  rows). The same are available over HTTP at `POST /api/search` and
  `POST /api/count`.

The server has no chat model. The AI assistant writes the answer from the
matching text.

## Run

Needs PostgreSQL with pgvector (tables `folders`, `files`, `document_chunks`
already created) and Ollama with `nomic-embed-text`.

Create `server/.env` with `DATABASE_URL=...`, then:

```powershell
cd server; .\venv\Scripts\fastapi.exe dev main.py
```

```powershell
cd client; npm install; npm run dev
```

Demo it with made-up documents only.
