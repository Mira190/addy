# 可追溯矩阵：原则 → 出处 → 代码 → 测试

每一行都可以双向核对：从帖子 ID 回到原文（`corpus/posts.md`，全文用 `scripts/fetch_corpus.py`），从测试名找到验证它的用例（`python -m pytest -k <name>`）。
"补充"列标 ✚ 的是我们为了让规则可执行而加的约束，原文没有。

| # | 原则（转述） | 出处 | 代码 | 测试 | 补充 |
|---|---|---|---|---|---|
| 1 | 验证按成本从低到高，第一个失败就停 | `2106995301802541481`、`2109358790298787931` | `verify.Verifier.run` | `test_cheap_checks_first_and_stop_on_failure` | ✚ 按 `cost` 排序 |
| 2 | 证据必须对应确切内容，不能拿旧结果冒充 | `2114604912520921136`（"show us the result"）、`2109384286763958742`（"reviewing evidence"） | `verify` 证据按 git tree hash 存；`gitutil.worktree_tree` | `test_evidence_counts_only_for_the_exact_content`、`test_state_dir_does_not_change_the_tree_hash` | ✚ tree hash 绑定 |
| 3 | 同一检查 3 轮还失败，方案可能错了，交给人 | `2122590683055993308`、`2125492213903978917` | `verify` 连续失败计数 → `escalate` | `test_three_failed_attempts_escalate_to_a_human` | |
| 4 | 测试要快且确定，否则 agent 学会重试而不是修复 | `2106995301802541481` | `verify` flaky 检测：同一内容不同结果 | `test_flaky_is_detected_on_identical_content` | ✚ 判定方式 |
| 5 | 替换系统时用随机输入对比新旧实现 | `2106995301802541481` | `oracle.differential` | `test_differential_oracle_catches_divergence` | |
| 6 | 属性测试说明"什么绝不能发生" | `2106995301802541481`、`2111604705340326393` | 本仓库自身的 Hypothesis 测试 | `test_added_and_removed_line_numbers_point_at_the_right_text`、`test_stamp_is_idempotent_and_always_present` | |
| 7 | 提交关卡：会话里没跑 /code-review 或 /verify 就拦；off/observe/enforce；提交戳记录验证方式（含 "none"） | `2122590683055993308`、`2125492213903978917` | `commitgate.decide`（off/observe/enforce，`Verified-By`、`Unverified-Reason`） | `test_gate_modes_reason_and_two_block_escape`、`test_commit_msg_hook_end_to_end` | ✚ 连续拦 2 次后放行 |
| 8 | 每个 PR 先过多 agent 评审：找 bug、验证、排序、建议修复 | `2097027173941141799`、`2114604912520921136`、`2124960211287101656` | `review.engine.Reviewer` | `test_full_pipeline_filters_ranks_and_records_stages` | |
| 9 | 投票决定 finding 真伪，票数够才保留 | `2114604912520921136` | `Reviewer._verify`（quorum） | `test_vote_quorum_drops_findings_without_enough_votes` | |
| 10 | 用全新上下文审查 | `2114604912520921136`（"a subagent reviews the diff with fresh context"） | verifier 只看到断言，看不到 finder 的推理 | `test_verifiers_get_a_fresh_context_without_finder_reasoning` | ✚ 应用到 verifier |
| 11 | 过滤纯风格/诊断/清理类 finding | `2114604912520921136` | `NON_BUG_CATEGORIES`、`Reviewer._filter` | `test_full_pipeline_filters_ranks_and_records_stages` | |
| 12 | 要求文件+行号，不能猜文件名 | `2114604912520921136` | `_filter`：文件必须在 head 存在、行号在范围内 | 同上 | |
| 13 | Important / Nit / Pre-existing，不因旧 bug 惩罚作者 | `2114604912520921136` | `Reviewer._rank` | 同上 | ✚ "非新增行 ±2" 判定 |
| 14 | 限制挑刺；REVIEW.md 可定 nit 上限和忽略路径 | `2114604912520921136` | `rulefiles.nit_cap_override`、`ignored_globs` | `test_nit_cap_from_review_md`、`test_review_md_do_not_report_paths_are_ignored` | |
| 15 | 顶部摘要给出数量或明确"没有问题" | `2114604912520921136` | `ReviewResult.summary` | `test_clean_result_says_no_issues_explicitly` | |
| 16 | 3 轮后要求重新评估方案；之后只审新 diff；给 bug 类别；不重复报告 | `2114604912520921136` | `Ledger`、`max_cycles`、`incremental_diff`、`bug_class`、`seen` | `test_convergence_no_rereport_incremental_scope_and_cycle_limit` | |
| 17 | Quick / Standard / Deep | `2114604912520921136`、`2124960211287101656` | `config.LEVELS` | `test_levels_change_breadth` | ✚ 每档的 lens/投票数 |
| 18 | 规则文件从默认分支读，不从被审 PR 读 | `2125492213903978917` | `cli review` 用 `git show <base>:…` | `test_cli_review_end_to_end` | |
| 19 | 读根目录和相关目录的 CLAUDE.md / REVIEW.md；AGENTS.md 回退 | `2114604912520921136`、`2101010420282855566` | `review.rulefiles.load` | `test_rule_files_come_from_reader_with_includes_and_skips` | |
| 20 | 未关闭的 finding 阻断合并；关闭需理由；修掉后自动关闭 | `2114604912520921136` | `threads.ThreadStore`、`gate.evaluate` | `test_threads_need_a_reason_and_auto_close_on_fix`、`test_gate_is_green_only_when_every_layer_is` | |
| 21 | PR 模板：Testing / Risk / How to revert | `2114604912520921136` | `gate.PR_TEMPLATE_SECTIONS`、`templates/PULL_REQUEST_TEMPLATE.md` | `test_gate_is_green_only_when_every_layer_is` | |
| 22 | 风险档位由变更决定 | `2114604912520921136` | `risk.classify` | `test_risk_tier_by_change` | ✚ 具体启发式 |
| 23 | 敏感路径和 CI workflow 永远需要第二个人 | `2114604912520921136`、`2097027173941141799` | `config.DEFAULT_SENSITIVE`、`approvals.decide` | `test_sensitive_paths_always_need_a_second_human_even_for_trusted_authors` | |
| 24 | 只有可信作者享受宽松要求；agent 批准不算人 | `2114604912520921136` | `approvals.decide` | `test_untrusted_author_needs_another_human_and_bots_do_not_count` | |
| 25 | 批准只对一个 commit 有效；不可信新 commit 需重批 | `2114604912520921136` | `Approval.sha`、`head_commit_trusted` | `test_approval_is_only_good_for_one_commit`、`test_untrusted_head_commit_means_author_must_reapprove` | |
| 26 | agent 写的 PR，操作者必为审批人之一 | `2114604912520921136` | `PullRequest.operator` | `test_agent_authored_pr_requires_operator` | |
| 27 | 多条规则命中取最严；`claude: comments` 不批准；先 observe | `2125492213903978917` | `Verdict.stricter`、`Policy.mode` | `test_strictest_rule_wins_when_several_match`、`test_observe_mode_never_fails_the_check`、`test_claude_takes_a_seat_only_when_policy_allows_and_review_passed` | |
| 28 | 严格裁决放在规则上（无答案时生效），用 override 放宽 | `2125492213903978917` | `conditions.evaluate`（缺失/出错 → False） | `test_override_relaxes_only_when_classifier_says_low`、`test_bad_condition_keeps_the_strict_verdict` | |
| 29 | 自定义分类器 `def.yml` 放默认分支 | `2125492213903978917` | `classifiers.parse_def`、`load_repo_classifiers` | `test_classifier_definition_and_malformed_answer_is_error` | ✚ 越界答案 = error |
| 30 | 合并队列、flag、内部先行、分阶段、一步回滚 | `2114604912520921136` | `gate.rollout_readiness` | `test_rollout_readiness` | |
| 31 | Steward：不合并、不批准、不 force push；每个问题最多 push 3 次；设计/安全问题上交；不提交规则文件和疑似密钥 | `2125492213903978917`、`2124960211287101656` | `steward.py`、`cli guard`、`templates/.claude/hooks/guard-bash.sh` | `test_steward_guards`、`test_guard_command_does_not_crash_on_unbalanced_quotes`、`test_guard_cmd_needs_no_repo_or_config` | |
| 32 | 同一意见出现在 ≥2 个 PR 才成规则，人批准；删除过时规则 | `2125492213903978917` | `rulemining.mine` | `test_rule_mining_thresholds_and_disproval` | ✚ 可从 diff 判断 + 3 个 disprover |
| 33 | 事故复盘问"哪一层本该抓住它" | `2114604912520921136` | `rulemining.replay` | 同上 | ✚ 判定规则 |
| 34 | 事故即评测集；改评审器就重新打分 | `2114604912520921136` | `evals.run`（逐阶段 recall） | `test_eval_measures_recall_per_stage_and_clean_flags` | ✚ tune/test 切分（`test_split_is_deterministic`） |
| 35 | 噪声度量：修了 / 拒绝 / 有意为之 / 无关紧要；在干净 PR 上测误报 | `2114604912520921136` | `threads.REACTIONS`、`EvalReport.clean_flag_rate` | 同上 | |
| 36 | 人力指标（审批数中位数/p95、等待时间）+ 回滚/事故护栏 | `2114604912520921136` | `metrics.summarize`、`metrics.compare` | `test_metrics_guardrail_detects_relocated_effort` | |
| 37 | 可靠性检查项按 diff 触发 | `2122590683055993308`（见 `03-verification.md`） | `checklist.py`、`templates/reliability-checklist.yml` | `test_checklist_triggers_only_on_matching_diffs` | |
| 38 | 提示词写目标、理由、完成标准，不用强调词和编号步骤 | `2119332146485891501`、`2130565205382009002` | `review/prompts.py` | （提示词文本，无单测） | |
| 39 | 只有可并行/需全新上下文/选不对工具时才用 subagent | `2114967833708732607`、`2130565205382009002` | `quick` 档 = 单个 `general` finder；其余档的 lens 需由 evals 证明 | `test_levels_change_breadth` | |
| 40 | 无人值守前回答 5 个问题 | `2119332146485891501`（见 `04-agent-management.md`） | `steward.UnattendedRunSpec`、`templates/UNATTENDED_RUN.md` | `test_steward_guards` | |
| 41 | 模型调用：先调 effort 再换模型 | `2121732470118965298` | `Config.effort`（默认 medium）、`AnthropicBackend` 的 `output_config.effort` | `test_anthropic_backend_request_shape` | |
| 42 | 模板本身必须能被流水线解析 | — | `templates/` | `test_templates_parse_with_package_loaders` | ✚ |
