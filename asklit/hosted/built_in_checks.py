"""Small allowlist of operator-defined checks; never execute author code."""

from .deadline_example import KEY as DEADLINE, deadline_check_card, run_deadline_check
from .poverty_guidelines import KEY as POVERTY, geographic_area, poverty_check_card, run_poverty_check

FIELD_PARSERS = {"us_state": geographic_area}

BUILT_IN_CHECKS = {
    POVERTY: (
        poverty_check_card, run_poverty_check,
        "Look up the annual federal poverty level (FPL) by year, state and household size or compare annual household income with the guideline.",
    ),
    DEADLINE: (
        deadline_check_card, run_deadline_check,
        "Compare two dates using a fictional two-year window.",
    ),
}


def built_in_cards(config):
    if config.get("tools_enabled") is False:
        return
    for key in config.get("built_in_checks", []):
        if key in BUILT_IN_CHECKS:
            card, _, description = BUILT_IN_CHECKS[key]
            yield {**card(), "description": description}
