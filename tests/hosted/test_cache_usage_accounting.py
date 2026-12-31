"""Provider-normalized prompt cache read/write usage accounting tests (#69)."""
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from asklit.hosted.models import Bot, UsageEvent
from asklit.hosted.runtime import Runtime
from asklit.hosted.usage import estimate_usage_cost, meter
from test_api import new_bot


def test_estimate_usage_cost_bedrock_separate_counters():
    usage = {
        "input_tokens": 100,
        "output_tokens": 50,
        "cache_read_tokens": 400,
        "cache_write_tokens": 200,
        "cached_tokens": 600,
        "input_tokens_include_cached": False,
    }
    # Bedrock input_tokens is uncached only.
    cost = estimate_usage_cost(
        usage,
        input_rate=2.0,
        output_rate=10.0,
        cache_read_rate=0.1,
        cache_write_rate=2.5,
    )
    expected = (100 * 2.0 + 400 * 0.1 + 200 * 2.5 + 50 * 10.0) / 1_000_000
    assert cost == pytest.approx(expected)


def test_estimate_usage_cost_litellm_normalized_prompt_tokens():
    usage = {
        "input_tokens": 1000,
        "output_tokens": 50,
        "cache_read_tokens": 600,
        "cache_write_tokens": 100,
        "cached_tokens": 700,
        "input_tokens_include_cached": True,
    }
    # LiteLLM prompt_tokens includes cached tokens -> uncached is 1000 - 600 - 100 = 300.
    cost = estimate_usage_cost(
        usage,
        input_rate=2.0,
        output_rate=10.0,
        cache_read_rate=0.2,
        cache_write_rate=2.5,
    )
    expected = (300 * 2.0 + 600 * 0.2 + 100 * 2.5 + 50 * 10.0) / 1_000_000
    assert cost == pytest.approx(expected)


def test_estimate_usage_cost_fails_unknown_when_unpriced_or_inconsistent():
    read_only = {
        "input_tokens": 100,
        "output_tokens": 10,
        "cache_read_tokens": 50,
        "cache_write_tokens": 0,
        "input_tokens_include_cached": False,
    }
    assert estimate_usage_cost(read_only, 2.0, 10.0) is None

    write_only = {
        "input_tokens": 100,
        "output_tokens": 10,
        "cache_read_tokens": 0,
        "cache_write_tokens": 50,
        "input_tokens_include_cached": False,
    }
    assert estimate_usage_cost(write_only, 2.0, 10.0, cache_read_rate=0.1) is None

    # Legacy usage dict with only combined cached_tokens stays unknown.
    legacy = {"input_tokens": 100, "output_tokens": 10, "cached_tokens": 50}
    assert (
        estimate_usage_cost(
            legacy, 2.0, 10.0, cache_read_rate=0.1, cache_write_rate=2.5
        )
        is None
    )

    # Impossible LiteLLM count (cached > prompt_tokens) stays unknown.
    impossible = {
        "input_tokens": 100,
        "output_tokens": 10,
        "cache_read_tokens": 150,
        "cache_write_tokens": 0,
        "input_tokens_include_cached": True,
    }
    assert (
        estimate_usage_cost(
            impossible, 2.0, 10.0, cache_read_rate=0.1, cache_write_rate=2.5
        )
        is None
    )

    # Unpriced long-context tier stays unknown even when cache rates are present.
    long_ctx = {**read_only, "unpriced_context": True}
    assert (
        estimate_usage_cost(
            long_ctx, 2.0, 10.0, cache_read_rate=0.1, cache_write_rate=2.5
        )
        is None
    )


def test_bedrock_separates_cache_read_and_write_and_snapshots_rates(hosted, monkeypatch):
    import boto3

    settings, store = hosted[:2]
    bot = new_bot(hosted)
    settings.models["cached_bedrock"] = {
        "model": "us.openai.gpt-6.1-sol",
        "provider": "bedrock",
        "input_usd_per_million": 2.0,
        "output_usd_per_million": 8.0,
        "cache_read_usd_per_million": 0.1,
        "cache_write_usd_per_million": 2.5,
    }

    class Provider:
        def converse(self, **kwargs):
            # Mutate rates mid-call to verify snapshotting before provider invocation.
            settings.models["cached_bedrock"]["cache_read_usd_per_million"] = 99.0
            return {
                "output": {"message": {"content": [{"text": "Cached reply"}]}},
                "usage": {
                    "inputTokens": 100,
                    "outputTokens": 20,
                    "cacheReadInputTokens": 500,
                    "cacheWriteInputTokens": 100,
                },
            }

    monkeypatch.setattr(boto3.session.Session, "client", lambda *a, **k: Provider())
    with store.transaction() as db:
        b = db.get(Bot, bot["id"])
    with meter(store, b, "preview"):
        assert Runtime(settings).call([{"role": "user", "content": "hi"}], "cached_bedrock") == "Cached reply"

    with store.transaction() as db:
        event = db.scalar(select(UsageEvent))
        expected = (100 * 2.0 + 500 * 0.1 + 100 * 2.5 + 20 * 8.0) / 1_000_000
        assert event.estimated_cost_usd == pytest.approx(expected)


def test_litellm_separates_cache_read_and_write_tokens(hosted, monkeypatch):
    settings, store = hosted[:2]
    bot = new_bot(hosted)
    monkeypatch.setenv("TEST_LITELLM_KEY", "fake-key")
    settings.models["cached_litellm"] = {
        "model": "gpt-6.1-sol",
        "provider": "openai",
        "api_key_env": "TEST_LITELLM_KEY",
        "input_usd_per_million": 2.0,
        "output_usd_per_million": 8.0,
        "cache_read_usd_per_million": 0.1,
        "cache_write_usd_per_million": 2.5,
    }

    fake_result = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content="LiteLLM cached reply"),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=1000,
            completion_tokens=20,
            prompt_tokens_details=SimpleNamespace(
                cached_tokens=600,
                cache_creation_tokens=100,
            ),
        ),
    )
    fake_litellm = SimpleNamespace(completion=lambda **kwargs: fake_result)
    monkeypatch.setitem(sys.modules, "litellm", fake_litellm)

    with store.transaction() as db:
        b = db.get(Bot, bot["id"])
    with meter(store, b, "preview"):
        assert Runtime(settings).call([{"role": "user", "content": "hi"}], "cached_litellm") == "LiteLLM cached reply"

    with store.transaction() as db:
        event = db.scalar(select(UsageEvent))
        # Uncached = 1000 - 600 - 100 = 300
        expected = (300 * 2.0 + 600 * 0.1 + 100 * 2.5 + 20 * 8.0) / 1_000_000
        assert event.estimated_cost_usd == pytest.approx(expected)
