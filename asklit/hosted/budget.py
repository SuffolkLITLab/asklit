"""Atomic monthly model-spend reservations shared by API processes and workers."""
import math
import time
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import func, select, case, or_
from .models import RateBucket, UsageEvent, DeletedOrganizationSpend


class BillingError(HTTPException):
    code = "ai_billing_error"


class SpeechAllowanceReached(BillingError):
    code = "speech_allowance_reached"


class ModelPricingMissing(BillingError):
    code = "ai_model_pricing_missing"

    def __init__(self):
        super().__init__(503, "AI billing configuration is incomplete. Ask the LIT Lab to configure model pricing. Reference: ai_model_pricing_missing.")


class MonthlyBudgetExceeded(BillingError):
    code = 'monthly_ai_budget_exceeded'

    def __init__(self):
        super().__init__(429, 'AI spending limit reached: AskLit has used its monthly AI allowance. New AI requests are paused until the next UTC calendar month or the LIT Lab raises the limit. Reference: monthly_ai_budget_exceeded.')


def month_start():
    return datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def committed_cost(db, start):
    # Unknown historic calls predate reservations: conservatively retain $1 each.
    retained = db.get(DeletedOrganizationSpend, start.strftime("%Y-%m"))
    return (retained.amount if retained else 0) + float(db.scalar(select(func.coalesce(func.sum(func.coalesce(
        UsageEvent.estimated_cost_usd, UsageEvent.budget_reserved_usd, 1.0
    )), 0)).where(UsageEvent.created >= start.timestamp())) or 0)


def budget_report(db, settings):
    start = month_start()
    used = committed_cost(db, start)
    retained = db.get(DeletedOrganizationSpend, start.strftime("%Y-%m"))
    limit = settings.monthly_ai_budget_usd
    known, held, legacy = db.execute(select(
        func.coalesce(func.sum(UsageEvent.estimated_cost_usd), 0),
        func.coalesce(func.sum(case((UsageEvent.estimated_cost_usd.is_(None), UsageEvent.budget_reserved_usd), else_=0)), 0),
        func.count().filter(UsageEvent.estimated_cost_usd.is_(None), UsageEvent.budget_reserved_usd.is_(None)),
    ).where(UsageEvent.created >= start.timestamp())).one()
    return {'daily_voice': daily_voice_report(db, settings, voice_day()), 'month': start.strftime('%Y-%m'), 'limit_usd': limit,
            'deleted_organization_spend_usd': retained.amount if retained else 0,
            'estimated_spend_usd': float(known), 'held_usd': float(held), 'legacy_unknown_calls': legacy,
            'committed_usd': used, 'remaining_usd': max(0, limit-used) if limit is not None else None,
            'note': 'Includes anonymous spending totals from deleted organizations. UTC calendar month. Includes conservative reservations for pending or unknown-cost calls; excludes hosting fees and calls outside AskLit.'}


class ContextBudgetExceeded(BillingError):
    code = "input_token_budget_exceeded"

    def __init__(self, estimated_tokens, budget_tokens):
        super().__init__(
            400,
            f"This request is too long for the selected model (estimated {estimated_tokens:,} tokens; "
            f"limit {budget_tokens:,}). Please shorten your message or attachment, or start a new conversation. "
            "Reference: input_token_budget_exceeded.",
        )


def estimate_input_tokens(messages, *, extra_tokens=0, token_counter=None):
    """Estimate input tokens conservatively without silently dropping content.

    Uses the caller-provided token_counter when supplied (e.g. LiteLLM or
    Bedrock CountTokens) and falls back to the UTF-8 byte upper bound used by
    spending reservations whenever no counter is provided or it fails.
    """
    if token_counter is not None:
        try:
            counted = int(token_counter(messages))
            if counted >= 0:
                return counted + extra_tokens
        except Exception:
            pass
    return (
        2048
        + extra_tokens
        + sum(len(str(m.get("content", "")).encode("utf-8")) + 256 for m in (messages or []))
    )


def model_input_token_budget(model):
    """Return the effective input token ceiling for a model preset, or None."""
    if model.get("max_input_tokens") is not None:
        return int(model["max_input_tokens"])
    context_window = model.get("context_window_tokens")
    if context_window is not None:
        output_reserve = min(int(model.get("max_tokens", 1500)), 4000)
        reasoning_reserve = max(0, int(model.get("budget_reasoning_tokens", 0)))
        return max(0, int(context_window) - output_reserve - reasoning_reserve)
    return None


def enforce_input_budget(messages, model, *, token_counter=None):
    """Fail fast with a helpful error if essential input exceeds the budget."""
    budget = model_input_token_budget(model)
    if budget is None:
        return None
    estimated = estimate_input_tokens(
        messages,
        extra_tokens=int(model.get("budget_extra_input_tokens", 0)),
        token_counter=token_counter,
    )
    if estimated > budget:
        raise ContextBudgetExceeded(estimated, budget)
    return estimated


def reserve_budget(db, settings, model, messages, *, hosted_voice=False):
    daily = hosted_voice and settings.daily_voice_budget_usd is not None
    if settings.monthly_ai_budget_usd is None and not daily:
        return None
    rates = [model.get('budget_input_usd_per_million', model.get('input_usd_per_million')), model.get('budget_output_usd_per_million', model.get('output_usd_per_million'))]
    if messages is None or any(not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in rates):
        raise ModelPricingMissing()
    # UTF-8 bytes conservatively bound text tokens. Allow
    # framing overhead, long-context/cache-write premiums and maximum output.
    # This is a conservative estimate, not a guarantee of the provider invoice.
    input_bound = estimate_input_tokens(messages, extra_tokens=model.get("budget_extra_input_tokens", 0))
    output_bound = min(int(model.get('max_tokens', 1500)), 4000)
    input_cost = input_bound * rates[0] + model.get("budget_audio_input_tokens", 0) * model.get("budget_audio_input_rate", 0)
    reservation = math.ceil((input_cost * 2.5 + output_bound * rates[1] * 1.5) * 1.1) / 1_000_000
    return reserve_amount(db, settings, reservation, hosted_voice=hosted_voice)


def lock_bucket(db, key):
    if db.bind.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    db.execute(insert(RateBucket).values(key=key, count=0, expires=time.time()+70*86400).on_conflict_do_nothing())
    # The lock stays held until the UsageEvent reservation commits. A second
    # worker cannot inspect the balance and spend the same remainder concurrently.
    return db.scalar(select(RateBucket).where(RateBucket.key == key).with_for_update())


def voice_day():
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def voice_bucket_key(start):
    return "daily-voice-usd:" + start.date().isoformat()


def voice_cost(db, start, org_id=None, *, condition=None):
    query = select(func.coalesce(func.sum(func.coalesce(
        UsageEvent.estimated_cost_usd, UsageEvent.budget_reserved_usd, 1.0)), 0)).where(
        UsageEvent.created >= start.timestamp(), or_(UsageEvent.preset == "voice-pilot-hosted",
        UsageEvent.purpose.in_(("speech-speak", "speech-transcribe"))))
    if org_id is not None:
        query = query.where(UsageEvent.org_id == org_id)
    if condition is not None:
        query = query.where(condition)
    return float(db.scalar(query))


def daily_voice_report(db, settings, start):
    bucket = db.get(RateBucket, voice_bucket_key(start))
    # Erased organizations retain only an anonymous count in millionths of a dollar.
    committed = voice_cost(db, start) + (bucket.count / 1_000_000 if bucket else 0)
    limit = settings.daily_voice_budget_usd
    return {"day": start.date().isoformat(), "limit_usd": limit, "committed_usd": committed,
            "remaining_usd": max(0, limit - committed) if limit is not None else None}


def reserve_amount(db, settings, reservation, *, hosted_voice=False):
    """Serialize USD checks and the caller's ledger insert in the same transaction."""
    if settings.monthly_ai_budget_usd is not None:
        start = month_start()
        lock_bucket(db, 'monthly-ai-budget:' + start.strftime('%Y-%m'))
        if committed_cost(db, start) + reservation > settings.monthly_ai_budget_usd:
            raise MonthlyBudgetExceeded()
    daily = hosted_voice and settings.daily_voice_budget_usd is not None
    if daily:
        start = voice_day()
        lock_bucket(db, voice_bucket_key(start))
        if reservation > daily_voice_report(db, settings, start)["remaining_usd"]:
            raise SpeechAllowanceReached(429, f"The ${settings.daily_voice_budget_usd:.2f} daily hosted voice budget "
                                         "has insufficient funds for this request. It resets at midnight UTC.")
    if settings.monthly_ai_budget_usd is None and not daily:
        return None
    return reservation


class ProviderAccessDenied(BillingError):
    code = 'ai_provider_access_denied'

    def __init__(self):
        super().__init__(503, 'AWS has blocked AI model access. The LIT Lab should check the AWS monthly budget action and model permissions. Reference: ai_provider_access_denied.')


class ProviderQuotaExceeded(BillingError):
    code = 'ai_provider_quota_exceeded'

    def __init__(self):
        super().__init__(429, 'The AI provider usage quota has been reached. The LIT Lab should check the AWS service quota. Reference: ai_provider_quota_exceeded.')
