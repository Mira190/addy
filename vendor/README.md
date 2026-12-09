# Vendored: addyosmani/agent-skills

`vendor/agent-skills/` is an unmodified export (`git archive`) of Addy Osmani's
public repository https://github.com/addyosmani/agent-skills (MIT License, see
`vendor/agent-skills/LICENSE`), pinned at commit

    57d90c8b288b6d87787e6451f24af6e095ef4488  (2026-12-02)

It is the code Addy publishes alongside the practices he posts about. The parts
closest to this repo's pipeline:

| Path | What it is | Related addyflow piece |
|---|---|---|
| `agents/code-reviewer.md`, `agents/security-auditor.md` | Reviewer subagent definitions | `addyflow/review/` (finders, `--security`) |
| `skills/code-review-and-quality/` | Review checklist and severity guidance | `templates/REVIEW.md` |
| `skills/doubt-driven-development/` | Adversarial checking of claims | verifier votes in `addyflow/review/engine.py` |
| `skills/constraint-driven-development/` (incl. `scripts/quality-gate.mjs`) | Constraints and a quality-gate script | `addyflow/verify.py`, `templates/pipeline.yml` |
| `skills/shipping-and-launch/`, `skills/ci-cd-and-automation/` | Flags, staged rollout, rollback, CI gates | `addyflow/gate.py` (`rollout_readiness`), `templates/github/workflows/addyflow.yml` |
| `.claude/commands/review.md`, `.claude/commands/ship.md` | Slash commands | `addyflow review`, `addyflow gate` |
| `hooks/` | Session-start and cache hooks (with tests) | hook wiring in `templates/.claude/settings.json` |

To update: replace the directory with a fresh `git archive` of upstream and
change the commit above. Don't edit files under `vendor/agent-skills/` in place.
