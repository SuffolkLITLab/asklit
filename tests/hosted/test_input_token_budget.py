"""Model-aware input token budget and conservative fallback tests (#69)."""
import pytest
from sqlalchemy import select

from asklit.hosted.budget import (
    ContextBudgetExceeded,
    enforce_input_budget,
    estimate_input_tokens,
    model_input_token_budget,
)
from asklit.hosted.models import Bot, UsageEvent
from asklit.hosted.runtime import Runtime
from asklit.hosted.usage import meter
from test_api import new_bot


def test_estimate_input_tokens_uses_counter_and_falls_back_conservatively():
    messages = [{"role": "user", "content": "Hello court help"}]
    assert estimate_input_tokens(messages, extra_tokens=10, token_counter=lambda m: 42) == 52

    def failing_counter(_):
        raise RuntimeError("counter unavailable")

    fallback = estimate_input_tokens(messages, extra_tokens=10, token_counter=failing_counter)
    expected = 2048 + 10 + len("Hello court help".encode("utf-8")) + 256
    assert fallback == expected


def test_model_input_token_budget_reserves_output_and_reasoning():
    assert model_input_token_budget({}) is None
    assert model_input_token_budget({"max_input_tokens": 8000}) == 8000
    assert (
        model_input_token_budget(
            {
                "context_window_tokens": 16000,
                "max_tokens": 2000,
                "budget_reasoning_tokens": 1000,
            }
        )
        == 13000
    )


def test_enforce_input_budget_raises_helpful_error_without_silent_truncation():
    messages = [{"role": "user", "content": "x" * 5000}]
    with pytest.raises(ContextBudgetExceeded) as exc_info:
        enforce_input_budget(messages, {"max_input_tokens": 4000})
    err = exc_info.value
    assert err.status_code == 400
    assert err.code == "input_token_budget_exceeded"
    assert "start a new conversation" in err.detail


def test_runtime_call_rejects_oversized_input_before_metering(hosted):
    settings, store = hosted[:2]
    bot = new_bot(hosted)
    settings.models["tight"] = {
        "model": "test-model",
        "provider": "openai",
        "context_window_tokens": 5000,
        "max_tokens": 1500,
    }
    called = []
    runtime = Runtime(settings, completion=lambda *a: (called.append(True), "answer")[1])
    with store.transaction() as db:
        b = db.get(Bot, bot["id"])
    with meter(store, b, "preview"), pytest.raises(ContextBudgetExceeded):
        runtime.call([{"role": "user", "content": "a" * 4000}], "tight")
    assert not called
    with store.transaction() as db:
        assert db.scalar(select(UsageEvent)) is None
