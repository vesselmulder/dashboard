import asyncio
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity, get_current_identity_sse
from app.schemas.dashboard import DashboardLiveRead, DashboardSummaryRead
from app.services.dashboard_service import dashboard_service
from app.services.live_poller import live_poller

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryRead)
def get_dashboard_summary(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return dashboard_service.get_summary(db, current_user.id)


@router.get("/live", response_model=DashboardLiveRead)
def get_dashboard_live(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return dashboard_service.get_live(db, current_user.id)


@router.get("/live/stream")
async def dashboard_live_stream(current_user: CurrentUser = Depends(get_current_identity_sse)):
    """SSE endpoint com polling compartilhado por usuario."""
    queue = await live_poller.subscribe(current_user.id)

    async def event_generator():
        try:
            while True:
                try:
                    snapshot = await asyncio.wait_for(queue.get(), timeout=30)
                    yield f"data: {json.dumps(snapshot, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            await live_poller.unsubscribe(current_user.id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
