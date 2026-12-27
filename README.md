# FolderMind

A document manager that AI assistants can search. Upload and organize files in a
React file explorer; Claude or another MCP client searches them by meaning and
keywords.

## How it works

- **client/**: React app laid out like VS Code: a folder tree (upload files or whole
  folders, rename, move, copy, delete) and tabs that preview Excel sheets.
- **server/**: FastAPI. Splits documents into chunks, embeds them with a local
  Ollama model and stores them in PostgreSQL with pgvector.
- **server/mcp_server.py**: MCP tools for AI assistants: `search_documents`
  (closest matches) and `count_test_cases` (exact count and list of spreadsheet
  rows). The same are available over HTTP at `POST /api/search` and
  `POST /api/count`.
- Excel files are cleaned on upload (header rows, merged cells) and saved row by
  row. `POST /api/rows` filters, counts and groups them by column (MCP tool
  `query_sheet_rows`), and `GET /api/files/{id}/sheet-report` shows what was
  detected in each sheet.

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
