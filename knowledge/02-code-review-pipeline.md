# 02 · Code review 流水线：从原理到代码

主要出处：X Article《How the Claude Code team does code review》(`2114604912520921136`)、
《A practical guide to shipping with Claude Code》(`2125492213903978917`)、
Claude Ship 发布帖 (`2124960211287101656`)、短帖 `2097027173941141799`、`2098662421644853433`、`2099577600159158765`、`2109358790298787931`。
原文全文用 `python scripts/fetch_corpus.py` 下载到 `corpus/raw/`。本文是我们自己的转述，英文引文均为短引并注明出处。

---

## 1. 第一性原理：code review 到底在优化什么

**问题的根**：agent 写代码后，变更量暴涨。Anthropic monorepo 每天合并的变更从 5 月约 2,500 到 9 月超过 30,000 (`2114604912520921136`)；Claude 写了公司 80% 的代码，工程师每季度交付 8 倍代码，测试涨 10 倍，CI 任务 6 个月涨 25 倍 (`2099577600159158765`)。逐行人工阅读在这个量级下不可能。

由此推出四条公理（全部可以在原文找到依据）：

1. **"有没有人读过代码"是错误的度量。** 正确的问题是："这个变更可能出什么错？哪一种检查（自动或人工）是抓住它的正确手段？"(`2114604912520921136`)
2. **人的时间是双向成本**：评审花的时间 + 修坏代码花的时间。只降前者不降后者，只是把成本挪了地方 (`2114604912520921136`)。所以指标必须带护栏：回滚率、事故率。
3. **没有单层能抓住所有 bug**：多层检查，每层漏掉一些，穿透所有层的极少，最后靠快速回滚兜底 (`2114604912520921136`)。
4. **审查强度由爆炸半径决定，不由作者决定**："Agents do the first pass and humans cover blast radius." (`2097027173941141799`)；"The tier is determined by the change, not the author." (`2114604912520921136`)

目标被写成一句可度量的话：大多数 PR 最多一个人参与（可以是作者本人）即可合并，且回滚和事故不上升 (`2114604912520921136`)。结果：6–9 月合并 PR 数翻倍以上，回滚占比下降 40% 以上 (`2114604912520921136`)。

## 2. 七层结构（6 层检查 + 回滚）与代码映射

| 层 | 机制（原文要点） | addyflow 实现 | 测试 |
|---|---|---|---|
| 1 提 PR 前验证 | agent 必须"拿出结果"而不是说"完成了"；跑测试/构建/截图对比；再用一个**全新上下文**的 subagent 审 diff；重复出现的问题在源头修（skill、lint、CLAUDE.md、REVIEW.md）(`2114604912520921136`)。验证流程让质量提升 2–3 倍（Boris Cherny 的估计，`2114604912520921136`） | `verify.py`（按成本排序、首个失败即停、证据绑定 git tree hash）；`commitgate.py`（`Verified-By` trailer，off/observe/enforce）；`templates/.claude/skills/verify/SKILL.md`；`templates/.claude/hooks/verify-on-stop.sh` | `test_cheap_checks_first_and_stop_on_failure`、`test_evidence_counts_only_for_the_exact_content`、`test_commit_msg_hook_end_to_end` |
| 2 每个 PR 的 AI 评审 | diff 对照整个代码库和 PR 作者陈述的意图；检查是否真解决问题、是否融入系统、是否破坏别处；修 bug 时找根因。多个 agent 并行找 bug → 投票决定真伪 → 过滤纯风格/诊断/清理 → 按严重度排序，标 Important / Nit / Pre-existing (`2114604912520921136`)；Quick / Standard / Deep 三档 (`2124960211287101656`) | `review/engine.py`：并行 finder（lens）→ 去重 → 每条 finding 由 N 个**不看 finder 推理**的 verifier 投票、达到 quorum 才保留 → 过滤（非 bug 类别、REVIEW.md 忽略路径、文件/行号必须真实存在）→ 不在新增行上的标 pre-existing → nit 上限 → 排序；`config.LEVELS` | `test_full_pipeline_filters_ranks_and_records_stages`、`test_vote_quorum_drops_findings_without_enough_votes`、`test_verifiers_get_a_fresh_context_without_finder_reasoning`、`test_levels_change_breadth` |
| 3 可阻断的安全评审 | 只要有未关闭的 finding（代码评审或安全评审）就不能合并；作者修掉或带理由关闭；后续提交修掉了会自动关闭 (`2114604912520921136`) | `cli review --security`；`threads.py`（关闭非 fixed 必须写理由；新 diff 触及该文件时 verifier 复查，已修则自动关闭）；`gate.py` 把未关闭 thread 列为 blocker | `test_threads_need_a_reason_and_auto_close_on_fix`、`test_gate_is_green_only_when_every_layer_is` |
| 4 可阻断的自动检查 | lint、类型、全平台测试、构建；PR 模板必须回答"如何测试""如何回滚"(`2114604912520921136`)；"实施建议"里是 Testing / Risk / How to revert 三段 | `gate.PR_TEMPLATE_SECTIONS`；`templates/PULL_REQUEST_TEMPLATE.md`；CI 检查结果作为 `ci_checks` 输入 | `test_gate_is_green_only_when_every_layer_is` |
| 5 按风险分级的人工批准 | 风险分类器按变更定档；另一个分类器判断是否需要额外批准；敏感路径和 CI workflow 永远要人；只有可信作者名单享受宽松要求；**agent 的批准不算人的批准**；agent 写的 PR，其操作者必算一个必需审批人；批准只对一个 commit 有效，不可信的新 commit 要重新批准 (`2114604912520921136`)。策略文件放在仓库、从默认分支读取；多条规则命中取最严；`seats` 作者可占一席；`claude: comments` 表示 Claude 不批准；先 observe 再 enforce (`2125492213903978917`) | `approvals.py`（Policy/Rule/Verdict，strictest wins，override，advisory，observe → `neutral`）；`conditions.py`（条件语法，缺答案/出错 → 规则保持严格）；`classifiers.py`（`def.yml`，越界答案记为 error）；`risk.py`（docs/low/medium/high）；`templates/.claude/approvals.yml` | `test_strictest_rule_wins_when_several_match`、`test_untrusted_author_needs_another_human_and_bots_do_not_count`、`test_approval_is_only_good_for_one_commit`、`test_agent_authored_pr_requires_operator`、`test_observe_mode_never_fails_the_check`、`test_bad_condition_keeps_the_strict_verdict` 等 |
| 6 合并队列、特性开关、分阶段发布 | 合并队列保证 main 上带着变更跑全部检查；新功能先放 flag 后面、内部先用；公开发布先 latest 再 stable (`2114604912520921136`) | `gate.Rollout` + `rollout_readiness`（一步回滚、flag、内部先行、分阶段）——只做就绪检查，不实现部署系统 | `test_rollout_readiness` |
| 7 快速反馈与回滚 | 最后一道防线；flag 后的变更无需部署即可关；每周 on-call，事故复盘追问"哪一层本该抓住它"(`2114604912520921136`) | `metrics.py`（回滚/事故作护栏）；`evals.py`（事故语料）；`rulemining.replay`（判断漏抓是"规则缺口"还是"可检测但漏了"） | `test_metrics_guardrail_detects_relocated_effort`、`test_rule_mining_thresholds_and_disproval` |

## 3. 收敛：评审必须能停下来

现象（全部来自 `2114604912520921136`）：
- agent 作者和 agent 评审可以无限循环；有一个 PR 一夜循环了 50 多次，人工叫停。
- 对反复被标记的代码做 git blame，约 59% 是第一轮就已存在的旧代码——评审在每轮多挖出几个老 bug，而不是新 bug。
- 对 agent 作者来说，一条评论的代价是又一次 commit 和又一轮评审；人一秒钟就能忽略一个 nit，agent 不能。

规则 → 代码：

| 规则 (`2114604912520921136`) | 实现 |
|---|---|
| 3 轮后要求作者重新评估方案 | `Config.max_cycles = 3`；第 4 次调用返回 `status = "re-evaluate"`，`passed = False` |
| 首轮之后只审新 diff | `Ledger.last_reviewed_head` → `ReviewInput.incremental_diff`，reviewed_scope = incremental |
| 指出 bug 类别，让作者一次修全 | `Finding.bug_class` 必填；去重按（文件，±3 行，bug_class）；summary 列出 bug classes |
| 不重复报告已报过的问题 | `Ledger.seen`（fingerprint）+ finder prompt 的 `<already_reported>` |
| 优先级：先抓真 bug，再减少评审轮数 | evals 同时看 recall 和 clean 样本误报率；metrics 看轮数 |

对应测试：`test_convergence_no_rereport_incremental_scope_and_cycle_limit`、`test_clean_result_says_no_issues_explicitly`。

## 4. 规则文件：谁读、从哪读

| 文件 | 作用 | 关键约束 | 实现 |
|---|---|---|---|
| `CLAUDE.md` | 项目背景，每次评审都会读；保持简短，其余引用 (`2114604912520921136`) | 违反约定或文件过时会被评审指出 | `review/rulefiles.py`（根目录 + 变更路径的父目录；`AGENTS.md` 回退，见 `2101010420282855566`） |
| `REVIEW.md` | code owner 告诉评审什么重要；好的 REVIEW.md 定义"失败"、限制挑刺、列忽略路径、要求文件+行号、要求顶部摘要给出数量或明确说"没有问题" (`2114604912520921136`) | **不从被审 PR 读取**，从默认分支读 (`2125492213903978917`) | `cli review` 一律用 `git show <base>:REVIEW.md`；`nit_cap_override`、`ignored_globs`；`test_cli_review_end_to_end` 断言 PR 改 REVIEW.md 不影响本次评审 |
| `.claude/approvals.yml` | 审批策略，从默认分支读 (`2125492213903978917`) | 先 observe；需要始终两人的路径用无 `if`/override 的规则 | `approvals.parse_policy`；`templates/.claude/approvals.yml` |
| `.claude/skills/verify/SKILL.md` | 重复的启动/验证步骤写成 skill；不可信的验证没人用，先跑几次修掉 flaky (`2125492213903978917`) | — | `templates/.claude/skills/verify/SKILL.md` |
| `.claude/skills/steward/SKILL.md` | 重复的 PR 维护规则 | 改它要像改 CI 一样审 (`2125492213903978917`) | `templates/.claude/skills/steward/SKILL.md` |

**规则晋升门槛**：同一条意见至少在 2 个 PR 上出现才考虑成为规则，由人批准加规则的 PR，并且要删除过时规则 (`2125492213903978917`)。addyflow 在此基础上加了两个可检验条件：规则必须能从 diff 判断；3 个 disprover 中多数未能反驳才进入"待人工批准"（`rulemining.py`）。这两条是我们的补充，不是原文。

## 5. PR Steward：自动化跟进的边界

出处 `2125492213903978917`、`2124960211287101656`：
- 设计上**不批准、不合并**；每次 push 后说明改了什么、怎么撤销。
- 小改动自己做，大问题上交：重新设计（新 API、范围扩大）、没能解决的安全问题。
- 同一个问题最多 push 3 次，然后报告尝试过的方案——与验证文章"同一检查 3 轮还失败，方案可能就错了"一致。
- 不提交设定规则的文件（`.github/`、CODEOWNERS、CLAUDE.md、`.claude/`、git hooks）和看起来像密钥的文件。
- 正在进行设计争论的 PR 不适合交给它——那是作者自己要定的事。

实现：`steward.py`（`MAX_PUSHES_PER_ISSUE = 3`、`ESCALATE_PATTERNS`、`FORBIDDEN_COMMANDS`、`guard_paths`、`IssueLedger`）；`cli guard --cmd`；`templates/.claude/hooks/guard-bash.sh`（PreToolUse 钩子，exit 2 阻断）。注意原文提醒：仓库里如果有 Bash 的 PreToolUse hook，本地 `/ship` 的 watch 无法启动 (`2125492213903978917`)——所以这个 hook 适合你自己写的 agent 流程，与官方 `/ship` watch 二选一。

## 6. 评审器本身怎么变好

全部来自 `2114604912520921136`：
- **事故即评测集**：收集引发事故的 PR 及其修复/回滚，由懂代码的工程师确认 bug 位置与正确性；评审系统每天对整个集合跑一次；每次改提示词、工具或模型都要重新打分。
- **噪声度量**：记录人对每条评论的反应——修了 / 拒绝 / 说明是有意为之 / 认为无关紧要；再拿已知干净的 PR 去跑，看多少次会报出"会导致有害改动"的东西。
- 评审漏了，就问"模型上下文里缺了什么"，然后变成 CLAUDE.md、skill 或新检查。

实现：`evals.py`（`keyword_judge` 按文件 ±5 行 + 关键词；逐阶段 recall：raw → verified → final，能看出 bug 是在哪一阶段丢的；`clean_flag_rate`；tune/test 按 id 哈希确定性切分，避免在测试集上调参——切分是我们的补充）；`threads.REACTIONS` 正是那四种反应；`metrics.compare`（人的审批数中位数/p95、等待时间，回滚率上升则判定为"转移"而非"减少"）。

## 7. 人仍然必须做的事

原文列了五件 (`2114604912520921136`)：该不该做（愿景、品味、目标）；审计危险代码（计费、自动更新器、CI workflow）；架构评审；**核验证据**（测试输出、跑过的命令、截图、评审意见）——"If you can't describe what the checks would miss, don't ask for a 👍"；承担责任——谁调用的 agent 谁负责，就像自己敲的 (`2125492213903978917`)。

团队如何理解代码库：不靠读 diff，而是需要时让 Claude 为那一片代码生成讲解（甚至可视化小页面）；"你合并的你负责"，靠小变更、一切可回滚、爆炸半径定标准、遥测快速暴露回归、不追责 (`2114604912520921136`)。尽早转向：agent 让开工很便宜，但有人在频道里指出方向不对时，应尽早关闭或改方案，而不是等到 PR 定稿再挡 (`2114604912520921136`)。

## 8. 实施顺序（作者给出的落地路径）

来自 `2114604912520921136` 的 "How to implement" 与 `2125492213903978917` 的 "Things to try this week"，映射到本仓库：

1. 今天：在当前分支跑一次本地评审，记下它错在哪、漏了什么 → `addyflow review --base main --worktree`。
2. 写一个短 CLAUDE.md，列出 agent 能跑的检查命令 → `templates/CLAUDE.md` + `pipeline.yml`。
3. hooks 调用格式化/lint；Stop 钩子跑验证 → `templates/.claude/settings.json`。
4. 建 REVIEW.md，用来追踪反复出现的评审意见 → `templates/REVIEW.md`。
5. CI 强制；PR 模板加 Testing / Risk / How to revert → `templates/github/workflows/addyflow.yml`、`templates/PULL_REQUEST_TEMPLATE.md`。
6. 先在一个仓库上加 AI 评审，迭代 REVIEW.md 几周再推广；加安全评审；要求所有 thread 解决后才能合并。
7. 按风险定档（按变更不按作者），从严开始、有证据再放宽；bot 批准不能满足必需批准；新 commit 推上来就作废旧批准；auth/计费/CI/发布/安装器由人批准（CODEOWNERS + 分支保护）。
8. 合并队列、特性开关、内部先发、分阶段、一步回滚。
9. 记录事故和回滚建评测集；改评审器就重新打分；跟踪人力投入，用回滚和事故率作护栏。

## 9. 与最新帖子的张力（2026-12-09）

`2130565205382009002` 转发的《Unhobbling agent harnesses》指出：对新模型，"在每个中间步骤都加评审"、"强制委派给固定角色的 subagent"、"double-check your work 之类的验证仪式"会增加成本却不提高效果；推荐对**完成的工作**按清晰的完成标准做检查，并限制重试次数。

我们的处理：
- PR 评审本身就是"对完成工作的检查"，与该建议一致；它不是 agent 工作过程中的中间审查。
- 并行 lens 属于"固定角色"，有被该文批评的风险。因此 `quick` 档改为单个不设限的 `general` finder；`standard`/`deep` 的 lens 是否值得，必须由 `evals.py` 的逐阶段 recall 和成本来证明，而不是默认保留。
- 提示词去掉了编号步骤和强调词，改为"目标 + 理由 + 完成标准"（`review/prompts.py` 的文档字符串注明了出处）。
