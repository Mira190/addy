# Automatic Prompt and LLM-Program Optimization (2024 to Dec 2026): what reliably improves multi-stage pipelines

Scope note: research done 2026-12-10, about 15 tool calls. "Author-reported" means the results come from the paper that proposes the method. "Independent" means a third party ran someone else's method. Several 2026 arXiv items below are preprints I read only once. A few (e.g., the Terminal-Bench study) come from vendors comparing their own product, which is flagged where it applies.

## GEPA (reflective prompt evolution, Pareto frontier): gains, rollouts, feedback use, critiques, adoption

### Takeaway
GEPA is the strongest-documented prompt optimizer for multi-module DSPy programs in its authors' own results, with an average gain of roughly +10 to +13 points over baseline and about +3 to +7 over MIPROv2, using thousands of rollouts rather than GRPO's 24k. Independent 2026 work shows it can overfit badly at small N (30 examples), can hardcode task-specific content, and fails to transfer to new tasks in a continual setting. It is also matched by a simpler and cheaper ReAct-style optimizer.

### Cited Findings
- Paper: arXiv 2507.19457 (v1 25 Jul 2025, v2 14 Feb 2026), "Accepted to ICLR 2026 (Oral)". The abstract says it beats GRPO "by 6% on average and by up to 20%, while using up to 35x fewer rollouts" and beats MIPROv2 "by over 10%". — [arXiv abs](https://arxiv.org/abs/2507.19457)
- Qwen3-8B aggregate across 6 tasks (HotpotQA, IFBench, HoVer, PUPA, AIME-2025, LiveBench-Math): Baseline 45.23, GRPO 48.91 (+3.68), MIPROv2 47.84 (+2.61), GEPA 54.85 (+9.62), GEPA+Merge 52.40 (+7.17). — [GEPA HTML v2, Table 1](https://arxiv.org/html/2507.19457v2)
- GPT-4.1-mini aggregate: Baseline 53.03, MIPROv2 58.67 (+5.64), MIPROv2-No-Demos 57.14, GEPA 65.22 (+12.19), GEPA+Merge 66.36 (+13.33). — [GEPA HTML v2, Table 2](https://arxiv.org/html/2507.19457v2)
- Per-task non-uniformity (author-reported): GRPO beats GEPA on Qwen3-8B AIME (38.00 vs 32.00). MIPROv2 hurts AIME on Qwen (27.33 to 20.00). GEPA+Merge collapses IFBench on Qwen (38.61 to 28.23), which the authors attribute to fixed hyperparameters. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- Rollouts: GRPO used 24,000 per benchmark. GEPA used 1,839 (AIME/LiveBench) to 7,051 (HoVer) on Qwen3-8B. Most of the budget goes to validation-set tracking. Counting only train-set rollouts, GEPA hit its best score in 79 to 737 rollouts. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- GEPA prompts are "up to 9.2x shorter" than MIPROv2's, since GEPA writes instructions only and MIPROv2 adds few-shot demos. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- Feedback signal: the metric is extended to a feedback function μf that returns a score plus textual feedback from traces (compiler errors, failed rubric items). It can be module-specific, e.g., per hop. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- Pareto selection keeps, per training instance, the best candidates and prunes dominated ones. It samples parents in proportion to how many instances they lead on. In the ablation on Qwen3-8B it beat SelectBestCandidate by +6.05 and BeamSearch by +5.11. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- Cross-model transfer (author-reported): prompts optimized on Qwen3-8B and run on GPT-4.1-mini scored 62.03 (+9.00). That beats MIPROv2 (+5.64), TextGrad (+6.11) and Trace (+3.27), all of which were optimized directly on GPT-4.1-mini. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- Official FAQ: gains "with as few as 3 examples", but "Aim for 30-300 examples". Split 50/50 train/val when there are under 200 examples. Budget at least "15-30x of len(valset)" metric calls. Score-only feedback "significantly limits optimization quality". The FAQ names three overfitting types: score overfitting, prompt-level copying of training keywords, and task drift (e.g., a changed rating scale). The mitigation for the last two is constraint text in `side_info`. The recommended reflection LM is frontier-class (GPT-5.2 / Gemini-3 / Claude Opus 4.5). Cost claim: HotpotQA about $20 vs $300 for GRPO. — [GEPA FAQ](https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/faq.md)
- **Independent critique, small N (MAGE, arXiv 2607.11944, Jul 2026, single author):** GSM8K-Hard with 30 train / 50 test examples, gpt-4o-mini, 5 seeds. Seed prompt 62.4±2.7, GEPA **34.0±7.0**, CoT-math fixed prompt 70.0±2.5. MIPROv2+CoT went from 71.1±8.3 to 68.9±11.3 after optimization. OPRO and Self-Refine returned the seed unchanged. On BBH-Logic-Hard GEPA scored 79.2±2.4. The author concludes that fixed scaffolds can beat all reflective optimizers at low data, and that score-only (OPRO) or ungrounded critique (Self-Refine) did not improve prompts. Caveat: tiny test sets (1 question = 2 pts) and a re-implementation of GEPA. — [MAGE arXiv HTML](https://arxiv.org/html/2607.11944v1)
- **Independent critique, transfer and continual learning (arXiv 2607.14004, Wang/Kattakinda/Feizi, Jul 2026; vendor-affiliated, compares against their own RELAI-VCL):** Terminal-Bench 2.0, GPT-5.5 agent, 200 rollouts per phase, 12 Phase-1 tasks plus 10 new tasks. GEPA Phase 1: 70.8% vs baseline 62.5%. Transfer to the 22-task union: GEPA **54.5% vs baseline 56.8%**, i.e., below baseline. GEPA's prompt grew from 5 lines to 103 after Phase 1 and to 195 after Phase 2, with "sample-specific information that appeared to be hardcoded from the Phase 1 tasks". GEPA's code-mutation variant produced no valid candidate. The authors' conclusion is that "gains compounded only when regression control was built into" the optimizer. — [arXiv 2607.14004 PDF](https://arxiv.org/pdf/2607.14004)
- **Independent head-to-head (ReAPO, UiPath, arXiv 2611.36061, Nov 2026):** GPT-4.1-mini, mean of 5 runs. GEPA vs MIPROv2 vs Baseline: HotpotQA 68.5/62.7/39.3, HoVer 52.3/48.9/43.9, AIME 48.0/44.7/46.7, LiveBench 61.2/57.5/59.0, IFBench 50.8/51.6/48.4, PUPA 93.0/84.3/80.5. This independently confirms that GEPA > MIPROv2 on 5 of 6 tasks. ReAPO, a ReAct-agent optimizer with no Pareto search and no val split, roughly ties GEPA with overlapping CIs. It used 4,512 vs 23,619 total rollouts, about $17.4 vs $64.5 API cost, and about 5.3h vs 20.5h wall-clock with GPT-5. Caveat: this is still a competing method's authors running GEPA. — [ReAPO arXiv HTML](https://arxiv.org/html/2611.36061v1)
- ReAPO transfer to Qwen3.5-9B (prompts optimized on GPT-4.1-mini): GEPA gains survive, e.g., HoVer 36.9 to 49.9 and PUPA 83.7 to 90.5. AIME showed no gain (63.0 to 63.0). — [ReAPO arXiv HTML](https://arxiv.org/html/2611.36061v1)
- Derivative work in 2026 includes AdaGEPA (adaptive feedback allocation, arXiv 2609.39927) and medical-note error detection that uses a val set never shown to the reflector (arXiv 2602.22483). I saw only titles and snippets for these and did not verify their numbers. — [AdaGEPA](https://arxiv.org/pdf/2609.39927); [Medical notes](https://arxiv.org/pdf/2602.22483)
- Practitioner reports (self-reported, from the GEPA showcase or blogs):
  - Nubank LLM-judge eval accuracy rose from 68.88% to 88.89%.
  - Sutro: with 30 annotations, all optimized prompts exceeded 90% consistency, at a cost of about 15.4% more per call because prompts got longer.
  - TR Labs legal judges: about +13% average, but "full prompt rewrites cause context collapse".
  - Agenta: GEPA "struggled to merge all the useful information into one prompt".
  - Decagon: length regularization was needed because reflection accumulates details.
  - Sources: [GEPA use cases](https://gepa-ai.github.io/gepa/guides/use-cases/); [TR Labs blog](https://medium.com/tr-labs-ml-engineering-blog/our-journey-optimizing-llm-as-judge-evaluation-prompts-7ee087a1ccc8); [Agenta talk](https://ai.engineer/talks/X4dEHRzBLmc-judge-judge-building-llm-evaluators-that-actually); [Decagon](https://decagon.ai/blog/optimizing-gepa-for-production)
- Adoption: GEPA ships as a standalone library (gepa-ai/gepa) and as a DSPy optimizer. DSPy docs now have a "getting-started/gepa-optimization" path (I saw only the redirect stub, not the content). — [gepa repo](https://github.com/gepa-ai/gepa); [dspy.ai](https://dspy.ai/current/learn/optimization/optimizers/)

### Inferences
- GEPA's large gains appear on tasks with clear headroom and a rich per-instance feedback signal, measured with dozens to hundreds of val examples. With about 30 or fewer examples, the evidence is mixed and includes a case where it was far below the seed.
- The main failure mode is prompt bloat that encodes training-instance specifics. For a code-review pipeline with about 14 labeled bugs, this would look like finder prompts that name the specific bugs or files. Required guards: a length cap, an explicit "do not reference specific examples" constraint, and a held-out check.
- Rollout cost does not scale with model size. A full GEPA run is about 2k to 7k pipeline executions. With a pipeline made of several finders, dedupe and voting verifiers, each "rollout" is expensive, so a light budget plus per-module minibatches is the realistic option.

### Gaps
- I could not confirm GEPA's exact train/val/test split sizes per benchmark (they are in an appendix I could not read).
- I found no peer-reviewed independent replication. MAGE and the Terminal-Bench study are preprints, and the latter is vendor-affiliated.
- I did not check OpenReview reviews for the ICLR 2026 paper.

## DSPy MIPROv2, SIMBA, BootstrapFewShot: what they optimize, data needs, gains, overfitting

### Takeaway
BootstrapFewShot optimizes demos. MIPROv2 jointly optimizes instructions and demos with Bayesian search. SIMBA makes small rule- or demo-additions on hard mini-batches. MIPROv2 reliably helps on retrieval-heavy multi-hop QA, e.g., HotpotQA +15 to +23 points in both GEPA and ReAPO tables. It is weak or negative on math and reasoning tasks and at tiny N. DSPy's own guidance is about 200+ examples for heavy MIPROv2 runs.

### Cited Findings
- MIPROv2 independent numbers on GPT-4.1-mini, mean of 5 runs:
  - Gains: HotpotQA 39.3 to 62.7, HoVer 43.9 to 48.9, PUPA 80.5 to 84.3.
  - Losses: AIME 46.7 to 44.7, LiveBench 59.0 to 57.5.
  - Source: [ReAPO](https://arxiv.org/html/2611.36061v1)
- GEPA-paper MIPROv2 numbers: Qwen3-8B aggregate +2.61, but AIME fell from 27.33 to 20.00. MIPROv2-No-Demos beats full MIPROv2 on IFBench and PUPA for GPT-4.1-mini. — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- At 30 train examples, MIPROv2's optimizer step lowered accuracy (71.1 to 68.9) and increased variance (std 8.3 to 11.3). Gains came from the CoT scaffold, not the optimization. — [MAGE](https://arxiv.org/html/2607.11944v1)
- A practitioner blog on a 30-record dataset (10 train / 20 test) found MIPROv2 overfit even with regularization. — [Gitbook blog](https://lady-h-s-applied-data-science-wo.gitbook.io/applied-data-science-in-my-garden/lotus-queen/prompt-optimization/experiments-with-small-dataset)
- DSPy guidance (via search snippet of dspy.ai) suggests heavier MIPROv2 runs (e.g., 40+ trials) with about 200+ examples to avoid overfitting. — [dspy.ai optimizers](https://dspy.ai/learn/optimization/optimizers)
- SIMBA: a third-party skill guide advises against it below about 30 examples because mini-batch sampling needs data. It says candidates are evaluated on a fresh mini-batch to limit overfitting. This is a secondary source. — [SIMBA skill guide](https://skillselion.com/skills/lebsral/dspy-programming-not-prompting-lms-skills/dspy-simba)
- MIPROv2 is "not model adaptive": the same optimized prompt is used across different target models. — [PromptBridge arXiv 2512.01420](https://arxiv.org/html/2512.01420v1)
- MIPROv2 prompts contained 34% repetitive text (PrefPO 1.4%). TextGrad prompts grew up to 14.7x the initial length. — [PrefPO arXiv 2603.19311](https://arxiv.org/pdf/2603.19311)
- A DSPy multi-use-case study (arXiv 2507.03620):
  - Prompt-evaluator accuracy went from 46.2% to 64.0%.
  - Router went from 85.0% to 90.0%.
  - Guardrails showed "minor gains" and hallucination-in-code detection "selective enhancements".
  - The optimized router prompt did not help a cheaper model.
  - Source: [arXiv 2507.03620](https://arxiv.org/abs/2507.03620)

### Inferences
- For a verifier or judge prompt in a code-review pipeline, MIPROv2's demo bootstrapping can help if there are enough labeled candidates (true and false findings). With about 14 bugs, the demos would come from the same few bugs, which risks memorization.
- BootstrapFewShot (about 10+ examples) is the cheapest DSPy option for tiny sets, but it is effectively a demo selector, and its demos leak the eval set unless you hold out examples.

### Gaps
- I found no primary-source SIMBA benchmark numbers or SIMBA-vs-MIPROv2 head-to-head.
- I could not load DSPy optimizer docs pages; they redirected to stubs.
- I did not retrieve exact numbers from the original MIPROv2 paper (Opsahl-Ong et al., EMNLP 2024).

## TextGrad, OPRO, PromptBreeder, EvoPrompt, APE, ProTeGi: still competitive?

### Takeaway
These first-generation methods are mostly baselines now. In 2026 controlled comparisons, score-only methods (OPRO, APE) often fail to move off the seed or fall below zero-shot on capable models. Feedback-driven methods (ProTeGi, TextGrad) do better but produce bloated prompts.

### Cited Findings
- TextGrad: Nature vol. 639, pp. 609–616, March 2025 ("Optimizing generative AI by backpropagating language model feedback"). The preprint reports GPT-4o GPQA going from 51% to 55% and a 20% relative gain on LeetCode-Hard. These are largely instance or test-time solution optimization, not reusable prompt optimization. — [RePEc record](https://ideas.repec.org/a/nat/nature/v639y2025i8055d10.1038_s41586-025-08661-4.html); [arXiv 2406.07496](https://arxiv.org/html/2406.07496v1)
- TextGrad as a prompt optimizer on GPT-4.1-mini scored +6.11 aggregate, versus GEPA +12.19 (author-reported by the GEPA team). — [GEPA HTML v2](https://arxiv.org/html/2507.19457v2)
- "Prompt Optimization Is a Coin Flip" (AWS/HSBC, arXiv 2604.14585, rev. May 2026):
  - Setup: APE, OPRO, EvoPrompt, PromptBreeder and a DSPy-style bootstrap, each with about 100 candidates. Executors were Claude Haiku 4.5 and Nova Lite, with Sonnet 4.6 as judge.
  - Overall: "49% of 72 runs" on Haiku scored below zero-shot. Best gains on three tasks were only +0.6 to +1.1.
  - HelpSteer2 was the exception: EvoPrompt went from 68.0 to 74.8. On Nova Lite only 1 of 6 methods beat zero-shot there.
  - Train-test gaps reached +5.6.
  - The authors attribute success to an "exploitable output structure", i.e., a format the model can produce but does not default to.
  - Source: [arXiv 2604.14585](https://arxiv.org/html/2604.14585)
- MAGE: OPRO returned the seed unchanged on GSM8K-Hard. — [MAGE](https://arxiv.org/html/2607.11944v1)
- ICLR 2026 multimodal PO paper text baselines: APE 51.3 and ProTeGi 60.0 average. ProTeGi needs about 2x the calls (feedback plus refine). — [ICLR 2026 MPO paper](https://proceedings.iclr.cc/paper_files/paper/2026/file/6cb71a5c9585c9a9fdd246ae32b309d3-Paper-Conference.pdf)
- Cost-aware APO, 2,500 labeled products: ProTeGi had the best performance and was more cost-effective than OPRO or APE, but slower. — [arXiv 2507.15884](https://arxiv.org/pdf/2507.15884)

### Inferences
- The consistent pattern is that failure-grounded textual feedback is the necessary ingredient. Score-only search adds little on modern instruction-tuned models.

### Gaps
- I found no single 2025–2026 benchmark running all of these methods under a shared budget.
- The eyas reproduction README numbers (OPRO +8.7 pp etc.) have an unclear baseline and were not used.

## Meta-analyses, benchmarks, and cross-model transfer

### Takeaway
No authoritative cross-optimizer meta-analysis exists. The best 2026 evidence is several controlled studies, which agree on three points:
- Gains are task-dependent and frequently near zero on capable models.
- Variance across seeds is large, so 5 or more seeds are required.
- Transfer across models is partial: it is positive for GEPA-style instruction prompts in two author studies, but must be retested after every model update.

### Cited Findings
- Coupling in two-agent feed-forward pipelines (HotpotQA, MBPP, XSum):
  - The interaction term was never significant (p > 0.52), explaining 0.18–2.15% of variance vs 19–91% for question difficulty.
  - Recommendation: optimize stages independently if there is no interaction, and run a cheap headroom test. That test takes 10–20 candidates on 20 held-out items; a gain under about 2 points means a flat landscape.
  - The authors also advise retesting after every model update.
  - Source: [Coin Flip](https://arxiv.org/html/2604.14585)
- MAGE recommends reporting variance and using 5 or more seeds. Raising the candidate pool from 3 to 5 increased mean by 21.6 points but variance by about 3.7x. — [MAGE](https://arxiv.org/html/2607.11944v1)
- Transfer evidence:
  - GEPA Qwen to GPT-4.1-mini: +9.00. — [GEPA](https://arxiv.org/html/2507.19457v2)
  - GPT-4.1-mini to Qwen3.5-9B: GEPA and ReAPO gains largely preserved. — [ReAPO](https://arxiv.org/html/2611.36061v1)
  - DSPy router prompt did not help a cheaper model. — [2507.03620](https://arxiv.org/abs/2507.03620)
  - PromptBridge (Dec 2025) argues prompts need model-specific adaptation. — [PromptBridge](https://arxiv.org/html/2512.01420v1)
  - Transfer to new tasks (not new models) failed for GEPA on Terminal-Bench. — [2607.14004](https://arxiv.org/pdf/2607.14004)

### Inferences
- For a pipeline that will be moved to new Claude versions, treat optimized prompts as model-version-specific artifacts and re-run the eval on every model bump.

### Gaps
- I found no study of transfer specifically across successive versions of the same model family (e.g., Sonnet 4.5 to 4.6).

## Best practices for tiny datasets, Pareto selection, rich textual feedback

### Takeaway
With about 14 labeled bugs, the defensible recipe has five parts:
1. Use a strong fixed scaffold first.
2. Run a headroom test.
3. Run reflective optimization (GEPA-style) using verifier and judge rationales as the feedback.
4. Use Pareto, i.e., per-instance, candidate retention.
5. Apply hard length and anti-specificity constraints, with a val set the reflector never sees and regression gating on all prior cases.

### Cited Findings
- Rich textual feedback beats score-only. Per GEPA's FAQ, score-only "significantly limits optimization quality". MAGE found that OPRO and Self-Refine made no progress without failure cases. — [GEPA FAQ](https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/faq.md); [MAGE](https://arxiv.org/html/2607.11944v1)
- Pareto per-instance selection beat best-candidate selection by about 6 points in GEPA's ablation. This matters when different prompts catch different bugs, which is analogous to multiple finder lenses. — [GEPA](https://arxiv.org/html/2507.19457v2)
- Splits: 50/50 train/val under 200 examples. Use a val set never shown to the reflector. — [GEPA FAQ](https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/faq.md); [Medical notes paper](https://arxiv.org/pdf/2602.22483)
- Regression control (reject candidates that regress on prior tasks) was the factor that let gains compound. — [2607.14004](https://arxiv.org/pdf/2607.14004)
- Length regularization against detail accumulation. — [Decagon](https://decagon.ai/blog/optimizing-gepa-for-production)
- Small-label wins exist: Sutro reports +30.6 pp consistency with 30 annotations (vendor-reported). — [GEPA use cases](https://gepa-ai.github.io/gepa/guides/use-cases/)
- Multi-objective judge optimization has its own failure modes ("When Gradients Collide", arXiv 2605.26046). I saw only the title and did not verify it. — [arXiv 2605.26046](https://arxiv.org/pdf/2605.26046)

### Inferences
- With 14 bugs, any optimizer's measured gain of a few points is within noise, since 1 bug is about 7 points of recall. Use repeated runs (multiple seeds and sampling) and report CIs.
- The safest optimization targets are the verifier prompts. They see many candidates (true and false positives) per PR, which gives far more labeled decisions than the 14 bugs. Their rationales are natural μf feedback text.
- Finder prompts are the riskiest to optimize, because there are few positives per lens and a high hardcoding risk.
- Clean PRs are essential as false-positive guards in the val set.

### Gaps
- I found no published study on optimizing code-review pipelines specifically.

## Newest mid/late-2026 work

### Takeaway
The 2026 trend runs in three directions:
- Simpler agentic optimizers (ReAPO) matching GEPA at 2–7x lower rollout cost.
- Harness and code-level optimization beyond prompts (Meta Harness, RELAI-VCL).
- Stability and continual-learning critiques that emphasize variance, overfitting and regression control.

### Cited Findings
- ReAPO (Nov 2026): a ReAct agent proposes and edits prompts, with rollouts fixed at (R+1)×|D_train| and R=5. On GPT-5 it reaches AIME 54.0 vs GEPA's 44.7 and HoVer 59.1 vs 54.6. Its authors argue "a test split does not prevent overfitting, but it reveals its practical consequence". — [ReAPO](https://arxiv.org/html/2611.36061v1)
- Terminal-Bench lifelong average: RELAI-VCL 76.4%, GEPA 66.0%, Meta Harness 64.6%, baseline 58.7%. This is vendor-authored. — [2607.14004](https://arxiv.org/pdf/2607.14004)
- Other 2026 items, for which I saw titles and snippets only and did not verify numbers:
  - Segment-level APO (2608.11219) claims to beat APE, OPRO, EvoPrompt and GEPA.
  - AgentGrad (2609.08572): intervention-guided PO for multi-agent systems.
  - PromptOps (2611.07123): re-optimizing judges after drift.
  - Sources: [Segment-level APO](https://arxiv.org/pdf/2608.11219); [AgentGrad](https://arxiv.org/pdf/2609.08572); [PromptOps](https://arxiv.org/pdf/2611.07123)

### Inferences
- The practical frontier for a small team is a cheap reflective loop with regression gating, not heavy evolutionary search.

### Gaps
- I did not fetch AgentGrad or PromptOps, so their numbers are unknown.
- The Dec 2026 literature may contain items not surfaced by search.
