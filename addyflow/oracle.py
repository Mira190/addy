"""Test helpers for the three test types Addy says are most worth investing in
(2106995301802541481, 2122590683055993308): E2E, property, differential.

Property tests use Hypothesis directly; this module adds the differential
harness - "the old system is the oracle":

  "run both the old system and the new system with the same inputs and see if
  you get different results ... use randomly generated inputs or a sample of
  production traffic ... normalize irrelevant factors like whitespace and keep
  a list of approved changes for situations where the new environment should
  differ from the old."
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable


def normalize_ws(x: Any) -> Any:
    return re.sub(r"\s+", " ", x).strip() if isinstance(x, str) else x


@dataclass
class Divergence:
    input: Any
    old: Any
    new: Any


@dataclass
class DifferentialReport:
    checked: int = 0
    approved: int = 0
    divergences: list[Divergence] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.divergences


def differential(
    old: Callable[[Any], Any],
    new: Callable[[Any], Any],
    inputs: Iterable[Any],
    normalize: Callable[[Any], Any] = normalize_ws,
    approved: Callable[[Any, Any, Any], bool] = lambda i, o, n: False,
) -> DifferentialReport:
    rep = DifferentialReport()

    def call(fn, x):
        try:
            return ("ok", normalize(fn(x)))
        except Exception as e:  # exceptions are behaviour too
            return ("raise", type(e).__name__)

    for x in inputs:
        rep.checked += 1
        o, n = call(old, x), call(new, x)
        if o == n:
            continue
        if approved(x, o, n):
            rep.approved += 1
            continue
        rep.divergences.append(Divergence(x, o, n))
    return rep
