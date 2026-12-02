"""Chat endpoints: JSON answer and Server-Sent-Events streaming."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.api.deps import Authorized, get_rag
from app.api.schemas import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["chat"], dependencies=[Authorized])


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, rag=Depends(get_rag)):
    try:
        result = await run_in_threadpool(
            rag.answer, req.question, req.department,
            [m.model_dump() for m in req.history], req.content_types)
    except Exception as e:
        logger.exception("Chat failed")
        raise HTTPException(503, f"Assistant unavailable: {type(e).__name__}: {e}") from e
    return result.to_dict()


@router.post("/chat/stream")
def chat_stream(req: ChatRequest, rag=Depends(get_rag)):
    """
    SSE stream. Events (each line 'data: {json}'):
      {"type":"meta", "department":..., "standalone_question":...}
      {"type":"token","content":"..."}  (many)
      {"type":"done", "sources":[...], "timings":{...}}
      {"type":"error","message":"..."}  (on failure)
    """
    def events():
        try:
            for ev in rag.stream(req.question, req.department,
                                 [m.model_dump() for m in req.history], req.content_types):
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.exception("Stream failed")
            yield f"data: {json.dumps({'type': 'error', 'message': f'{type(e).__name__}: {e}'})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})