"""Access-scoped guided rule checks, separate from general chat."""

from fastapi import HTTPException

from .rules import ScreenSuggest, run_screen, suggest_screen_facts
from .security import reserve_calls
from .usage import meter


def screen(store, settings, runtime, body, authorize, *, audience, throttle=None):
    with store.transaction() as db:
        bot, config, snapshot = authorize(db)
        if body.snapshot != str(snapshot):
            raise HTTPException(409, "This check changed. Reload the page and start again.")
        rule = next((r for r in config.get("rules", []) if r["key"] == body.key), None)
        if rule is None:
            raise HTTPException(404, "This check is not available.")
        if not isinstance(body, ScreenSuggest):
            try:
                return run_screen(rule, body.facts)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
        preset = config.get("model_preset", settings.default_model_preset)
        if throttle:
            throttle(db)
        reserve_calls(db, bot.org_id, settings, audience=audience)
    try:
        with meter(store, bot, "rule_fact_suggestion"):
            return {"facts": suggest_screen_facts(runtime.call, preset, rule, body.description)}
    except Exception:
        raise HTTPException(502, "Couldn’t suggest answers. You can still answer the questions directly.") from None
