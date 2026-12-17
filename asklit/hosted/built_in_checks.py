"""Small allowlist of operator-defined checks; never execute author code."""

from .deadline_example import KEY as DEADLINE, deadline_check_card, run_deadline_check
from .poverty_guidelines import KEY as POVERTY, poverty_check_card, run_poverty_check
from .snap_intake import KEY as SNAP, run_snap_check, snap_check_card, canonical_income, asset_answer
from .paystub_evidence import enabled as paystub_enabled

FIELD_PARSERS = {"income_sources": canonical_income, "amount_or_unknown": asset_answer}

BUILT_IN_CHECKS = {
    SNAP: (
        snap_check_card, run_snap_check,
        "Estimate Massachusetts SNAP benefits using confirmed countable income sources and deductions. Not an eligibility decision.",
    ),
    POVERTY: (
        poverty_check_card, run_poverty_check,
        "Look up the annual HHS poverty guideline by year, location, and household size.",
    ),
    DEADLINE: (
        deadline_check_card, run_deadline_check,
        "Try a fictional two-calendar-year date calculation. Never use it for a real legal deadline.",
    ),
}


def built_in_cards(config):
    for key in config.get("built_in_checks", []):
        if key in BUILT_IN_CHECKS:
            card, _, description = BUILT_IN_CHECKS[key]
            result = {**card(), "description": description}
            if key == SNAP and paystub_enabled(config):
                result["paystub"] = True
            yield result
