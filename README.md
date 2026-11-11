# Paper Reader

A browser-based reader for research papers. You can open a PDF, see its layout blocks, highlight and underline it, write notes beside it, and jump between sections with an outline of the headings docling found. Chatting with the paper comes later.

- `frontend/`: React, TypeScript and Vite. pdf.js draws the pages and handles text selection; layout blocks are drawn on top.
- `backend/`: FastAPI, docling and SQLite. A project holds PDFs. Uploading a PDF (`POST /projects/{id}/pdfs`) stores it and segments it in the background; `GET /pdfs/{id}/blocks` returns progress and the blocks stored so far. Block ids are `pdf:page:index` and never change. Annotations (`/pdfs/{id}/annotations`, `/annotations/{id}`) hold page rects plus the blocks they touch.

## Run

```bash
# backend → http://localhost:8000 (first request loads the docling models, so it is slow)
cd backend && uv sync && uv run uvicorn app:app --port 8000

# frontend → http://localhost:5173
cd frontend && npm install && npm run dev
```

Configuration: set `VITE_API_URL` for the frontend (default `http://localhost:8000`) and `CORS_ORIGINS` (default `http://localhost:5173`) and `DATA_DIR` (default `backend/data/`, which holds `library.db` and `pdfs/`) for the backend.

Test: `cd backend && uv run pytest`

Demo: put sample PDFs in `demo/`. Git ignores that folder. Create a project, then upload one with **Upload PDFs** or drop it onto the page.
