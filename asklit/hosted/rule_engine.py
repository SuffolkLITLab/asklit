"""CLARA condition evaluation, adapted for plain AskLIT decision rows.

Source: LemmaLegalConsulting/CLARA backend/apps/rules/engine.py
(98755f4d56b9f4d06906560c9483d8606535b634).
License text retained below for the reused engine.
"""

# MIT License
# 
# Copyright (c) 2026 The Legal Aid Society of Cleveland
# 
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
# 
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
# 
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from datetime import date, datetime


class RuleEvaluationError(Exception):
    pass


MISSING = object()


def get_path(data: dict, path: str, default=None):
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def coerce_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value).date()
    raise RuleEvaluationError(f"Cannot coerce date: {value!r}")


def eval_condition(condition: dict, facts: dict) -> bool:
    field = condition["field"]
    op = condition["op"]
    expected = condition.get("value")
    actual = get_path(facts, field)

    if op == "equals":
        return actual == expected
    if op == "not_equals":
        return actual != expected
    if op == "in":
        return actual in expected
    if op == "not_in":
        return actual not in expected
    if op == "exists":
        return get_path(facts, field, MISSING) is not MISSING
    if op == "missing":
        return get_path(facts, field, MISSING) is MISSING
    if op == "greater_than":
        return actual is not None and actual > expected
    if op == "greater_than_or_equal":
        return actual is not None and actual >= expected
    if op == "less_than":
        return actual is not None and actual < expected
    if op == "less_than_or_equal":
        return actual is not None and actual <= expected
    if op == "between":
        if actual is None:
            return False
        low, high = expected
        return low <= actual <= high
    if op == "contains":
        if actual is None:
            return False
        return expected in actual
    if op == "date_before":
        actual_date = coerce_date(actual)
        expected_date = coerce_date(expected)
        return actual_date is not None and actual_date < expected_date
    if op == "date_after":
        actual_date = coerce_date(actual)
        expected_date = coerce_date(expected)
        return actual_date is not None and actual_date > expected_date

    raise RuleEvaluationError(f"Unsupported operator: {op}")


def eval_node(node: dict, facts: dict) -> bool:
    if "field" in node:
        return eval_condition(node, facts)
    if "all" in node:
        return all(eval_node(child, facts) for child in node["all"])
    if "any" in node:
        return any(eval_node(child, facts) for child in node["any"])
    if "not" in node:
        return not eval_node(node["not"], facts)
    raise RuleEvaluationError(f"Invalid condition node: {node}")


def condition_fields(node: dict) -> set[str]:
    if "field" in node:
        return {node["field"]}
    fields = set()
    for key in ("all", "any"):
        if key in node:
            for child in node[key]:
                fields.update(condition_fields(child))
    if "not" in node:
        fields.update(condition_fields(node["not"]))
    return fields


def first_match(rows, facts: dict):
    """Adapt CLARA's first-hit policy to rows in author-defined order."""
    for position, row in enumerate(rows, start=1):
        if eval_node({"all": row["conditions"]}, facts):
            return position, row
    return None

