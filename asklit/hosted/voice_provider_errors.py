"""Safe provider failure categories; never retain provider messages or close reasons."""
from fastapi import HTTPException

_CODES = {"UNAUTHENTICATED", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "UNAVAILABLE",
          "INTERNAL", "DEADLINE_EXCEEDED", "FAILED_PRECONDITION", "INVALID_ARGUMENT"}


class ProviderFailure(ValueError):
    def __init__(self, event, stage):
        super().__init__("Voice provider rejected the request")
        detail = event.get("error", {})
        detail = detail if isinstance(detail, dict) else {}
        value = detail.get("code")
        self.provider_status = value if type(value) is int and 100 <= value <= 599 else None
        value = detail.get("status")
        self.provider_code = value if isinstance(value, str) and value in _CODES else None
        self.stage = stage


def fields(exc):
    status = getattr(exc, "provider_status", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    status = status if type(status) is int and 100 <= status <= 599 else None
    code = getattr(exc, "provider_code", None)
    code = code if isinstance(code, str) and code in _CODES else None
    # Live providers also communicate failures in WebSocket close reasons.
    # Classify known signals locally; never retain or log the reason itself.
    reason = getattr(getattr(exc, "rcvd", None), "reason", "")
    reason = reason[:8192].lower() if isinstance(reason, str) else ""
    if code is None:
        signals = {
            "RESOURCE_EXHAUSTED": ("resource_exhausted", "quota", "rate limit", "too many requests"),
            "UNAUTHENTICATED": ("unauthenticated", "api key not valid", "invalid api key"),
            "PERMISSION_DENIED": ("permission_denied", "permission denied"),
            "UNAVAILABLE": ("unavailable", "overloaded"),
            "FAILED_PRECONDITION": ("failed_precondition", "billing"),
        }
        code = next((name for name, words in signals.items() if any(word in reason for word in words)), None)
    close = getattr(getattr(exc, "rcvd", None), "code", None)
    close = close if type(close) is int and 1000 <= close <= 4999 else None
    return dict(provider_status=status, provider_code=code, close_code=close)


def user_error(exc):
    info = fields(exc)
    status, code = info["provider_status"], info["provider_code"]
    if status == 429 or code == "RESOURCE_EXHAUSTED":
        category, message = "quota", "The voice provider's quota or spending limit was reached. Try later or contact the AskLit administrator."
    elif status in (401, 403) or code in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
        category, message = "authorization", "The voice provider could not authorize this request. Contact the AskLit administrator."
    elif status in (500, 502, 503, 504) or code in ("UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED") or isinstance(exc, (TimeoutError, OSError)):
        category, message = "unavailable", "The voice provider is temporarily unavailable. Please start voice again."
    elif status == 400 or code in ("FAILED_PRECONDITION", "INVALID_ARGUMENT"):
        category, message = "configuration", "The voice provider rejected its configuration. Contact the AskLit administrator."
    else:
        category, message = "interrupted", "The voice model could not answer. Please start voice again or send a text message."
    # Provider auth failures must not invalidate the participant's AskLit session.
    error = HTTPException(502, message)
    error.code = "voice_provider_" + category
    return error
