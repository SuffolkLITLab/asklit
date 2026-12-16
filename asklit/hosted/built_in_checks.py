"""Small allowlist of operator-defined checks; never execute author code."""

from .deadline_example import KEY as DEADLINE, deadline_check_card, run_deadline_check
from .poverty_guidelines import KEY as POVERTY, poverty_check_card, run_poverty_check

BUILT_IN_CHECKS = {
    POVERTY: (
        poverty_check_card, run_poverty_check,
        "Look up the annual HHS poverty guideline by year, location, and household size.",
    ),
    DEADLINE: (
        deadline_check_card, run_deadline_check,
        "Try a fictional two-calendar-year date calculation. Never use it for a real legal deadline.",
    ),
}
