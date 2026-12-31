# Running FolderMind on a server

One Linux server with Docker runs everything: the app, PostgreSQL, Ollama and Caddy,
which adds HTTPS. Start with 4 CPUs, 16 GB of memory and 100 GB of disk; video and
speech are slow without a GPU.

## First time

1. Point a domain name at the server, and open only ports 80 and 443 (and SSH).
2. Copy the repository to the server, then `cp .env.example .env` and fill it in.
3. Build and start, then fetch the models:

```bash
docker compose up -d --build
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec app python -m search.reranker
docker compose exec app python -m search.pictures
docker compose exec app python -m search.speech
docker compose restart app
```

4. Open `https://your-domain`, and make the first account with the setup key. It is the
   admin, who adds everyone else under **Account**.

## Update

```bash
git pull
docker compose up -d --build
```

## Back up

The database and the files must be taken together. Keep copies on another machine, and
try restoring one.

```bash
docker compose exec -T db pg_dump -U postgres -Fc foldermind > foldermind.dump
docker compose cp app:/app/server/storage ./backup-storage
docker compose cp app:/app/projects ./backup-projects
```

## What differs from your own computer

- A project is uploaded from your computer, into My Space, or into Shared Space by an
  editor. Git history, `node_modules`, build folders and secret files are not kept.
- The MCP server does not work from another computer, as it reads the database itself.
  Assistants use the HTTP API with an API token.
- To bring data from another installation, restore its database dump and copy `storage/`
  and `projects/`. The database holds the paths of project files, so a project is best
  uploaded again.
