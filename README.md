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

Demo: put sample PDFs in `demo/`. Git ignores that folder. Create a project, then upload one with **Upload PDFs** or drop it onto the page.
