"""Document Reader API: projects of PDFs, segmented once on upload with docling (by the worker, through Redis; see
app/pipeline/) and stored in SQLite. This process is the only writer to the database.

This module only assembles the app: logging, startup and shutdown, error handling, CORS and the routers in app/api.
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import pipeline, state
from app.api import annotations, auth, chats, documents, extract, projects, search, system
from app.api.deps import CORS_ORIGINS, current_user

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
    yield
    state.pipe.stop()


app = FastAPI(title="Document Reader API", lifespan=lifespan)


@app.middleware("http")
async def server_errors(request, call_next):
    """Turns a crash into a 500 the client can read. Registered before CORS so it runs inside it: Starlette's own
    error response skips the CORS headers, and the browser then reports a CORS failure instead of the error."""
    try:
        return await call_next(request)
    except Exception as e:
        logging.getLogger("uvicorn.error").exception("%s %s failed", request.method, request.url.path)
        return JSONResponse({"detail": f"Server error: {type(e).__name__}: {e}"}, status_code=500)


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
app.include_router(auth.router)
for module in (projects, documents, annotations, search, chats, extract):
    app.include_router(module.router, dependencies=[Depends(current_user)])
