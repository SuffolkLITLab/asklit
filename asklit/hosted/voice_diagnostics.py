"""Content-free voice diagnostics. Never pass exception messages or request bodies."""
import json
import logging
import re
import uuid
from contextvars import ContextVar
from typing import Literal

from pydantic import BaseModel, ConfigDict

trace = ContextVar("voice_diagnostic_id", default=None)
logger = logging.getLogger("asklit.voice")
logger.setLevel(logging.INFO)


class BrowserFailure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["policy", "opening", "microphone", "worklet", "playback", "turn", "recognition", "other"]
    error: Literal["NotAllowedError", "NotFoundError", "NotReadableError", "SecurityError", "NotSupportedError", "AbortError", "TimeoutError", "NetworkError", "other"] = "other"


def record(event, *, diagnostic_id=None, target=None, preview=None, model=None,
           error=None, status=None, stage=None, elapsed_ms=None, usage_id=None,
           provider_status=None, provider_code=None, close_code=None):
    fields = {"event": event, "diagnostic_id": diagnostic_id or trace.get() or uuid.uuid4().hex}
    # Route parameters are untrusted, even when the request never authenticates.
    for key, value in (("target_id", target), ("usage_id", usage_id)):
        if value and re.fullmatch(r"[a-f0-9]{32}", str(value)):
            fields[key] = value
    fields.update({k: v for k, v in dict(preview=preview, model=model, error_type=error,
                  status=status, stage=stage, elapsed_ms=elapsed_ms,
                  provider_status=provider_status, provider_code=provider_code, close_code=close_code).items() if v is not None})
    level = logging.INFO if event in {"socket_accepted", "audio_received", "socket_closed", "socket_disconnected"} else logging.WARNING
    logger.log(level, "voice_diagnostic %s", json.dumps(fields, separators=(",", ":")))
    return fields["diagnostic_id"]
