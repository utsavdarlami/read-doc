"""Health and pipeline status."""

from fastapi import APIRouter

from app import state
from app.api.deps import Admin
from app.pipeline import status

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/status")
def get_status(_: Admin):
    """The pipeline right now: results stream, queues, workers, dropped results, documents in progress or failed.
    Admins only: it names everyone's documents."""
    return status.snapshot(state.library, state.pipe.r)
