"""One authenticated voice turn over a browser WebSocket."""
import asyncio
import concurrent.futures
import json
import time
import uuid
from .voice_diagnostics import record, trace
from contextlib import suppress

import anyio
from fastapi import HTTPException, Request, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse

from .voice_pilots import NOVA, NOVA_ID, GEMINI, EXTENDED, PILOTS, live_input_rate


class LiveMicrophone:
    def __init__(self):
        self.model = NOVA
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        self.stopped = concurrent.futures.Future()
        self.check_access = None
        self.audio_end_events = False
        self.size = 0
        self.ended = False

    def feed(self, data):
        self.size += len(data)
        limit = 30 * 2 * live_input_rate(self.model)
        if self.ended or not 256 <= len(data) <= 16384 or len(data) % 2 or self.size > limit:
            raise ValueError("Invalid microphone audio")
        self.queue.put_nowait(data)

    def end(self):
        if self.ended:
            raise ValueError("Microphone already finished")
        self.ended = True
        self.queue.put_nowait(None)

    async def blocks(self):
        # The provider runs on the turn worker's event loop.
        next_check = time.monotonic() + 1
        while True:
            read = asyncio.run_coroutine_threadsafe(self.queue.get(), self.loop)
            chunk = await asyncio.wrap_future(read)
            if chunk is None:
                break
            if self.check_access and time.monotonic() >= next_check:
                try:
                    self.check_access()
                except Exception:
                    self.loop.call_soon_threadsafe(self.stop)
                    raise
                next_check = time.monotonic() + 1
            yield chunk

    def stop(self):
        if not self.stopped.done():
            self.stopped.set_result(None)

    async def run(self, operation):
        if self.stopped.done():
            operation.close()
            raise HTTPException(409, "Voice stopped.")
        task = asyncio.create_task(operation)
        stop = asyncio.wrap_future(self.stopped)
        try:
            await asyncio.wait((task, stop), return_when=asyncio.FIRST_COMPLETED)
            if stop.done():
                raise HTTPException(409, "Voice stopped.")
            return task.result()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def require_live_model(microphone, selection):
    model = {NOVA_ID: NOVA, EXTENDED: GEMINI}.get(selection[0], selection[0])
    if microphone is not None and microphone.model != model:
        raise HTTPException(403, "The selected voice model changed. Start voice again.")


async def live_socket(socket, settings, schema, answer, target, *, preview=False):
    diagnostic_id = uuid.uuid4().hex
    started = time.monotonic()
    stage = "origin"
    def log(event, **fields):
        record(event, diagnostic_id=diagnostic_id, target=target, preview=preview,
               stage=stage, elapsed_ms=int((time.monotonic() - started) * 1000), **fields)

    origin = socket.headers.get("origin", "")
    scheme = "https" if socket.url.scheme == "wss" else "http"
    allowed = {settings.base_url.rstrip("/"), f"{scheme}://{socket.url.netloc}"}
    if not preview:
        allowed.update(settings.origins)
    if origin not in allowed:
        log("socket_rejected", status=403)
        await socket.close(code=1008)
        return
    await socket.accept()
    marker = trace.set(diagnostic_id)
    mic = LiveMicrophone()
    stage = "header"
    log("socket_accepted")

    async def receive_audio():
        # Keep watching for Stop/disconnect after the microphone is released.
        deadline = asyncio.get_running_loop().time() + 32
        try:
            while True:
                async with asyncio.timeout_at(None if mic.ended else deadline):
                    frame = await socket.receive()
                if frame["type"] == "websocket.disconnect":
                    log("socket_disconnected", status=frame.get("code"))
                    break
                if frame.get("bytes") is not None:
                    mic.feed(frame["bytes"])
                elif frame.get("text") == "end":
                    mic.end()
                else:
                    raise ValueError("Invalid microphone frame")
        except (ValueError, TimeoutError) as exc:
            log("microphone_failed", error=type(exc).__name__)
            raise
        finally:
            mic.stop()

    receiver = None
    try:
        async with asyncio.timeout(12):
            header = await socket.receive_text()
            if len(header.encode()) > 512000:
                raise ValueError("Turn header is too large")
            start = json.loads(header)
            if not isinstance(start, dict) or not isinstance(start.get("body"), dict):
                raise ValueError("Invalid turn header")
            # Existing Nova clients omit the model and stream 16 kHz PCM.
            mic.model = start.get("voice_model", NOVA)
            if mic.model not in PILOTS:
                raise ValueError("Unknown microphone model")
            body = schema.model_validate({**start["body"], "voice": True}, context={"microphone": True})
            if body.voice_input is not None or body.message:
                raise ValueError("Send microphone samples as binary frames")
            headers = [(k, v) for k, v in socket.scope["headers"]
                       if k not in (b"authorization", b"x-csrf-token", b"accept")]
            mic.audio_end_events = start.get("audio_end_events") is True
            credential = start.get("csrf" if preview else "token", "")
            if not isinstance(credential, str) or len(credential) > 1024:
                raise ValueError("Invalid credentials")
            headers.append((b"x-csrf-token", credential.encode()) if preview else
                           (b"authorization", b"Bearer " + credential.encode()))
            headers.append((b"accept", b"application/x-ndjson"))
            request = Request({**socket.scope, "type": "http", "scheme": scheme, "method": "POST", "headers": headers})
            stage = "first_audio"
            first = await socket.receive()
            if first["type"] == "websocket.disconnect":
                log("socket_disconnected")
                return
            mic.feed(first.get("bytes") or b"")
        receiver = asyncio.create_task(receive_audio())
        stage = "answer"
        log("audio_received", model=mic.model)
        response = await anyio.to_thread.run_sync(answer, target, body, request, mic)
        stage = "response"
        if isinstance(response, StreamingResponse):
            async for line in response.body_iterator:
                if not mic.stopped.done():
                    try:
                        await socket.send_text(line)
                    except (WebSocketDisconnect, OSError):
                        mic.stop()
        elif isinstance(response, JSONResponse):
            if response.status_code >= 400:
                log("socket_failed", status=response.status_code)
            await socket.send_json({"status": response.status_code, "diagnostic_id": diagnostic_id, **json.loads(response.body)})
        else:
            await socket.send_json({"result": response})
    except (WebSocketDisconnect, OSError) as exc:
        log("socket_disconnected", error=type(exc).__name__)
    except (ValueError, KeyError, TimeoutError) as exc:
        log("socket_failed", error=type(exc).__name__, status=422)
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.send_json({"status": 422, "diagnostic_id": diagnostic_id, "detail": "Invalid or expired live microphone turn."})
    except HTTPException as exc:
        log("socket_failed", error=type(exc).__name__, status=exc.status_code)
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.send_json({"status": exc.status_code, "diagnostic_id": diagnostic_id, "detail": exc.detail, **({"code": exc.code} if hasattr(exc, "code") else {})})
    except Exception as exc:
        log("socket_failed", error=type(exc).__name__, status=500)
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.send_json({"status": 500, "diagnostic_id": diagnostic_id, "detail": "Voice was interrupted. Please try again."})
    finally:
        log("socket_closed")
        trace.reset(marker)
        mic.stop()
        if receiver:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.close()
