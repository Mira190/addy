# Self-improvement and learning-from-feedback for LLM code review / SWE agents, and evaluation hygiene (2024 to Dec 2026)

Scope note: research done 2026-12-10, about 20 tool calls. Most production numbers are vendor self-reports, and I mark them that way. Several 2026 arXiv papers (PROBE, RTLReviewBench, CodeReviewBench, FineCR, "Bigger Isn't Always Better") turned up through search. I read the abstracts for PROBE, RTLReviewBench and "Bigger Isn't Always Better". For the others I saw only search snippets.

## Q1. Industry code-review systems that learn from reviewer reactions or "learnings": what they store, and what improvement they report

### Takeaway
Every major vendor has converged on the same loop: (1) collect implicit and explicit signals (whether a comment was fixed by merge, thumbs up/down, replies, human comments on bugs the bot missed), (2) distill them into natural-language rules or "learnings" scoped to a repo or org, (3) promote or demote those rules based on later signal. The headline metric is "resolution / addressed rate", which an LLM judges at merge time. Cursor publishes the most detailed numbers: 52% rose to about 78% over about 9 months. Part of that came from architecture (agentic redesign), part from learned rules, and the two are not separated. None of the improvement numbers has been independently audited.

### Cited Findings
**Cursor Bugbot (vendor claims)**
- Learning uses three signals from merged PRs: reactions to Bugbot comments (a downvote means the finding was not useful), replies explaining what was wrong, and human-reviewer comments flagging bugs Bugbot missed. These become candidate rules, which are scored against incoming PRs. A candidate becomes active as signal accumulates, and an active rule with "consistent negative signal" is disabled. Users can edit or delete rules. — [Cursor, "Bugbot learning"](https://cursor.com/blog/bugbot-learning)
- More than 110,000 repos enabled learning in beta, producing more than 44,000 learned rules. The resolution rate is "nearing 80%". — [Cursor, Bugbot learning](https://cursor.com/blog/bugbot-learning); the changelog says 78% is "the highest to date" — [Cursor changelog 04-08-26](https://cursor.com/changelog/04-08-26)
- Cursor's cross-vendor table (public repos only, judged by Cursor's own LLM):

  | Tool | Resolution rate | PRs |
  |---|---|---|
  | Bugbot | 78.13% | 50,310 |
  | Greptile | 63.49% | 11,419 |
  | CodeRabbit | 48.96% | 33,487 |
  | Copilot | 46.69% | 24,336 |
  | Codex | 45.07% | 19,384 |
  | Gemini Code Assist | 30.93% | 21,031 |

  [Cursor](https://cursor.com/blog/bugbot-learning). The post gives no judge-accuracy figure, no promotion thresholds and no time window. A competitor grading competitors with its own metric is not independent evidence.
- Resolution rate is defined as an LLM deciding, at merge time, whether the author actually fixed each flagged bug. Cursor says spot checks with PR authors found the LLM classified "nearly all" correctly, but gives no number. — [Cursor, "Building Bugbot"](https://cursor.com/blog/building-bugbot)
- Path from v1 (July 2025) to v11 (January 2026): resolution rate went from 52% to over 70%, bugs flagged per run from 0.4 to 0.7, and resolved bugs per PR from about 0.2 to about 0.5. This came from about 40 major experiments, and "many" of them regressed metrics. The largest gain came from the fall-2025 move to a fully agentic design. Early in development, running 8 parallel bug-finding passes over randomly reordered diffs and taking a majority vote, plus a validator model for false positives and deduplication, was one of the most effective quality gains. The offline eval is "BugBench", a curated set of real diffs with human-annotated bugs. Online evaluation uses resolution rate. — [Cursor, Building Bugbot](https://cursor.com/blog/building-bugbot)

**CodeRabbit (docs)**
- "Learnings" are an org-level database of review preferences, created mainly from chat replies to CodeRabbit comments. The docs advise replying on the specific line. Each learning is scoped to a file path, a repo or the whole org. A learning is applied only when relevant to the changed code. Learnings can be edited in a dashboard, can require approval, and are stored only when data retention is on. Formal standards belong in guidelines or instruction files (CLAUDE.md and copilot-instructions.md are read as guidelines, not learnings). — [CodeRabbit docs, Learnings](https://docs.coderabbit.ai/knowledge-base/learnings)
- CodeRabbit has a blog post titled "Why emojis suck for reinforcement learning", arguing that emoji reactions are a poor RL signal. I saw only the title and did not read it. — [DEV Community / CodeRabbit](https://dev.to/coderabbitai/why-emojis-suck-for-reinforcement-learning-clc)
- I found no published before/after improvement number from CodeRabbit.

**Greptile (docs)**
- Signals:
  - 👍/👎 only; other emoji are treated as neutral.
  - Replies: positive, dismissive, or context-setting.
  - Whether each comment was addressed: first and last commit of the PR are compared.
  - Repeated human review comments, from which Greptile infers custom rules.
- Comments that keep going unaddressed lose priority. One example suppresses a semicolon nit "after 3 ignores". Security and logic issues are described as never suppressed. — [Greptile docs, memory & learning](https://www.greptile.com/docs/how-greptile-works/memory-and-learning)
- Learning from replies was added in the May 2026 changelog. — [Greptile training docs](https://greptile.com/docs/code-review/training-the-learning-system)
- The docs claim "80% reduction in ignored comments" and "3x higher suggestion adoption rate", with no baseline, sample size or time period. These are marketing-style figures. — [Greptile docs](https://www.greptile.com/docs/how-greptile-works/memory-and-learning)
- The analytics dashboard reports addressed rate over time and treats a low rate as a sign of noisy rules. — [Greptile docs](https://greptile.com/docs/code-review/training-the-learning-system)

**GitHub Copilot code review (vendor)**
- Moved to an agentic, tool-calling architecture, generally available in March 2026. — [GitHub changelog 2026-03-05](https://github.blog/changelog/2026-03-05-copilot-code-review-now-runs-on-an-agentic-architecture/)
- "60 million reviews" post:
  - 71% of reviews surface actionable feedback.
  - The agentic shift gave an "initial 8.1% increase in positive feedback" (thumbs).
  - Experiments with more shell tools brought more positive feedback, more high-severity findings and fewer nits.
  - [GitHub blog](https://github.blog/news-insights/company-news/60-million-copilot-code-reviews-and-counting/)
- September 2026: Copilot auto-resolves its own comments when a pushed commit addresses them. — [GitHub changelog 2026-09-11](https://github.blog/changelog/2026-09-11-auto-resolution-and-analysis-updates-in-copilot-code-review)
- November 2026: Repository insights shows "comments addressed" and "high-severity comments addressed", also available through the usage metrics API. — [GitHub changelog 2026-11-17](https://github.blog/changelog/2026-11-17-track-copilot-code-review-outcomes-in-repository-insights?from=bd_signal)
- I found no published learned-memory mechanism for Copilot code review.

**Anthropic Claude Code Review (vendor)**
- Agents search for bugs in parallel, a separate set of agents verifies findings to filter false positives, and the survivors are ranked by severity. Internally, engineers marked fewer than 1% of findings incorrect. PRs over 1,000 lines get findings 84% of the time, PRs under 50 lines 31%. Average cost per review is about $15–25. — [Anthropic/Claude blog](https://claude.com/blog/code-review); [InfoQ](https://infoq.com/news/2026/04/claude-code-review); [heise](https://heise.de/-11205497)
- "<1% marked incorrect" measures explicit negative marks, not true precision. Unmarked findings are not counted as false positives. I did not find a published learning-from-feedback mechanism.

**Google (peer-reviewed / industry papers)**
- ML-suggested edits that resolve *human* reviewer comments: authors address 7.5% of all reviewer comments by applying an ML-suggested edit (ICSE-SEIP 2024). The conference listing says "almost 5%", possibly about 10% with a newer model. — [Google Research pub](https://research.google/pubs/resolving-code-review-comments-with-machine-learning/); [ICSE 2024 listing](https://conf.researchr.org/details/icse-2024/icse-2024-software-engineering-in-practice/35/Resolving-Code-Review-Comments-with-Machine-Learning); [Google blog 2023](https://research.google/blog/resolving-code-review-comments-with-ml/)
- AutoCommenter (best-practice comments): about 40% estimated resolution rate, from offline analysis of later code changes. — [arXiv 2405.13565](https://arxiv.org/pdf/2405.13565)

**ByteDance BitsAI-CR (industry paper, FSE 2025)**
- Two-stage pipeline: RuleChecker detects candidates, ReviewFilter verifies them. Peak precision is 75.0%. The "Outdated Rate" (flagged lines later modified, a proxy for action taken) is 26.7% for Go. More than 12,000 weekly active users.
- A "data flywheel" uses Outdated Rate and precision to adjust review rules and prune low-value ones, and the paper reports consistent improvement over time.
- [arXiv 2501.15134](https://arxiv.org/abs/2501.15134)
- One secondary summary claims human reviewers have a 35–46% Outdated Rate. I could not confirm this in the primary text. — [emergentmind](https://www.emergentmind.com/papers/2501.15134)

### Inferences
- The shared design (implicit outcome signal → natural-language rule → gated promotion and demotion) is the closest analogue to a "self-improvement loop" for a multi-lens review pipeline. The rules are stored as prompt context, not weights.
- Two levers make up the largest reported gains, and they are confounded in the numbers:
  - Architecture: agentic context gathering, parallel passes with voting, verifier filtering. Cursor attributes its biggest jump to the agentic redesign.
  - Learning: rules and memory.
  The vendor numbers do not separate them.
- "Addressed/resolution rate" is a precision-like online metric judged by an LLM. It rewards cutting low-value comments, so it can rise while recall falls. Cursor's bugs-per-run and resolved-bugs-per-PR are the counter-metrics that guard against this, and a review pipeline should track something similar.

### Gaps
- Graphite Diamond and Meta: not researched (tool budget), so no confirmed data.
- No independent audit of any vendor's resolution-rate or false-positive claim. No published accuracy for the LLM resolution judges.
- No published ablation separating learned-rule gains from model or architecture gains.

## Q2. Research on learning from review feedback, and synthetic-bug / self-play methods for bug finding

### Takeaway
Synthetic bug injection is now the main way to scale SWE training signal (SWE-smith, Self-play SWE-RL). It produces real gains on repair benchmarks. For *bug detection / review*, the evidence consistently shows synthetic bugs are much easier than real ones, so they are useful as training or regression signal and misleading as a capability estimate.

### Cited Findings
- **SWE-smith** (Stanford et al., NeurIPS 2025): injects bugs that break existing tests in real Python repos. About 50k instances from 128 repos. Fine-tuning Qwen2.5-Coder-32B on about 5k Claude 3.7 trajectories gave SWE-agent-LM-32B 40.2% on SWE-bench Verified (+33.4 pts). About $0.006 and 10.6 s per instance. Limitations: no hidden tests, so it is less suited to evaluation, and bug realism versus real issues "would need further analysis". — [arXiv 2504.21798](https://arxiv.org/abs/2504.21798)
- **Self-play SWE-RL (SSR)** (Wei et al., Meta, arXiv Dec 2025, ICML 2026): one LLM acts as both bug injector and solver, trained jointly with RL. The injector writes a bug patch plus a test-weakening patch. The solver gets no issue text. Gains: +10.4 on SWE-bench Verified and +7.8 on SWE-Bench Pro. Ablations: injection-only and repair-only variants are both significantly worse. Naive injection prompts produced trivial one-line bugs, and a "removal-oriented" injection strategy worked better. — [arXiv 2512.18552](https://arxiv.org/pdf/2512.18552); [PMLR v306](https://proceedings.mlr.press/v306/wei26x.html)
- A competing 2026 paper, Socratic-SWE, claims SSR plateaus earlier over more iterations. This is a competitor's claim, not a replication. — [arXiv 2606.07412](https://arxiv.org/pdf/2606.07412)
- SWE-growth (teacher-guided adaptive self-play), late 2026: appeared in search; I did not read it. — [arXiv 2611.23876](https://arxiv.org/pdf/2611.23876)
- LLM mutation (study on 851 real Java bugs): LLM-generated mutants are more diverse and behaviorally closer to real bugs, with higher fault-detection rate. Rule-based tools are better on compilability and on avoiding duplicate or equivalent mutants. — [arXiv 2406.09843](https://arxiv.org/html/2406.09843v4)
- MegaBugFix (2026): diff-based LLM corruption, reportedly avoiding "overly simplistic bugs" (snippet only). — [arXiv 2606.29088](https://arxiv.org/abs/2606.29088)
- Learning from accept/reject feedback in research: BitsAI-CR's rule-pruning flywheel (above) is the clearest published instance. I did not find a 2025–26 paper reporting RL from accepted or rejected review comments with numbers.

### Inferences
- For a small eval of about 14 bugs, seeded bugs are a cheap way to grow a *regression / sanity* split. Use LLM or diff-based injection, not single-operator mutation, and prefer "remove a guard or check" style injections, following SSR's observation. Keep that split separate from real-bug results. Do not report the two together.

### Gaps
- No primary-source numbers found for "comment usefulness" classifiers or reward models trained on review accept/reject labels (not searched deeply).

## Q3. Mutation / seeded-bug evals for growing an eval set, and their pitfalls

### Takeaway
Synthetic-to-real gaps for review tasks are very large, up to an order of magnitude. Matched comparisons on the same code are the most convincing evidence. Real-PR evals also show low recall and low *measured* precision, even though most findings are valid. Partial reference labels therefore undercount true positives.

### Cited Findings
- "Bigger Isn't Always Better" (April 2026; 5 LLMs, 100 synthetic and 50 real bug-fix PRs):
  - Best F1 drops from 0.847 on synthetic bugs to 0.066 on real PRs (-92%). Synthetic-only evaluation "dramatically overestimates model capability".
  - Diff size is the dominant predictor: F1 is 0.657 on diffs under 10 lines and 0.043 on diffs over 150 lines.
  - Near-zero recall on performance bugs.
  - Haiku 4.5 beat Sonnet 4.6 (F1 0.365 vs 0.343), and this was confirmed on the Martian benchmark.
  - [arXiv 2606.15689](https://arxiv.org/abs/2606.15689)
- RTLReviewBench (November 2026; 114 matched buggy/correct Verilog pairs, 12 models):
  - Models miss far fewer injected bugs than real ones on the same designs. A search summary gives 28/504 real vs 9/504 synthetic misses; I did not confirm these counts in the abstract.
  - Reviewers produce "more than five false rejections for every missed bug".
  - Sampling plus majority voting did not help.
  - Where the reasoning appears in the output mattered.
  - [arXiv 2611.21678](https://arxiv.org/abs/2611.21678)
- PROBE (ETH/Vechev group, October 2026; 2,457 maintainer-fixed bugs, 20 repos):
  - All frontier agents have recall below 21% (stronger models go from about 8% to 17%).
  - Precision against the reference is below 9% and does not improve with stronger models.
  - LLM and human evaluators judged 85% of findings valid, so agents find *different* bugs than maintainers fix.
  - [arXiv 2610.35987](https://arxiv.org/abs/2610.35987)
- CodeReviewBench (2026, tools): median precision 63.4%, median recall 35.5%. CodeRabbit ranks #1 in recall (48.9%) but #14 in precision (51.2%). Snippet only. — [arXiv 2611.26942](https://arxiv.org/pdf/2611.26942v1)
- Martian Code Review Benchmark offline track: 50 real PRs from 5 repos with human-curated golden comments (per search summary). — cited in [arXiv 2606.15689](https://arxiv.org/html/2606.15689v1)
- FineCR (December 2026): 500 actionable review comments from 240 real PRs in 10 SWE-bench Python repos (snippet only). — [arXiv 2612.01019](https://arxiv.org/html/2612.01019v1)
- DebugBench's counter-view: its LLM-injected bugs are not significantly different from real ones. This rests on LLM judgments of realism, not detection rates, so it is weaker evidence. — [arXiv 2401.04621](https://arxiv.org/pdf/2401.04621)
- Older fuzzing literature: injected bugs differ from organic bugs, which lets tools "optimize for the benchmark". — [arXiv 2208.11088](https://arxiv.org/pdf/2208.11088)

### Inferences
- With a labeled set of 14 bugs, unlabeled extra findings are not necessarily false positives (see PROBE). Precision should be adjudicated (labeled valid / invalid / unknown) rather than computed against the bug list alone.
- Stratify results by diff size and bug class. Gains on small, local bugs say little about large diffs.
- RTLReviewBench's finding that voting did not help and that false rejections dominate is a caution for verifier-voting pipelines. Measure verifier false-reject rate on known-good code (correct-code controls), not only miss rate.

### Gaps
- Exact real-vs-synthetic miss counts in RTLReviewBench not verified from full text. CodeReviewBench and FineCR details not read.

## Q4. Evaluation hygiene for iterative improvement on small, noisy evals

### Takeaway
With tens of cases, single-run point estimates differ by more than typical prompt-tweak effects. Reporting needs standard errors (clustered by PR/repo) and paired comparisons, plus repeated sampling per case. Iterating on the same set overfits it: optimized prompts show a 5–20 pt train/test gap. A locked holdout used rarely, plus judge-bias controls, are the standard defenses.

### Cited Findings
- Miller (Anthropic), "Adding Error Bars to Evals":
  - Report the SEM with every score.
  - Cluster standard errors on the unit of randomization. Clustered SEs can be over 3x the naive ones.
  - Compare models with *paired* differences, SEs, CIs and correlations.
  - [arXiv 2411.00640](https://arxiv.org/abs/2411.00640); [Anthropic research](https://www.anthropic.com/research/statistical-approach-to-model-evals)
- Small-cluster caveat: clustered SEs are typically trusted only above about 30–50 clusters (rule of thumb). — [Wikipedia, clustered SEs](https://en.wikipedia.org/wiki/Clustered_standard_errors)
- Small-sample correction: the errorbars tool uses t with G-1 degrees of freedom. — [errorbars PyPI](https://pypi.org/project/errorbars/)
- OPRO (LLMs as optimizers): training accuracy of optimized instructions ran 5%–20% above test accuracy. The authors suggest larger training sets and early stopping. — [arXiv 2309.03409](https://arxiv.org/pdf/2309.03409)
- Harness evolution (2026): held-out evaluation alone can miss overfitting. The paper proposes attributing deltas to individual harness changes. Snippet only. — [arXiv 2610.22466](https://arxiv.org/pdf/2610.22466)
- Practitioner guidance:
  - Lock the holdout until changes are committed, and hide holdout failures.
  - Use a third dataset once at the end.
  - Repeated tuning against a "held-out" set is leakage.
  - These are blogs, not peer-reviewed. — [DEV "Tuning-set pass rate is not an eval"](https://dev.to/byteio_3726/tuning-set-pass-rate-is-not-an-eval-1204); [Tom Silver, "Prompt fiddling considered harmful"](https://tomsilver.github.io/blog/2026/prompt-fiddling); [Towards AI, "The Eval Trap"](https://pub.towardsai.net/the-eval-trap-your-benchmark-is-part-of-your-product-938fd0fb286c); [Mistral optimizer docs](https://docs.mistral.ai/studio/observability/evaluations/optimization)
- LLM-as-judge bias:
  - Code-judge studies isolate position, verbosity, authority and self-enhancement cues, and argue that reported judge performance may partly reflect prompt artifacts. — [arXiv 2604.16790](https://arxiv.org/pdf/2604.16790)
  - Self-preference bias. — [arXiv 2410.21819](https://arxiv.org/pdf/2410.21819)
  - Verbosity and self-enhancement effects largely reduce to position bias interacting with quality gaps. — [arXiv 2406.07791](https://arxiv.org/html/2406.07791v1)
  - Nine debiasing strategies compared; position swapping is the most common. — [arXiv 2604.23178](https://arxiv.org/pdf/2604.23178)
  - Code judges examined for position, verbosity and self-enhancement. — [arXiv 2507.16587](https://arxiv.org/pdf/2507.16587)
  - Homogeneous multi-agent debate adds no new evidence ("More Debate, Same Evidence", title/snippet only). — [arXiv 2608.00243](https://arxiv.org/pdf/2608.00243)
- Contamination: no 2025–26 primary source on contamination specific to code-review evals was retrieved in this pass. SWE-smith notes that synthetic instances lack hidden tests and are less suited to evaluation. — [arXiv 2504.21798](https://arxiv.org/abs/2504.21798)

### Inferences
- Rough statistics for about 14 binary cases (my calculation, not sourced):
  - At a true detection rate of 50%, the SE is about sqrt(.25/14) ≈ 0.13, so a 95% CI is about ±26 pts.
  - Wilson intervals are better near 0 or 1.
  - An unpaired comparison needs differences of more than 30 pts to be credible. A paired analysis (McNemar or sign test on discordant cases) across the same 14 bugs is much more sensitive and is the right test.
  - Repeated runs per case (k ≥ 3–5) average out sampling noise, but they do not add independent cases. Cluster by bug/PR.
- Practical hygiene for a finder + voting-verifier pipeline:
  1. Split into a dev set and a locked holdout (or rotate with leave-one-repo-out). Count holdout looks.
  2. Grow the dev set with seeded/injected bugs, and real held-out PRs for the final check.
  3. Report recall on real bugs separately from synthetic bugs.
  4. Add correct-code / clean-PR controls to measure verifier false rejections.
  5. Adjudicate unlabeled findings rather than counting them as false positives.
  6. If an LLM judges matches, use a different model family from the finders, randomize order, and spot-check against human labels.
  7. Track a recall-type counter-metric (bugs flagged per PR, resolved bugs per PR) next to any precision/addressed metric, as Cursor does.
- Vendor online metrics (addressed rate) are the production analogue of a precision metric. For a handful of real PRs, "would the author have fixed this" is a reasonable label, but with n this small it is anecdotal.

### Gaps
- No direct source found on the statistical power of code-review evals with tens of cases; the numbers above are my own calculation.
- Contamination of public PR-based review benchmarks: not researched in depth.
- Newest mid/late 2026 work: I found titles (PROBE Oct 2026, RTLReviewBench Nov 2026, CodeReviewBench, FineCR Dec 2026, CIVER causal-intervention verification [arXiv 2610.36010](https://arxiv.org/pdf/2610.36010), adaptive code-revision attacks on AI PR reviewers [arXiv 2610.05399](https://arxiv.org/pdf/2610.05399), Sphinx PR review benchmark [arXiv 2601.04252](https://arxiv.org/pdf/2601.04252)) but read only some abstracts. CIVER, Sphinx and the attack paper are unread.
