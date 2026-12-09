"""Classifiers: answers to questions about a change.

Two kinds:
  * deterministic built-ins - `claude/code_review` (from the review result),
    `addyflow/risk` (paths + size, see risk.py);
  * model-backed custom classifiers defined in
    `.claude/classifiers/<name>/def.yml`, read from the *default branch*
    ("Which definition runs: the default branch's copy ... A pull request's own
    copy doesn't run.").

    version: 1
    description: "How risky is this change to ship?"
    model: opus
    prompt: |
      Rate how risky this change is to ship. ...
    outputs:
      risk: { type: ordinal, values: [low, medium, high] }

An answer outside the declared values is recorded as status=error, so a
malformed model answer can only ever make a rule stricter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

import yaml

from .conditions import Answer, Env
from .llm import Backend

_NAME = re.compile(r"^[a-z0-9_]+$")
_RESERVED = {"true", "false", "error", "incomplete", "complete"}


@dataclass
class ClassifierDef:
    name: str
    description: str
    prompt: str
    outputs: dict[str, dict[str, Any]]

    def schema(self) -> dict[str, Any]:
        props = {}
        for out, spec in self.outputs.items():
            if spec["type"] in ("criteria", "ordinal"):
                props[out] = {"type": "string", "enum": [str(v) for v in spec["values"]]}
            else:
                props[out] = {"type": "integer"}
        props["reason"] = {"type": "string"}
        return {"type": "object", "properties": props,
                "required": [*self.outputs, "reason"], "additionalProperties": False}

    def validate_answer(self, data: dict[str, Any]) -> Answer:
        outs = {}
        for out, spec in self.outputs.items():
            v = data.get(out)
            if spec["type"] == "numeric":
                if not isinstance(v, int) or not (spec["min"] <= v <= spec["max"]):
                    return Answer(status="error")
            elif str(v) not in [str(x) for x in spec["values"]]:
                return Answer(status="error")
            outs[out] = v
        return Answer(outputs=outs)


def parse_def(name: str, text: str, prompt_md: str | None = None) -> ClassifierDef:
    if not _NAME.match(name):
        raise ValueError(f"classifier folder {name!r}: use lower-case letters, digits and _")
    raw = yaml.safe_load(text) or {}
    if raw.get("version") != 1:
        raise ValueError(f"{name}: version must be 1")
    for key in ("description", "model"):
        if not raw.get(key):
            raise ValueError(f"{name}: {key} is required")
    prompt = raw.get("prompt") or prompt_md
    if not prompt:
        raise ValueError(f"{name}: needs prompt or prompt.md")
    outputs = raw.get("outputs") or {}
    for out, spec in outputs.items():
        if out == "severity" or not _NAME.match(out):
            raise ValueError(f"{name}: invalid output name {out!r}")
        t = spec.get("type")
        if t in ("criteria", "ordinal"):
            vals = [str(v) for v in spec.get("values", [])]
            if not vals or any(v in _RESERVED or not _NAME.match(v) for v in vals):
                raise ValueError(f"{name}.{out}: bad values {vals}")
        elif t == "numeric":
            if not (isinstance(spec.get("min"), int) and isinstance(spec.get("max"), int)):
                raise ValueError(f"{name}.{out}: numeric needs integer min and max")
        else:
            raise ValueError(f"{name}.{out}: type must be criteria | ordinal | numeric")
    return ClassifierDef(name=name, description=raw["description"], prompt=prompt, outputs=outputs)


def register_orders(env: Env, full_name: str, d: ClassifierDef) -> None:
    for out, spec in d.outputs.items():
        if spec["type"] == "ordinal":
            env.orders[f"{full_name}.{out}"] = [str(v) for v in spec["values"]]


def run_custom(d: ClassifierDef, backend: Backend, pr_text: str, effort: str = "medium") -> Answer:
    try:
        data = backend.complete_json(
            role=f"classifier:{d.name}",
            system=f"You classify pull requests. {d.description}",
            prompt=f"{d.prompt}\n\n<pull_request>\n{pr_text}\n</pull_request>",
            schema=d.schema(), effort=effort,
        )
    except Exception:  # a failed run must never loosen a rule
        return Answer(status="error")
    return d.validate_answer(data)


def load_repo_classifiers(read: Callable[[str], "str | None"], names: list[str]) -> dict[str, ClassifierDef]:
    out = {}
    for n in names:
        text = read(f".claude/classifiers/{n}/def.yml")
        if text is None:
            continue
        out[n] = parse_def(n, text, read(f".claude/classifiers/{n}/prompt.md"))
    return out
