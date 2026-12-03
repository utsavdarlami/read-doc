"""Document Reader API: projects of PDFs, segmented once on upload with docling (by the worker, through Redis; see
app/pipeline/) and stored in SQLite. This process is the only writer to the database.

This module only assembles the app: logging, startup and shutdown, error handling, CORS and the routers: one per feature in app/features/,
plus /health and /status from app/pipeline/.
"""

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import pipeline, state
from app.access import current_user
from app.core.http import CORS_ORIGINS
from app.core.ids import new_id
from app.features.accounts import guests
from app.features.accounts import routes as accounts
from app.features.annotations import routes as annotations
from app.features.ask import routes as ask
from app.features.documents import routes as documents
from app.features.extract import routes as extract
from app.features.projects import routes as projects
from app.features.search import routes as search
from app.limits import BodyLimit
from app.pipeline import routes as system

# Our own loggers (pipeline, results, scheduler, ...) print through the root logger, like the workers do. uvicorn's
# loggers keep their own handlers; its access log skips the healthcheck, which Docker calls every 30 s.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(name)s %(levelname)s %(message)s"
)
logging.getLogger("uvicorn.access").addFilter(lambda record: "/health " not in record.getMessage())


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.library.init()
    state.pipe = pipeline.create(state.library)
    # Saves results from the workers, and re-enqueues unfinished or unindexed PDFs (now and on a timer): ones
    # interrupted by a restart, segmented before search existed, or indexed with a previous model.
    state.pipe.start()
    stop = threading.Event()
    sweeper = threading.Thread(target=guests.sweep_until, args=(stop,), name="guests", daemon=True)
    sweeper.start()
    yield
    stop.set()
    sweeper.join(timeout=10)
    state.pipe.stop()


# The API's own documentation says how the server works inside, so it's only there when asked for (docs/development.md).
docs = {} if os.environ.get("API_DOCS") == "1" else {"openapi_url": None, "docs_url": None, "redoc_url": None}
app = FastAPI(title="Document Reader API", lifespan=lifespan, **docs)
app.add_middleware(BodyLimit)  # first, so innermost: its 413 goes out through the handlers below, CORS headers included


@app.middleware("http")
async def server_errors(request, call_next):
    """Turns a crash into a 500 the client can read. It says nothing about the crash itself, which could name files or
    other people's documents: a reference in the message finds the traceback in the log. Registered before CORS so it
    runs inside it: Starlette's own error response skips the CORS headers, and the browser then reports a CORS failure
    instead of the error."""
    try:
        return await call_next(request)
    except Exception:
        ref = new_id()
        logging.getLogger("uvicorn.error").exception("%s %s failed (ref %s)", request.method, request.url.path, ref)
        return JSONResponse({"detail": f"Something went wrong on the server (ref {ref})."}, status_code=500)


# The app in development (Vite on :5173) calls this from another port; credentials carry its sign-in cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Open: /health, signing in, and the account routes (which ask for the user themselves). Everything else needs a
# signed-in user, here as well as in each route, so a route that forgets to ask is still closed.
app.include_router(system.router)
app.include_router(accounts.router)
app.include_router(guests.router)
for module in (projects, documents, annotations, search, ask, extract):
    app.include_router(module.router, dependencies=[Depends(current_user)])
