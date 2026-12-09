"""Model backends.

Every agent in the pipeline (finder, verifier, classifier, disprover) is a
single structured call: a system prompt, a user prompt and a JSON schema the
answer must satisfy. Keeping agents this narrow is deliberate. Addy's rule of
thumb is to keep a subagent only "when the work is parallel, needs fresh
context or one agent really can't pick the right tools" (2114967833708732607).
Finders and verifiers qualify on the first two counts: they run in parallel and
each must start without the author's conversation.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Callable, Protocol


class Backend(Protocol):
    def complete_json(
        self, *, role: str, system: str, prompt: str, schema: dict[str, Any], effort: str,
        shared: str = "",
    ) -> dict[str, Any]: ...


class RefusalError(RuntimeError):
    pass


class AnthropicBackend:
    """Claude via the official Anthropic SDK, with structured JSON output.

    Uses adaptive thinking and an explicit effort (Opus 5.5 defaults to medium).
    Opts into the server-side refusal fallback so a declined request is re-run
    on a fallback model instead of silently stopping the review.
    """

    def __init__(self, model: str = "claude-opus-5-5", max_tokens: int = 16000):
        import anthropic  # imported lazily so offline tests need no SDK

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.max_tokens = max_tokens
        self.usage: dict[str, dict[str, int]] = {}
        self._usage_lock = threading.Lock()

    def _record_usage(self, role: str, response) -> None:
        """Per-stage token accounting, so effort and max_tokens can be tuned on
        measured numbers instead of guesses (harness-audit: 'no token accounting')."""
        u = getattr(response, "usage", None)
        stage = role.split(":", 1)[0]
        with self._usage_lock:
            row = self.usage.setdefault(stage, {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                "cache_read_input_tokens": 0,
                                                "cache_creation_input_tokens": 0, "truncated": 0})
            row["calls"] += 1
            if response.stop_reason == "max_tokens":
                row["truncated"] += 1
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                      "cache_creation_input_tokens"):
                row[k] += int(getattr(u, k, 0) or 0)

    def complete_json(self, *, role, system, prompt, schema, effort, shared=""):
        # `shared` is the material every parallel call of one stage sees (rules,
        # diff, surrounding code). It goes first, behind a cache breakpoint, so the
        # N finders and N*k verifiers pay for it once instead of N times.
        content = []
        if shared:
            content.append({"type": "text", "text": shared, "cache_control": {"type": "ephemeral"}})
        content.append({"type": "text", "text": prompt})
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            thinking={"type": "adaptive"},
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        )
        self._record_usage(role, response)
        if response.stop_reason == "refusal":
            raise RefusalError(f"{role}: model declined the request")
        if response.stop_reason == "max_tokens":
            raise RuntimeError(f"{role}: output hit max_tokens; raise the limit")
        text = next(b.text for b in response.content if b.type == "text")
        return json.loads(text)


class ScriptedBackend:
    """Deterministic backend for tests, evals and dry runs.

    `handler(role, prompt) -> dict` decides each answer. Calls are recorded so
    tests can assert on what each agent was shown (for example, that a
    verifier never sees the finder's reasoning).
    """

    def __init__(self, handler: Callable[[str, str], dict[str, Any]]):
        self.handler = handler
        self.calls: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()

    def complete_json(self, *, role, system, prompt, schema, effort, shared=""):
        full = f"{shared}\n\n{prompt}" if shared else prompt
        with self._lock:
            self.calls.append((role, system, full))
        return self.handler(role, full)


def make_backend(name: str, model: str) -> Backend:
    if name == "anthropic":
        return AnthropicBackend(model=model)
    if name == "none":
        return ScriptedBackend(lambda role, prompt: _empty_answer(role))
    raise ValueError(f"unknown backend {name!r}")


def _empty_answer(role: str) -> dict[str, Any]:
    if role.startswith("finder"):
        return {"findings": []}
    if role.startswith("verifier"):
        return {"valid": False, "reason": "no backend", "citations": []}
    if role.startswith("disprover"):
        return {"disproved": False, "reason": "no backend"}
    return {}
