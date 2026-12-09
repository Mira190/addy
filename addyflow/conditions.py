"""Condition language for approval policies.

    claude/code_review = pass
    claude/code_review.severity <= minimal
    repo/change_risk <= medium
    repo/api_review.breaking = "yes"
    claude/code_review(level=deep) = pass
    facts.lines_changed < 50 and facts.author_trusted = true

A condition that reads a classifier which errored, did not finish, or never
ran evaluates to False. That is the safe direction: the rule's own (stricter)
verdict applies "when a run gives no answer".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

SEVERITY_ORDER = ["none", "minimal", "low", "medium", "high", "critical"]

_ATOM = re.compile(
    r"""^\s*(?P<name>[a-z_]+/[a-z0-9_]+|facts)
         (?:\((?P<inputs>[^)]*)\))?
         (?:\.(?P<output>[a-z0-9_]+))?
         \s*(?P<op>!=|<=|>=|=|<|>)\s*
         (?P<value>"[^"]*"|[A-Za-z0-9_.\-]+)\s*$""",
    re.X,
)


class ConditionError(ValueError):
    pass


@dataclass
class Answer:
    """One classifier run's result."""

    outputs: dict[str, Any] = field(default_factory=dict)
    status: str = "complete"  # complete | error | incomplete


@dataclass
class Env:
    answers: dict[str, Answer] = field(default_factory=dict)  # key: name or name(k=v)
    orders: dict[str, list[str]] = field(default_factory=dict)  # "name.output" -> ordinal values
    facts: dict[str, Any] = field(default_factory=dict)
    referenced: set[str] = field(default_factory=set)


def _cmp(left: Any, op: str, right: Any, order: list[str] | None) -> bool:
    if op in ("=", "!="):
        eq = str(left).lower() == str(right).lower()
        return eq if op == "=" else not eq
    li: float
    ri: float
    if order is not None:
        try:
            li, ri = order.index(str(left)), order.index(str(right))
        except ValueError as e:
            raise ConditionError(f"value not in ordinal scale {order}: {e}") from e
    else:
        try:
            li, ri = float(left), float(right)
        except (TypeError, ValueError) as e:
            raise ConditionError(f"cannot order {left!r} {op} {right!r}") from e
    return {"<": li < ri, "<=": li <= ri, ">": li > ri, ">=": li >= ri}[op]


def _atom(text: str, env: Env) -> bool:
    m = _ATOM.match(text)
    if not m:
        raise ConditionError(f"cannot parse condition: {text!r}")
    name, inputs, output, op, value = m.group("name", "inputs", "output", "op", "value")
    value = value.strip('"')
    if name == "facts":
        if output is None:
            raise ConditionError("facts needs a field, e.g. facts.lines_changed")
        if output not in env.facts:
            return False
        left = env.facts[output]
        if isinstance(left, bool):
            left = str(left).lower()
        return _cmp(left, op, value, None)
    key = f"{name}({inputs.replace(' ', '')})" if inputs else name
    env.referenced.add(key)
    ans = env.answers.get(key)
    if value in ("error", "incomplete"):
        return ans is not None and _cmp(ans.status, op, value, None)
    if ans is None or ans.status != "complete":
        return False
    if output == "severity":
        left, order = ans.outputs.get("severity", "none"), SEVERITY_ORDER
    else:
        out_name = output or (next(iter(ans.outputs)) if len(ans.outputs) == 1 else None)
        if out_name is None:
            raise ConditionError(f"{name} has several outputs; name one ({sorted(ans.outputs)})")
        if out_name not in ans.outputs:
            return False
        left = ans.outputs[out_name]
        order = env.orders.get(f"{name}.{out_name}")  # type: ignore[assignment]
    return _cmp(left, op, value, order)


def evaluate(expr: str, env: Env) -> bool:
    """`a or b and c` binds as `a or (b and c)`. No parentheses: keep policies readable."""
    return any(all(_atom(a, env) for a in re.split(r"\s+and\s+", disj))
               for disj in re.split(r"\s+or\s+", expr.strip()))
