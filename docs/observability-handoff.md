# Observability & tracing — handoff

**Status:** nothing implemented yet; this document is the plan
**Audience:** whoever picks this up next (including future me)
**Scope:** logging, request/job tracing, failure visibility, and host resource monitoring for Document Reader
**Verified against:** `560d01c` (backend `backend/`, frontend `frontend/`)
**Environment:** Fedora 43, GNOME 49 (Wayland), 16 cores, 15 GiB RAM, NVIDIA GTX 1660 (6 GiB VRAM)

---

## TL;DR

The app has **no observability layer at all** — no request ids, no logging configuration, no job
records, no `/metrics`. The only evidence a PDF was processed is `pdfs.done` (an integer) and
`pdfs.error` (a single overwritten string).

The important nuance: **request tracing is the wrong primary tool here.** The expensive work
(docling segmentation, embedding) happens in a fire-and-forget daemon thread *after* the HTTP
response. What's needed is **job tracing keyed by `pdf_id`**.

Do these, in order:

1. **Phase 0 (≈30 min):** turn logging on, add request ids, install `py-spy`. No schema change.
2. **Phase 1 (≈2 h):** add a `jobs` table and instrument `segment()` / `retrieval.index()`. This is
   the phase that actually pays off.
3. **Phase 2 (≈half day, optional):** `/metrics` + host tooling (`btop`, `nvtop`) if you want graphs.
4. **Phase 3 (later, when chat lands):** OpenTelemetry + Langfuse, mirroring the sibling `labUAH`
   project. Nothing here is needed for that today.

---

## 1. How the app works today

```
frontend (Vite, :5173)                backend (uvicorn, :8000)                SQLite + disk
  frontend/src/api.ts:37  ──fetch──▶  FastAPI app.py
                                        ├─ Depends(connection)  → one sqlite conn per request
                                        ├─ POST /projects/{id}/pdfs
                                        │    ├─ store PDF, insert pdfs row (done=0)
                                        │    └─ segmenter.start()  ──────────▶ threading.Thread(daemon=True)
                                        │                                          ├─ docling, 10 pages per chunk,
                                        │                                          │   behind a single global _lock
                                        │                                          └─ retrieval.index() embeddings,
                                        │                                              same _lock
                                        └─ GET /pdfs/{id}/blocks  ← client polls here for progress
```

Key properties that shape every observability decision:

| Property | Where | Consequence |
|---|---|---|
| Segmentation runs in a `daemon=True` thread | `backend/segmenter.py:76` | Work dies with the process; no queue, no retry, no record of when it started |
| One global `threading.Lock` shared by docling **and** the embedder | `backend/segmenter.py:17-18`, `69`, `retrieval.py:122` | All GPU work is serialised; wait time is invisible |
| Embeddings are local: EmbeddingGemma 2, fp32, `DIM=256`, `batch_size=4` | `backend/retrieval.py:20-21, 50-56` | Memory-sensitive on 6 GiB VRAM (see the OOM comment at `retrieval.py:52`) |
| SQLite with WAL | `backend/db.py:77` | Threads can write while requests read; safe place to record jobs |
| Restart resumption via `pdfs.done < pdfs.pages AND error IS NULL` | `backend/db.py:148-150`, `app.py:27-28` | An interrupted job is restarted but never *recorded* as interrupted |
| No containerisation | `README.md` "Run" | Host monitoring is per-process, not per-container |

---

## 2. What exists today

| Capability | Status | Evidence |
|---|---|---|
| Request ids | **none** | no middleware except CORS (`app.py:34-39`); frontend `api.ts:37` sends no id |
| Logging configuration | **none** | `grep basicConfig\|dictConfig\|addHandler` → no matches; `retrieval.py:28` gets a bare stdlib logger with no handler, so only WARNING+ reaches stderr, unformatted |
| Structured logs | **none** | plain `logging` strings, no `pdf_id`, no durations |
| Job/step tracing | **none** | `pdfs.done` + `pdfs.error` only (`db.py:20-21`) |
| Error tracking (Sentry/GlitchTip) | **none** | exceptions are stringified into `pdfs.error` (`segmenter.py:64-67`) and lost |
| OpenTelemetry / Langfuse | **none** | no LLM in this project yet ("Chatting with the paper comes later") |
| `/metrics` | **none** | no Prometheus instrumentation |
| Host monitoring | user decision: `btop` (+ `nvtop` for GPU) | see §5 |

Known blind spots this causes:

1. **"Which PDF is slow?"** — unanswerable. Only the current `done` counter survives.
2. **"Did docling or the embedder eat the time?"** — unanswerable. Both are serialised under the same lock.
3. **"Did a crash lose work?"** — the app resumes, but nothing records that it happened or how much was re-done.
4. **"Why did it fail?"** — one string, clobbered by the next attempt; no timestamp, no page number, no stack trace in any log.
5. **"Is search slow?"** — no latency data at all.

---

## 3. What to measure

Design target: every row below should be answerable with one query or one command.

| Metric | Definition | Why it matters |
|---|---|---|
| `upload_to_done_ms` | time from `POST /pdfs` to `done == pages` | the number a user feels |
| `pages_per_second` | pages segmented / docling wall time | capacity planning, "is this 200-page paper normal?" |
| `chunk_ms` | per 10-page chunk, convert + store | finds the pathological chunk (huge tables, scanned pages) |
| `lock_wait_ms` | time waiting on `_lock` before a chunk starts | separates "GPU busy" from "GPU slow" |
| `embed_ms`, `chunks_embedded` | time in `retrieval.index()` | docling vs embedding attribution |
| `jobs_failed`, `last_error` | count + most recent text | the thing you actually alert on |
| `search_ms` | p50/p95 of `GET /projects/{id}/search` | embedding query + brute-force scan (`retrieval.py:134`) is the next thing to slow down |
| `vram_peak_mib`, `gpu_util` | from NVML | docling + EmbGemma share 6 GiB and already OOM'd once |
| `rss_mib`, `cpu_pct` | process-level | the btop layer; context for the above |

---

## 4. Architecture of the fix

```
                   ┌──────────── telemetry.py ────────────┐
                   │ logging config + request_id ContextVar│
                   └───────────────┬──────────────────────┘
                                   │
frontend ──X-Request-ID──▶ ASGI middleware ──▶ route ──[pdf_id]──▶ jobs table
   api.ts:37                sets contextvar       │                    ▲
                                                   │                   │
                                    segmenter thread ──────────────────┘
                                    (contextvar does NOT cross threads:
                                     pass pdf_id explicitly)
```

Two independent correlation keys, deliberately:

- **`request_id`** — for cheap HTTP endpoints, 4xx/5xx, and CORS/upload failures. Lives in logs only.
- **`pdf_id`** — for the expensive background job. Lives in the `jobs` table and in every log line
  emitted by `segmenter.py` / `retrieval.py`.

Do not try to make one key do both. The thread boundary makes that a losing battle, and `pdf_id`
is the id a user can point at ("this paper is stuck").

---

## 5. Host-level tooling (the `btop` layer)

The decision for now is `btop`; that is the right call for a single dev box. Recommended set:

```bash
sudo dnf install -y btop nvtop lm_sensors sqlite
sudo sensors-detect --auto        # temps for btop
```

| Tool | Answers | Cost |
|---|---|---|
| `btop` | CPU/RAM/disk/net, per-process tree, temps; GPU panel via NVML | ~0.1–0.5 % CPU |
| `nvtop` | **per-process VRAM + SM util** — the important one for docling/EmbGemma | minimal |
| `nvidia-smi dmon -s pucvmet` | streaming power/util/clocks/VRAM/temp | minimal |
| `pidstat -t -p <pid> 1` (`sysstat`) | per-**thread** CPU — find the segmenter thread | minimal |
| `py-spy` | live stack dump / flame graph of a stuck job | sampling, low |

`py-spy` deserves special mention because it directly solves blind spot #2 — a thread stuck in
docling shows up immediately:

```bash
uv tool install py-spy        # or: pipx install py-spy
sudo py-spy dump --pid $(pgrep -f 'uvicorn app:app')
sudo py-spy top  --pid $(pgrep -f 'uvicorn app:app')
sudo py-spy record -o seg.svg --pid <pid> --duration 30 --threads
```

If you want cgroup accounting and a hard RAM ceiling on the dev box (protects the desktop from a
runaway embedding batch):

```bash
systemd-run --user --scope --unit=paper-reader -p MemoryMax=10G \
  uv run uvicorn app:app --port 8000
systemd-cgtop -m          # this unit's CPU + memory
```

Not recommended for now: Netdata, Prometheus, Grafana. They're fine tools, but for one developer
and one SQLite file they're more moving parts than signal. Revisit at Phase 2 or when a second
machine appears.

---

## 6. Plan

### Phase 0 — see something (≈30 min, no schema change)

- [ ] `backend/telemetry.py`: `configure()` for root logging + `request_id` `ContextVar` + a
      `logging.Filter` that stamps `req=` and `pdf=` on every record.
- [ ] ASGI middleware: accept/emit `X-Request-ID`, set the contextvar, never raise.
- [ ] `app.py`: call `configure()` before the `FastAPI(...)` construction; `app.add_middleware(RequestID)`.
- [ ] `frontend/src/api.ts:37`: generate `crypto.randomUUID()` per call, send `X-Request-ID`.
- [ ] Configure the root logger; the existing `logging.getLogger(__name__)` in `retrieval.py:28` then
      propagates to it with no change at that line. At call sites, pass
      `extra={"pdf_id": pdf_id}` so `pdf=` is filled in.
- [ ] `py-spy` available.

**Acceptance:** a failing upload produces one log line containing a request id, and the same id is
returned in the response header; a stuck segmentation can be diagnosed with `py-spy dump` in under
a minute.

### Phase 1 — job tracing (≈2 h, the payoff)

- [ ] Add `jobs` table to `SCHEMA` in `db.py` (safe migration: `SCHEMA` runs `CREATE TABLE IF NOT
      EXISTS` on every `Library.init()`).
- [ ] `JobRepo` with `start` / `chunk` / `finish` / `fail` / `interrupt_running`.
- [ ] Instrument `segment()`: one job row per attempt; per-chunk `convert_ms`, `lock_wait_ms`,
      pages, and block count appended as JSON detail; `finish` on success, `fail` with the exception
      text and page range on error.
- [ ] Instrument `retrieval.index()` as a child `kind='index'` job (or fields on the same job) with
      `embed_ms` and `chunks_embedded`.
- [ ] On startup, mark any `status='running'` rows as `interrupted` (they cannot still be running —
      the process that owned them is gone).
- [ ] Keep the existing contract: `pdfs.done` and `pdfs.error` must behave exactly as today
      (`backend/test_app.py:100-125` asserts a retry after `"model crashed"` resumes at page 3).

**Acceptance:** these questions are answerable with SQL:

- Upload a 40-page PDF → how long did it take, docling vs embedding?
- Which chunk is slowest, and how long did it wait for the GPU lock?
- Did the last restart interrupt work, and how many pages were redone?

### Phase 2 — optional graphs

- [ ] `prometheus-fastapi-instrumentator` → `/metrics` (request count, latency histogram).
- [ ] Two or three custom metrics: `segment_jobs_total{status}`, `segment_pages_total`,
      `segment_chunk_seconds` histogram, `embed_seconds` histogram.
- [ ] Only then consider a scrape target. `curl -s localhost:8000/metrics | grep segment_` is
      already useful without any server.

### Phase 3 — when chat / LLM lands

- [ ] `opentelemetry-sdk` + `opentelemetry-instrumentation-fastapi`, OTLP export.
- [ ] `openinference-instrumentation-*` for the model calls, Langfuse as the backend — the working
      reference implementation is `labUAH/backend/observability.py` (v4 SDK, `propagate_attributes`,
      `flush` on shutdown, best-effort so tracing never breaks a request).
- [ ] Propagate `traceparent` from the browser so a chat turn and its job are one trace.

---

## 7. Implementation sketches

These are sketches, not applied patches. Keep the repo's existing style: module docstrings, terse
inline comments, `# ponytail:` notes for deliberate shortcuts.

### 7.1 `backend/telemetry.py` (new)

```python
"""Request ids and log formatting, in one place: import `configure` before anything logs."""

import contextvars
import logging
import re
import uuid

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def pick(value: str | None) -> str:
    """Honour a sane caller id, otherwise mint one. Mirrors plan_trace.py in the sibling project."""
    return value if value and _ID.fullmatch(value) else uuid.uuid4().hex[:12]


class _Stamp(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get() or "-"
        record.pdf_id = getattr(record, "pdf_id", "-")   # threads must pass extra={"pdf_id": ...}
        return True


def configure() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s req=%(request_id)s pdf=%(pdf_id)s %(name)s: %(message)s"))
    handler.addFilter(_Stamp())
    root = logging.getLogger()
    if not root.handlers:      # uvicorn installs its own; don't fight it
        root.addHandler(handler)
    root.setLevel(logging.INFO)
```

### 7.2 Middleware (raw ASGI, not `BaseHTTPMiddleware`)

`BaseHTTPMiddleware` has known issues carrying contextvars into background tasks; a raw ASGI
middleware is both shorter and safer.

```python
class RequestID:
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode()
        rid = pick(incoming)
        token = request_id.set(rid)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id.reset(token)
```

### 7.3 `backend/db.py` — jobs table

Append to `SCHEMA` (this is the whole migration):

```sql
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,                       -- segment | index
  pdf_id INTEGER REFERENCES pdfs(id),
  attempt INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'running',   -- running | ok | error | interrupted
  started TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished TEXT,
  pages INTEGER,
  chunks INTEGER,
  lock_wait_ms REAL,
  detail TEXT                               -- JSON: per-chunk timings, error text
);
CREATE INDEX IF NOT EXISTS jobs_pdf ON jobs(pdf_id, id DESC);
```

`JobRepo` methods: `start(kind, pdf_id) -> int`, `chunk(job_id, **fields)` (append to `detail`),
`finish(job_id, **fields)`, `fail(job_id, error)`, `interrupt_running()`.
All writes wrapped by the caller in `with con:` like every other repo.

### 7.4 `backend/segmenter.py` — instrumentation points

Only four places change; the sequencing stays identical:

```python
waited = time.monotonic()
with _lock:
    lock_wait_ms = (time.monotonic() - waited) * 1000   # ← the number nothing records today
    t0 = time.monotonic()
    doc = converter().convert(...).document
    convert_ms = (time.monotonic() - t0) * 1000
```

- before the loop: `job_id = JobRepo(con).start("segment", pdf_id)`
- per chunk: `jobs.chunk(job_id, pages=end-start+1, convert_ms=..., lock_wait_ms=...)`
- on success: index pass records `embed_ms` + `chunks_embedded`, then `jobs.finish(...)`
- in the existing `except` (`segmenter.py:64`): `jobs.fail(job_id, str(e))` **in addition to**
  `pdfs.set_error(...)` — do not replace it, tests assert on `pdfs.error`.

### 7.5 `frontend/src/api.ts:37` — one line

`api.ts` is the single `fetch` choke point, so:

```ts
headers: { ...init?.headers, "X-Request-ID": crypto.randomUUID() },
```

and log it to the console on non-2xx so a user-reported failure maps to a backend log line.

### 7.6 Optional `/metrics`

```python
from prometheus_fastapi_instrumentator import Instrumentator
Instrumentator().instrument(app).expose(app)   # /metrics
```

Add gauges/counters in `segmenter` next to the job writes. Skip until Phase 2.

---

## 8. Verification recipes

```bash
# job history, newest first, with duration in seconds
sqlite3 backend/data/library.db \
 "select id,kind,pdf_id,status,round((julianday(finished)-julianday(started))*86400,1) s,
         lock_wait_ms from jobs order by id desc limit 10;"

# slowest chunks, if detail is JSON {"chunks":[{"pages":10,"convert_ms":8123,...}]}
sqlite3 backend/data/library.db "select pdf_id, detail from jobs where status='ok' order by id desc limit 3;"

# is the GPU lock the bottleneck? compare lock_wait_ms against convert_ms
# did a restart lose work?
sqlite3 backend/data/library.db "select id,pdf_id,started from jobs where status='interrupted';"

# live: what is the segmenter thread doing right now
sudo py-spy dump --pid $(pgrep -f 'uvicorn app:app')

# live: GPU holders (docling vs embedder) and their VRAM
nvtop

# request id round trip
curl -si -X POST localhost:8000/projects -H 'content-type: application/json' \
  -d '{"name":"x"}' -H 'X-Request-ID: handoff-check' | grep -i x-request-id
```

---

## 9. Pitfalls and constraints

- **Contextvars do not cross `threading.Thread`.** `segmenter.start()` must pass `pdf_id` (and the
  request id, if you want it) as arguments, or log lines from the job will show `req=-`.
- **Keep `pdfs.done` / `pdfs.error` semantics.** `test_app.py` asserts on both, including the
  `"model crashed"` retry path. Job rows are additive; they must not change control flow.
- **One lock, two workloads.** `lock_wait_ms` is the whole point: without it, a slow embed pass is
  indistinguishable from slow docling.
- **Daemon threads.** A `kill -9` leaves rows at `status='running'`; that's why startup must call
  `interrupt_running()`. Don't try to make these durable jobs without a real queue.
- **6 GiB VRAM.** `retrieval.py:52` already documents an OOM with larger batches. Any dashboard
  should include VRAM so a regression is visible before it becomes `CUDA out of memory`.
- **SQLite writes.** WAL is on (`db.py:77`) and `timeout=30`, so job writes from the segmenter
  thread are fine, but keep them short and inside `with con:`.
- **No auth.** CORS defaults to `http://localhost:5173`; don't add a jobs endpoint that leaks file
  names beyond localhost without revisiting that.
- **Don't add a collector yet.** `btop` + SQL is sufficient until there is a second machine or a
  real user.

---

## 10. Out of scope / open questions

- Retention: prune `jobs` older than ~30 days? (a `DELETE` on startup is enough)
- Expose jobs over HTTP (`GET /pdfs/{id}/jobs`) for a UI spinner with stages? Cheap once the table
  exists; decide when the frontend wants more than `done`/`pages`.
- Instrument `search` latency? Only if search starts feeling slow — it's brute force over the
  project's vectors (`retrieval.py:134`).
- Full OTel: worth it only once chat / model calls exist (Phase 3).
- Multi-user or multi-process (`uvicorn --workers N`): would invalidate the single `_lock` and the
  daemon-thread model. If that day comes, replace the thread with a task queue first; tracing
  follows from there.

---

## 11. References

- PSI (`/proc/pressure/*`) — the modern "am I actually constrained" signal
- `systemd-run --scope` + `systemd-cgtop` — per-unit CPU/memory accounting
- `py-spy` — <https://github.com/benfred/py-spy>
- `prometheus-fastapi-instrumentator` — <https://github.com/trallnag/prometheus-fastapi-instrumentator>
- OpenTelemetry Python — <https://opentelemetry.io/docs/languages/python/>
- Langfuse v4 SDK — reference implementation in the sibling project `labUAH/backend/observability.py`
