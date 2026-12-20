"""Small allowlist of operator-defined checks; never execute author code."""

from .deadline_example import KEY as DEADLINE, deadline_check_card, run_deadline_check
from .poverty_guidelines import KEY as POVERTY, geographic_area, poverty_check_card, run_poverty_check
from .snap_intake import KEY as SNAP, run_snap_check, snap_check_card, canonical_income, asset_answer
from .paystub_evidence import enabled as paystub_enabled

FIELD_PARSERS = {"us_state": geographic_area, "income_sources": canonical_income, "amount_or_unknown": asset_answer}

BUILT_IN_CHECKS = {
    SNAP: (
        snap_check_card, run_snap_check,
        "Estimate Massachusetts SNAP benefits using confirmed countable income sources and deductions.",
    ),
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
            result = {**card(), "description": description}
            if key == SNAP and paystub_enabled(config):
                result["paystub"] = True
            yield result
