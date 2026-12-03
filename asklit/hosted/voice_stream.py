"""Progressive voice playback for clients that opt in to newline-delimited JSON."""
import asyncio
import json
import time
from .voice_diagnostics import record

import anyio
from fastapi import HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

MEDIA_TYPE = "application/x-ndjson"


def voice_response(request, selection, finish, check_access):
    if not selection or MEDIA_TYPE not in request.headers.get("accept", ""):
        return finish()

    async def frames():
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        last_check = None

        def audio(data):
            nonlocal last_check
            if data is None:
                loop.call_soon_threadsafe(queue.put_nowait, {"audio_end": True})
                return
            now = time.monotonic()
            if last_check is None or now - last_check >= 0.5:
                check_access()
                last_check = now
            loop.call_soon_threadsafe(queue.put_nowait, {"audio": data})

        async def produce():
            try:
                result = await anyio.to_thread.run_sync(finish, audio)
                if isinstance(result, JSONResponse):
                    final = {"status": result.status_code, **json.loads(result.body)}
                else:
                    if last_check is not None:
                        result = {k: v for k, v in result.items() if k != "voice_audio"}
                    final = {"result": result}
            except HTTPException as exc:
                diagnostic_id = record("stream_failed", status=exc.status_code, error=type(exc).__name__)
                final = {"diagnostic_id": diagnostic_id, "status": exc.status_code, "detail": exc.detail, **({"code": exc.code} if hasattr(exc, "code") else {})}
            except Exception as exc:
                diagnostic_id = record("stream_failed", status=502, error=type(exc).__name__)
                final = {"diagnostic_id": diagnostic_id, "status": 502, "detail": "The voice reply was interrupted. Please try again."}
            await queue.put(final)

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(produce)
            while True:
                event = await queue.get()
                yield json.dumps(event, separators=(",", ":")) + "\n"
                if "result" in event or "status" in event:
                    break

    return StreamingResponse(frames(), media_type=MEDIA_TYPE, headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
