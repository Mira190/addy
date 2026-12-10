# Continual learning for LLM agents via experience memory and test-time learning (2023 – Dec 2026)

Scope note: research done 2026-12-10 with about 20 search and fetch calls. Many 2025–2026 numbers come from arXiv abstracts only, and the notes say so where that applies. "Author claim" means the paper's own reported result. "Independent" means a different group evaluated the method. Several late-2026 arXiv IDs (26xx.xxxxx) were checked only at the abstract level.

## 1. What do the main experience-memory methods store, how much do they gain, and how do they behave when feedback is noisy or missing?

### Takeaway
Prompt and memory methods report large gains: ACE gets +10.6 pts on agents and +8.6 on finance; ReasoningBank gets +8.3 pts on WebArena; AWM gets +51% relative on WebArena; Dynamic Cheatsheet takes GPT-4o from 10% to 99% on Game of 24. All of these are author claims. Every gain is largest when the feedback is ground truth or comes from executing the task. ACE's own paper shows that, with no labels and no reliable signal, both ACE and Dynamic Cheatsheet can fall **below the no-memory baseline**. An independent EMNLP 2026 budget-matched study found that AWM, ASI and ReasoningBank often **do not beat a vanilla agent given the same token budget**.

### Cited Findings
**ACE (Agentic Context Engineering, arXiv 2510.04618, author claims)**
- Architecture: a Generator produces trajectories, a Reflector extracts lessons from successes and errors, and a Curator emits compact "delta entries." Non-LLM logic merges those entries into the context. The context is a list of itemized bullets. Each bullet has a unique ID and counters for how often it was marked helpful or harmful, and holds a strategy, a domain concept or a failure mode. In "grow-and-refine," new bullets are appended, existing ones are updated in place, and semantic-embedding dedup runs either after each delta or lazily when the context window is exceeded. — [ACE HTML](https://arxiv.org/html/2510.04618)
- Headline: +10.6 on agents and +8.6 on finance. It matches the top AppWorld production agent on average and beats it on test-challenge, using a smaller open-source model. — [ACE abstract](https://arxiv.org/abs/2510.04618)
- AppWorld average (DeepSeek-V3.1): ReAct baseline 42.4. Offline with ground-truth labels: ICL 46.0, GEPA 46.4, ACE 59.4. **Offline without labels: ACE 57.2.** Online without labels: Dynamic Cheatsheet (CU) 51.9, ACE 59.5. IBM CUGA on the leaderboard: 60.3. — [ACE HTML](https://arxiv.org/html/2510.04618)
- Finance (FiNER / Formula): base 70.7 / 67.5. Offline with labels, ACE gets 78.3 / 85.5 (avg 81.9) against GEPA's 72.5 average. Offline without labels, ACE averages 77.1. Online with labels, 76.6. **Online without labels: FiNER 67.3, which is below the 70.7 base**, Formula 78.5, avg 72.9. Dynamic Cheatsheet without labels averages 65.4 on finance, which is −3.7 against the base. The paper says "both ACE and other adaptive methods such as Dynamic Cheatsheet may degrade" when reliable feedback is missing. — [ACE HTML](https://arxiv.org/html/2510.04618)
- Cost: 82.3% lower adaptation latency and 75.1% fewer rollouts than GEPA on AppWorld offline. 91.5% lower latency and 83.6% lower token cost than DC on FiNER online. — [ACE HTML](https://arxiv.org/html/2510.04618)
- Stated limitation: "reliance on a reasonably strong Reflector." A weak Reflector makes the context noisy or harmful. Some tasks, such as HotPotQA, prefer concise instructions. — [ACE HTML](https://arxiv.org/html/2510.04618)

**Dynamic Cheatsheet (arXiv 2504.07952, author claims)**
- The model keeps an evolving cheatsheet of strategies and code snippets at test time, "without needing explicit ground-truth labels or human feedback." Reported results: Claude 3.5 Sonnet AIME accuracy "more than doubled"; GPT-4o Game of 24 went from 10% to 99%; balancing equations went to near-perfect from about 50%; GPQA-Diamond +9%; MMLU-Pro +8% (Claude). — [DC abstract](https://arxiv.org/abs/2504.07952)
- The full-rewrite style of curation is what ACE calls "context collapse" (see Q5). On label-free finance, DC fell 3.7 points below the base. — [ACE HTML](https://arxiv.org/html/2510.04618)

**ReasoningBank (arXiv 2509.25140, ICLR 2026, Google, author claims)**
- Stores {title, description, content} items, which are strategies distilled from **self-judged** successes *and* failures. The judge is an LLM using the same backbone at temperature 0, and the paper says it works without "access to any ground-truth." Retrieval is embedding top-k with default k=1. On WebArena-Shopping, k=1 scored 49.7, k=2 46.0, k=3 45.5, k=4 44.4. Consolidation is append-only: "newly generated items are directly added without additional pruning." — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)
- WebArena overall SR: Gemini-2.5-flash 40.5 → 48.8 (Synapse 42.1, AWM 44.1). Gemini-2.5-pro 46.7 → 53.9. Claude-3.7-sonnet 41.7 → 46.3 (AWM 40.8, which is *below* no-memory). SWE-Bench-Verified: Gemini-2.5-flash 34.2 → 38.8; Gemini-2.5-pro 54.0 → 57.4. Mind2Web gains are tiny in absolute terms, for example 3.3 → 4.8. — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)
- Adding failures: ReasoningBank went from 46.5 to 49.7. AWM *dropped* from 44.4 to 42.2 and Synapse rose from 40.6 to 41.7. So whether failure data helps depends on the memory format. Distilled "lessons" absorb failures; raw workflows do not. — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)
- MaTTS (memory-aware test-time scaling) adds about 3 points SR on top of ReasoningBank. — [Google Research blog](https://research.google/blog/reasoningbank-enabling-agents-to-learn-from-experience/)
- The authors admit the LLM judge "may introduce noise when tasks are ambiguous or when the judge model itself errs." They report no measurement of judge accuracy. — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)

**Agent Workflow Memory (arXiv 2409.07429, author claims)**
- Induces reusable workflows (routines) from past trajectories, either offline or online. Reported gains: +24.6% relative SR on Mind2Web and +51.1% on WebArena. Online AWM beats baselines by 8.9–14.0 absolute points as the train-test gap widens. — [AWM abstract](https://arxiv.org/abs/2409.07429)

**ExpeL (arXiv 2308.10144) and Reflexion (arXiv 2303.11366)**
- Reflexion stores verbal self-reflections in an episodic buffer across trials. The abstract reports 91% pass@1 on HumanEval against 80% for GPT-4. It relies on test or environment feedback between trials. — [Reflexion](https://arxiv.org/abs/2303.11366)
- ExpeL collects experiences across training tasks, extracts natural-language insights, and recalls successful trajectories. Numbers were not re-verified this session (see Gaps). — [ExpeL](https://arxiv.org/abs/2308.10144)

**Memento (arXiv 2508.16153, author claims)**
- Case-based episodic memory, either differentiable or non-parametric, with a learned case-selection policy updated from "environmental feedback." No LLM weight updates. Results: GAIA validation 87.88% Pass@3 and test 79.40%; DeepResearcher 66.6% F1 and 80.4% PM; case memory adds +4.7 to 9.6 absolute points on OOD tasks. — [Memento abstract](https://arxiv.org/abs/2508.16153)

**Mem0 / MemGPT / Letta / sleep-time compute**
- Mem0 reports a 26% relative gain over OpenAI memory on LOCOMO (LLM-as-judge), 91% lower p95 latency and more than 90% token savings against full-context. The graph variant adds about 2%. — [Mem0 abstract](https://arxiv.org/abs/2504.19413). These are conversational and user-fact memories, not task-skill memories, so they are less relevant to learning code-review lessons.
- Sleep-time compute (Letta/UC Berkeley, arXiv 2504.13171): pre-computing over the context offline cuts test-time compute about 5x at equal accuracy. Accuracy rises up to +13% on Stateful GSM-Symbolic and +18% on Stateful AIME, and per-query cost falls 2.5x when queries share a context. Benefit "strongly correlated" with query predictability. — [Sleep-time compute](https://arxiv.org/abs/2504.13171)

**Independent / benchmark evidence**
- Evo-Memory (arXiv 2511.20857, v2 May 2026; it benchmarks other groups' methods, so it is independent for DC, AWM and Mem0): feedback is a correctness signal. ReMem (an act-think-refine-memory loop) raises multi-turn success from 0.27 to 0.50 with Gemini 2.5 Flash and from 0.57 to 0.78 (ReAct → ReMem) with Claude 3.7 Sonnet. AlfWorld steps fall from 22.6 to 11.5. "Baseline methods suffer notable degradation under unfiltered failures, indicating that naive memory accumulation introduces noise." Gains track within-dataset task similarity (Pearson r = 0.717 Gemini, 0.563 Claude), with small gains on diverse sets such as AIME-25 and GPQA. — [Evo-Memory](https://arxiv.org/html/2511.20857v2)
- Hajimiri et al., "Are Online Skill and Memory Modules Always Worth Their Tokens?" (EMNLP 2026, arXiv 2606.15017, ServiceNow): AWM, ASI and ReasoningBank were tested against a vanilla agent spending the same tokens on extra steps. This covered 3 WebArena domains and 3 models (Gemini 3 Flash, GPT-5.4-mini, Qwen 3.6-27B). The vanilla agent "matched or beat" all three on aggregate SR, often with fewer tokens. Run-to-run variance is large and should be reported. — [arXiv 2606.15017](https://arxiv.org/pdf/2606.15017); [ServiceNow page](https://www.servicenow.com/research/publication/sina-hajimiri-are-emnlp2026.html)

### Inferences
- In every method checked, the quality of the feedback signal decides the outcome. With labels or execution signals, curated memory gives +5 to +17 points. Without them, the effect can be negative (ACE FiNER online, DC finance).
- For a code-review pipeline with weak outcome labels, the closest analogue is ACE's label-free settings (offline 57.2 against 59.4 with labels on AppWorld). Its online label-free finance setting is the warning case: −3.4 on FiNER.
- Item-level, distilled, ID-tagged memory (ACE bullets, ReasoningBank items) handles failure data better than raw trajectory or workflow memory (AWM dropped when given failures).
- The budget-matched result means any in-house evaluation should compare memory against "spend the same tokens on more verification," not against bare no-memory.

### Gaps
- ExpeL's exact numbers and the details of Mem0's ADD/UPDATE/DELETE/NOOP update operations were not re-verified in this session. Letta and MemGPT (arXiv 2310.08560) architecture details were not fetched.
- No per-domain numbers from the EMNLP 2026 budget study, which was read at abstract level only.
- No paper found measures how memory gains vary with a controlled, known label-noise rate.

## 2. Is weight-based continual learning (SEAL, sparse memory finetuning, TTT, LoRA) practical for a user of an API model?

### Takeaway
Weight updates can absorb knowledge, but they forget, they are expensive per update, and they need open weights. SEAL shows performance on earlier tasks "gradually declines" as edits accumulate. Sparse memory finetuning cuts forgetting to an 11% relative drop, against 71% for LoRA and 89% for full fine-tuning, but it requires memory-layer architectures. For a team using an API model this is not practical, which confirms the prior.

### Cited Findings
- SEAL (arXiv 2506.10943) has the model write "self-edits" (synthetic finetuning data plus directives), applies them by SFT/LoRA, and trains the edit policy with RL using downstream performance as reward. — [SEAL abstract](https://arxiv.org/abs/2506.10943)
- SEAL SQuAD no-context accuracy, single passage: base 32.7, train-on-passage 33.5, GPT-4.1 synthetic data 46.3, SEAL 47.0. With CPT n=200, GPT-4.1 data scores 59.4 against SEAL's 58.2. ARC few-shot success rates: ICL 0%, TTT without RL 20%, SEAL 72.5%, oracle 100%. — [SEAL HTML](https://arxiv.org/html/2506.10943v2)
- Forgetting: "performance on earlier tasks gradually declines as the number of edits increases." Each self-edit evaluation takes about 30–45 s. — [SEAL HTML](https://arxiv.org/html/2506.10943v2)
- Sparse memory finetuning (Lin, Zettlemoyer et al., arXiv 2510.15103) updates only memory-layer slots that are highly activated by the new data relative to pretraining. Relative drop in NaturalQuestions F1 after learning new facts: full FT 89%, LoRA 71%, sparse memory FT 11%, at similar acquisition of new knowledge. — [arXiv 2510.15103](https://arxiv.org/abs/2510.15103)
- "Do Self-Evolving Agents Forget?" (arXiv 2605.09315, May 2026) finds "capability erosion under self-evolution" across the workflow, skill, model and memory channels. Its Capability-Preserving Evolution (CPE) raises retained simple-task performance from 41.8% to 52.8% in workflow evolution with GPT-5.1. — [arXiv 2605.09315](https://arxiv.org/abs/2605.09315)

### Inferences
- An API-model user cannot run SEAL-style or sparse-memory updates on a frontier model. The provider's hosted fine-tuning, where offered, is closest to LoRA, which has the 71% forgetting profile above. Context and memory methods are the realistic route.
- The CPE result suggests that even non-weight "evolution" erodes old capabilities, so regression tests on a fixed, held-out set of earlier cases are needed after each memory update.

### Gaps
- No 2026 evidence found on hosted fine-tuning APIs used for continual agent learning.
- Test-time training for LLM agents beyond SEAL's ARC setting was not investigated.

## 3. Does learning from the agent's own judgment, instead of ground truth, degrade memory updates?

### Takeaway
Mostly yes, or at least it makes results less reliable. ACE's controlled comparisons show a consistent drop without labels: −2.2 on AppWorld offline and −4.8 on the finance average offline. In the online finance setting, self-supervised curation falls below the no-memory base. ReasoningBank's self-judged gains are real but rely on a judge whose accuracy is never measured. Self-judging also opens a poisoning channel: memories that are correct in one place but generalize badly can be distilled into wrong rules.

### Cited Findings
- ACE with labels against without labels: AppWorld offline 59.4 vs 57.2. Finance offline average 81.9 vs 77.1. Finance online average 76.6 vs 72.9, with FiNER online label-free at 67.3, below the 70.7 base. — [ACE HTML](https://arxiv.org/html/2510.04618)
- Dynamic Cheatsheet label-free on finance: 65.4, which is −3.7 against the base. — [ACE HTML](https://arxiv.org/html/2510.04618)
- ReasoningBank uses a same-model LLM judge, and the authors suggest "stronger verifiers, human feedback, or ensemble judgment" to reduce noise. — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)
- Evo-Memory: with unfiltered failures in memory, baseline methods degrade notably. Its ReMem reaches 0.81 / 0.94 against 0.48 / 0.77 for ExpRecent (Claude 3.7) on AlfWorld and ScienceWorld. — [Evo-Memory](https://arxiv.org/html/2511.20857v2)
- OEP poisoning (arXiv 2605.18930): clean but edge-case "locally correct but non-transferable experiences" get distilled into over-generalized rules. Attack success rate is above 50% on GPT-4o agents, and the attack beats LLM-auditing defenses. — [OEP](https://arxiv.org/html/2605.18930)
- MemoryGraft (arXiv 2512.16962): fabricated "successful" experiences planted through documentation make up a large share of retrievals for relevant queries, and the effect persists until memory is rebuilt. — [MemoryGraft](https://arxiv.org/html/2512.16962v1)
- A systematic study (arXiv 2606.04329) finds that aggressive write and retrieval policies, which help long-horizon performance, also widen the attack surface. — [arXiv 2606.04329](https://arxiv.org/pdf/2606.04329) (abstract or search snippet only)

### Inferences
- For code review, the human confirm/dismiss signal and the signal from later fix commits are closer to ground truth than self-judgment. Lessons should be written or promoted mainly from those signals. Self-judged lessons should be kept in a probationary tier with low weight.
- The OEP mechanism, where one true but idiosyncratic case becomes a global rule, maps directly onto code review: for example, one dismissed finding turning into a rule such as "never flag X." That argues for scoped lessons (per repo or path) and for requiring several independent confirmations before a lesson is generalized.

### Gaps
- No study found that sweeps judge accuracy, for example 60/75/90%, against the resulting memory gain. The size of the threshold is unknown.
- No study found that uses delayed or partial weak labels like fix-commit signals specifically.

## 4. What is the newest (mid/late 2026) work on agent continual learning and memory?

### Takeaway
The field has moved toward (a) benchmarks that test streams, forgetting and path dependence, (b) budget-matched skepticism, (c) value and confidence estimation for each memory item, and (d) memory security. Most of these were read at abstract level only.

### Cited Findings
- Evo-Memory v2 (May 2026): streaming benchmark, ExpRAG/ReMem baselines. — [arXiv 2511.20857](https://arxiv.org/html/2511.20857v2)
- EvoMemBench (arXiv 2605.18421), EvoAgentBench (2607.05202, ability transfer), PATH-Bench (2608.01149, path-dependent lifelong evaluation), EvoLink-Bench (2611.34400, interdependent task streams). Titles confirmed via search results only. — [EvoMemBench](https://arxiv.org/pdf/2605.18421); [EvoAgentBench](https://arxiv.org/pdf/2607.05202); [PATH-Bench](https://arxiv.org/pdf/2608.01149); [EvoLink-Bench](https://arxiv.org/pdf/2611.34400)
- BEAM, "Memory as Belief" (arXiv 2610.25119, Oct 2026): treats memory value as "a context-conditioned dynamic belief rather than a passive historical statistic" and updates the belief using execution feedback as evidence. The authors argue that raw success-rate counters ignore context dependence and how reliable an estimate is given how much evidence it rests on. Gains are reported on reasoning and code-generation benchmarks; numbers are not in the abstract. — [arXiv 2610.25119](https://arxiv.org/abs/2610.25119)
- DualPM (arXiv 2611.33612, Nov 2026, NeurIPS 2026 Workshop on Test-Time Continual Learning Agents): keeps both success and failure procedural memory and consolidates it periodically under a fixed capacity. "Failure memory more strongly broadens task coverage; success memory better streamlines execution." No numbers in the abstract. — [arXiv 2611.33612](https://arxiv.org/abs/2611.33612)
- "Do Self-Evolving Agents Forget?" (May 2026), with the CPE result given in Q2. — [arXiv 2605.09315](https://arxiv.org/abs/2605.09315)
- Budget-matched EMNLP 2026 study (Q1). — [arXiv 2606.15017](https://arxiv.org/pdf/2606.15017)
- Survey: "Memory in the Age of AI Agents" (arXiv 2512.13564). — [arXiv 2512.13564](https://arxiv.org/pdf/2512.13564)

### Inferences
- That a NeurIPS 2026 workshop exists on test-time continual learning agents (per the DualPM listing) suggests this is an active subfield. Most late-2026 claims have not yet been replicated.

### Gaps
- No numbers verified for BEAM, DualPM, EvoMemBench or PATH-Bench. Some search results showed odd dates and IDs, so cite these cautiously.

## 5. Which concrete curation rules have evidence behind them, and what is known about failure modes (context collapse, brevity bias, poisoning, forgetting, drift)?

### Takeaway
The best-supported recipe is ACE's: itemized bullets with IDs, helpful/harmful counters, delta (append or update-in-place) merges done by deterministic code and never a full LLM rewrite, and embedding-based dedup when the store exceeds a size budget. Beyond that, evidence supports retrieving few items (k=1 was best for ReasoningBank), storing failure-derived lessons as distilled items rather than raw trajectories, filtering failures, capping capacity with periodic consolidation, and scoping lessons to avoid over-generalization.

### Cited Findings
- **Context collapse (measured):** on AppWorld, a monolithic rewrite shrank the context from 18,282 tokens (66.7 acc) to 122 tokens (57.1 acc) in one step, below the 63.7 no-adaptation baseline. The paper attributes this to cases where an LLM is "tasked with fully rewriting the accumulated context at each adaptation step." — [ACE HTML](https://arxiv.org/html/2510.04618)
- **Brevity bias:** iterative prompt optimizers converge to generic instructions such as "Create unit tests to ensure methods behave as expected" and lose domain detail. — [ACE HTML](https://arxiv.org/html/2510.04618)
- **Counters / provenance / dedup:** each ACE bullet carries an ID and helpful/harmful counts, deltas are merged deterministically, and semantic dedup runs either proactively or lazily. — [ACE HTML](https://arxiv.org/html/2510.04618)
- **Counters are not enough:** BEAM argues that historical success-rate statistics ignore context and evidence volume, and proposes calibrated beliefs instead. — [arXiv 2610.25119](https://arxiv.org/abs/2610.25119)
- **Retrieval size:** in ReasoningBank, more retrieved memories hurt (k=1 at 49.7 down to k=4 at 44.4). — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1)
- **No pruning is a known gap:** ReasoningBank is append-only. Evo-Memory shows that unfiltered accumulation degrades baselines, and its ReMem prunes 10.8–36.8% of items depending on the dataset. — [ReasoningBank HTML](https://arxiv.org/html/2509.25140v1); [Evo-Memory](https://arxiv.org/html/2511.20857v2)
- **Size limit plus consolidation:** DualPM uses periodic consolidation under fixed memory capacity. — [arXiv 2611.33612](https://arxiv.org/abs/2611.33612)
- **Forgetting and drift:** capability erosion appears across all self-evolution channels, including memory, and CPE mitigates it. — [arXiv 2605.09315](https://arxiv.org/abs/2605.09315)
- **Poisoning:** OEP, with over-generalization from edge cases, and MemoryGraft, with planted successes that persist. Practitioner advice is to separate trusted and untrusted write paths and to re-evaluate memories at retrieval time. — [OEP](https://arxiv.org/html/2605.18930); [MemoryGraft](https://arxiv.org/html/2512.16962v1); [aicompetence.org (non-academic)](https://aicompetence.org/memory-poisoning-ai-agents/)
- **Long-context preference is task-dependent:** HotPotQA-type tasks benefit from concise instructions. — [ACE HTML](https://arxiv.org/html/2510.04618)

### Inferences (proposed rules for a weak-label code-review pipeline, derived from the above and not tested as a package)
1. Store lessons as atomic items with ID, scope (repo / language / path pattern), provenance (source finding IDs, label type: human-confirmed, human-dismissed, fix-commit or self-judged), created_at, and helpful/harmful counts.
2. Never let an LLM rewrite the whole store. The LLM proposes deltas (ADD / UPDATE item text / mark-harmful), and code applies them.
3. Weight provenance: human labels > fix-commit inference > self-judgment. Self-judged items stay probationary until externally confirmed.
4. Before a lesson is promoted or generalized beyond its scope, require at least N independent confirmations to guard against OEP-style over-generalization. Retire items whose harmful count exceeds their helpful count, possibly with a Bayesian or Beta posterior in the spirit of BEAM.
5. Run embedding dedup and contradiction checks when adding. When a new lesson contradicts an existing one, keep both, scoped, and let the counters decide rather than overwriting.
6. Enforce a hard capacity with periodic consolidation and time decay. Retrieve few items (k small).
7. Gate every memory update with a frozen regression set of past labeled findings, accepting an update only if precision and recall on that set do not drop. This guards against CPE-style erosion. Compare against a budget-matched baseline, such as extra verifier votes, before declaring a win.

### Gaps
- No controlled ablation found for time decay, contradiction handling or provenance weighting in agent memory specifically.
- No empirical evidence found on the right lesson-confirmation threshold N or on decay half-life.
