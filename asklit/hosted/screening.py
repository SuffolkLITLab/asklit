"""Access-scoped guided rule checks, separate from general chat."""

from fastapi import HTTPException

from .built_in_checks import BUILT_IN_CHECKS, POVERTY
from .rules import (
    ScreenExplain, ScreenRun, ScreenSuggest, available_checks, direct_screen_fact,
    explain_screen_field, run_screen, suggest_screen_facts,
)
from .security import reserve_calls
from .usage import meter
from .models import Organization
from .tool_registry import selected_tools


def explanation_preset(settings, preset):
    """Keep participant text within the configured provider and region."""
    current = settings.models.get(preset, {})
    drafting = settings.models[settings.rule_model_preset]
    if (current.get("provider") == drafting.get("provider") == "bedrock"
            and current.get("region", "us-east-1") == drafting.get("region", "us-east-1")):
        return settings.rule_model_preset
    return preset


def screen(store, settings, runtime, body, authorize, *, audience, throttle=None):
    with store.transaction() as db:
        bot, config, snapshot = authorize(db)
        if body.snapshot != str(snapshot):
            raise HTTPException(409, "This check changed. Reload the page and start again.")
        org = db.get(Organization, bot.org_id)
        tool = selected_tools(config, settings, bot.org_id, org).get(body.key)
        directory = org.resource_directory if tool and tool.requires_directory else None
        rule = tool.card() if tool else next((r for r in available_checks(config) if r["key"] == body.key), None)
        if rule is None:
            raise HTTPException(404, "This check is not available.")
        checking = isinstance(body, ScreenRun)
        built_in = BUILT_IN_CHECKS.get(rule["key"])
        if isinstance(body, ScreenSuggest) and rule.get("manual_only"):
            raise HTTPException(422, "This check takes answers directly without AI suggestions.")
        if checking:
            if throttle and (tool or rule["key"] == POVERTY or rule.get("computed_facts")):
                throttle(db)
        else:
            field = next((f for f in rule["fields"] if f["key"] == body.focus), None)
            if body.focus and not field:
                raise HTTPException(422, "This question is not part of the check.")
            direct = direct_screen_fact(rule, body.focus, body.description) if isinstance(body, ScreenSuggest) else {}
            if direct:
                # Complex formats (e.g. multiple income sources) still need review.
                if field.get("format") in (None, "date", "us_state"):
                    return {"facts": direct, "direct": True}
                return {"facts": direct}
            preset = config.get("model_preset", settings.default_model_preset)
            if isinstance(body, ScreenExplain) and not tool and not built_in:
                preset = explanation_preset(settings, preset)
            if throttle:
                throttle(db)
            reserve_calls(db, bot.org_id, settings, audience=audience)
    if checking:
        if tool:
            args = (body.facts, directory) if tool.requires_directory else (body.facts,)
            return confirmed_result(tool.run, *args)
        return (confirmed_result(built_in[1], body.facts) if built_in
                else confirmed_result(run_screen, rule, body.facts))
    if isinstance(body, ScreenExplain):
        try:
            with meter(store, bot, "rule_field_explanation"):
                explanation = explain_screen_field(
                    runtime.call, preset, rule, field, body, allow_topic_change=not tool and not built_in,
                )
                return {"continue_chat": True} if explanation is None else {"explanation": explanation}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502, "I couldn’t explain that question. Try asking again.") from None
    try:
        with meter(store, bot, "rule_fact_suggestion"):
            return {"facts": suggest_screen_facts(runtime.call, preset, rule, body.description, body.focus)}
    except Exception:
        raise HTTPException(502, "Couldn’t suggest answers. You can still answer the questions directly.") from None


def confirmed_result(evaluate, *args):
    try:
        return evaluate(*args)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
