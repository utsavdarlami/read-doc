# Paper Reader

A browser-based reader for research papers. You can open a PDF, see its layout blocks, highlight and underline it, write notes beside it, and jump between sections with an outline of the headings docling found. Search finds passages across a project by meaning and by keyword. Chatting with the paper comes later.

- `frontend/`: React, TypeScript and Vite. pdf.js draws the pages and handles text selection; layout blocks are drawn on top.
- `backend/`: FastAPI, docling and SQLite. A project holds PDFs. Uploading a PDF (`POST /projects/{id}/pdfs`) stores it and segments it in the background; `GET /pdfs/{id}/blocks` returns progress and the blocks stored so far. Block ids are `pdf:page:index` and never change. Annotations (`/pdfs/{id}/annotations`, `/annotations/{id}`) hold page rects plus the blocks they touch. Once segmented, a PDF is indexed for search with a local embedding model (EmbeddingGemma 2) plus SQLite FTS5; `GET /projects/{id}/search?q=` returns matching passages with their block ids.

## Run

```bash
# backend → http://localhost:8000 (the first run downloads the docling models and EmbeddingGemma 2, about 1.5 GB; a GPU is used when PyTorch sees one)
cd backend && uv sync && uv run uvicorn app:app --port 8000

# frontend → http://localhost:5173
cd frontend && npm install && npm run dev
```

Configuration: set `VITE_API_URL` for the frontend (default: port 8000 on the host the page was loaded from, so opening the app from another machine works) and `CORS_ORIGINS` (default `http://localhost:5173`) and `DATA_DIR` (default `backend/data/`, which holds `library.db` and `pdfs/`) for the backend.

Test: `cd backend && uv run pytest`

Agents: `backend/mcp_server.py` is an MCP server over the running backend, so Claude Code, the Claude Agent SDK or pi can list, read, search and quote the library, citing block ids, without opening the PDFs, and annotate it. Its read tools are `list_documents`, `outline`, `read` (paged), `get_blocks` (with context), `search` and `notes`; its write tools are `annotate` (highlights or underlines whole blocks, with an optional note), `edit_annotation` and `delete_annotation`, by the `#id` that `notes` shows. `.mcp.json` registers it for Claude Code sessions opened in this repo, which ask once to allow it. The script declares its own two dependencies (`mcp`, `httpx`), so it runs on a machine without the backend installed: on a laptop reaching the backend on another PC, set `PAPER_READER_API=http://that-pc:8000` before starting Claude Code. Outside this repo: `claude mcp add paper-reader -e PAPER_READER_API=http://that-pc:8000 -- uv run /path/to/backend/mcp_server.py`. Or serve it over HTTP from the PC, so the other machine needs nothing installed: `uv run backend/mcp_server.py --http --host <tailscale-ip> --allow-host <pc-name>` on the PC, then `claude mcp add --transport http paper-reader http://<pc-name>:8765/mcp` on the laptop. It has no login, so listen only on a private network such as Tailscale.

Demo: put sample PDFs in `demo/`. Git ignores that folder. Create a project, then upload one with **Upload PDFs** or drop it onto the page.
