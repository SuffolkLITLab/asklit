"""Reviewed, deployment-owned tool registry; never imports code named by users."""
import json
from dataclasses import dataclass, replace
from functools import partial
from datetime import timedelta
from types import MappingProxyType
from typing import Callable

from . import address_zip_tool, income_period_tool, resource_directory, service_finders
from .contributors import DEFAULT_ID
from .deadline_example import _date


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    description: str
    card: Callable
    run: Callable
    requires_directory: bool = False

    def summary(self):
        return {"key": self.key, "title": self.title, "description": self.description}


KEY = "calendar_days_v1"
TITLE = "Add calendar days"


def _calendar_card():
    return {"key": KEY, "title": TITLE, "aliases": ["calendar days", "date calculator"], "fields": [
        {"key": "start_date", "label": "Starting date", "type": "text", "format": "date",
         "question": "What date should we start from? Enter YYYY-MM-DD."},
        {"key": "days", "label": "Calendar days to add", "type": "number",
         "question": "How many calendar days should we add (0 to 366)?"},
    ]}


def _calendar_run(facts):
    if set(facts) != {"start_date", "days"}:
        raise ValueError("Provide the start date and number of days.")
    start = _date(facts["start_date"], "start date")
    days = facts["days"]
    if type(days) not in (int, float) or not 0 <= days <= 366 or int(days) != days:
        raise ValueError("Enter a whole number of calendar days from 0 to 366.")
    try:
        finish = start + timedelta(days=int(days))
    except OverflowError:
        raise ValueError("Choose a date within the supported calendar.") from None
    return {
        "status": "matched", "answer": f"The resulting date is {finish.isoformat()}.",
        "rule": {"title": TITLE, "kind": "calculated", "groups": [[
            {"label": "Starting date", "op": "equals", "value": start.isoformat()},
            {"label": "Calendar days added", "op": "equals", "value": int(days)},
            {"label": "Resulting date", "op": "equals", "value": finish.isoformat()},
        ]]},
    }


def _finder(card, run):
    info = card()
    return Tool(info["key"], info["title"], info["description"], card, run)


REGISTRY = MappingProxyType({
    KEY: Tool(KEY, TITLE, "Add whole calendar days to a date, including weekends and holidays.", _calendar_card, _calendar_run),
    income_period_tool.KEY: Tool(income_period_tool.KEY, income_period_tool.TITLE,
                                 income_period_tool.DESCRIPTION, income_period_tool.card, income_period_tool.run),
    address_zip_tool.KEY: Tool(address_zip_tool.KEY, address_zip_tool.TITLE, address_zip_tool.DESCRIPTION,
                               address_zip_tool.card, address_zip_tool.run),
    resource_directory.KEY: Tool(resource_directory.KEY, resource_directory.TITLE, resource_directory.DESCRIPTION,
                                  resource_directory.card, resource_directory.run, requires_directory=True),
    service_finders.COMMUNITY: _finder(service_finders.community_card, service_finders.community),
    service_finders.MUNICIPAL: _finder(service_finders.municipal_card, service_finders.municipal),
})


# Keep future integrations opt-in until reviewed for local development.
DEV_TOOL_DEFAULTS = frozenset({
    KEY, income_period_tool.KEY, address_zip_tool.KEY, resource_directory.KEY,
    service_finders.COMMUNITY, service_finders.MUNICIPAL,
})


# Ignore old deployment settings without granting a replacement tool. The
# address lookup sends data externally and must always be selected explicitly.
RETIRED_TOOLS = frozenset({"place_zip_v1"})


def read_grants(value, name, allowed=None):
    def unique_map(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    try:
        data = json.loads(value, object_pairs_hook=unique_map)
        if not isinstance(data, dict) or any(
            not org or org.strip() != org or not isinstance(keys, list)
            or any(not isinstance(key, str) or not key or key.strip() != key
                   or (allowed is not None and key not in allowed and key not in RETIRED_TOOLS) for key in keys)
            or len(keys) != len(set(keys)) for org, keys in data.items()
        ):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise ValueError(f"{name} must map organization IDs to lists of valid IDs.") from None
    retired = RETIRED_TOOLS if allowed is not None else frozenset()
    return {org: frozenset(keys) - retired for org, keys in data.items()}


def granted_tools(settings, org_id, org=None):
    if org_id == DEFAULT_ID or (org is not None and org.archived):
        return {}
    approved = org.registered_tool_grants if org is not None else None
    if approved is None:
        defaults = DEV_TOOL_DEFAULTS if settings.dev_mode else ()
        approved = settings.org_tool_grants.get(org_id, defaults)
    return {key: tool for key, tool in REGISTRY.items() if key in approved}


def available_tools(settings, org_id, org=None):
    return {
        key: tool for key, tool in granted_tools(settings, org_id, org).items()
        if not tool.requires_directory or (org is not None and org.resource_directory)
    }


def selected_tools(config, settings, org_id, org=None):
    if config.get("tools_enabled") is False:
        return {}
    allowed = available_tools(settings, org_id, org)
    tools = {key: allowed[key] for key in config.get("registered_tools", []) if key in allowed}
    # Public metadata, guided checks and chat must use this organization's live categories.
    for key, tool in tools.items():
        if tool.requires_directory:
            tools[key] = replace(tool, card=partial(tool.card, org.resource_directory))
    if resource_directory.KEY in tools and service_finders.COMMUNITY in tools:
        finder = tools[service_finders.COMMUNITY]
        tools[finder.key] = replace(finder, run=partial(finder.run, directory=org.resource_directory))
    return tools


def may_share_rules(settings, org, member):
    if org.id == DEFAULT_ID or org.archived or member.role != "member":
        return False
    if member.rule_publishing_grant is not None:
        return member.rule_publishing_grant
    return member.user_id in settings.org_feel_publishers.get(org.id, ())
