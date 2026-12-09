# addyflow harness-audit + prompt-audit（2026-12-09）

按 claude-api 技能的 `harness-audit`（shared/harness-audit.md）与 `prompt-audit`（shared/prompt-audit.md）流程执行，对照 Addy 转发的 "Unhobbling agent harnesses"（2130565205382009002）。

## 0. 范围与假设

- 目标模型：`claude-opus-5-5`（pipeline.yml 默认值；请求未指定）。
- 范围：`addyflow/` 全部模型调用点 + `templates/` 下的提示类文件（REVIEW.md、CLAUDE.md、两个 SKILL.md、classifier def.yml）。
- 排除：`vendor/agent-skills`（未修改的第三方 MIT 副本）。
- 来源（provenance）：git 2.43 < 2.45，跳过历史查询；所有组件均为本会话针对 Opus 5.5 编写。
- 未发现非 Anthropic 提供商标记。
- `templates/.claude/settings.json`：仅按路径列出，未读取。

Env, credential and key files, coding agents' settings files and MCP server entries were not audited, and any search match in them was discarded, so check any setting or model ID kept only there.

.env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.

## 1. 清单（模型调用点）

| 调用点 | 角色 | 并行度 | effort |
|---|---|---|---|
| review/engine.py `_find` | finder，每个 lens 一个 | lens 数 | cfg.effort |
| review/engine.py `_verify` | verifier，每条候选 N 个，quorum 投票 | 候选×N | cfg.effort |
| threads.py | 旧评论复查（auto_close） | 每线程 1 | cfg.effort |
| classifiers.py `run_custom` | 自定义分类器 | 每分类器 1 | 定义里给 |
| rulemining.py | 规则反证者 | 每条候选规则 | 写死 medium |

全部经 `llm.AnthropicBackend`：adaptive thinking、structured output、server-side refusal fallback、单轮无工具。

## 2. 发现

| # | 位置 | 模式 | 结论 | 置信度 | 处理 |
|---|---|---|---|---|---|
| H1 | review/prompts.py `finder_prompt`/`verifier_prompt` | 变化部分（lens/候选）在前，共享的 diff+代码在后 → 并行调用无法共享缓存前缀 | 成本问题，机械可修 | 高 | **已改**：拆成 `*_shared` + `*_prompt`，共享部分作首块并加 `cache_control`；问题放在长文档之后 |
| H2 | llm.py | 无 token 计量（Group 4 "No token accounting"） | 无法据实调 effort/max_tokens | 高 | **已改**：`AnthropicBackend.usage` 按阶段累计 input/output/cache 读写/截断次数 |
| H3 | llm.py `max_tokens=16000` | 未经测量；thinking 计入上限 | class 3 测量值 | — | **measure**：用 H2 的 `truncated` 计数，>1% 再调（长轮建议 64K） |
| H4 | 所有角色同一 effort；rulemining 写死 medium | 统一 effort | class 3 | — | **measure**：按角色 effort 扫描，看每个完成任务的成本与 `evals` 召回 |
| H5 | `_verify` 同档模型 3–5 票 | 疑似 "redundant review steps"（Unhobbling 称 +89% 成本） | 但这是按明确标准反驳候选的检查，且是 Addy 文中设计（"A separate vote decides if a finding is valid"） | 中 | **flag/measure**：保留；用 `evals.py` 比较 verifiers=1/3/5 的精度与成本 |
| H6 | 固定 lens 子代理 | "mis-calibrated sub-agents"（+55%） | quick 级已改为单个 general lens | 中 | **flag/measure**：按阶段 recall 决定 standard/max 的 lens 数 |
| P1 | FINDER_SYSTEM | 原为编号步骤 + 强调语 | 已在上一轮改写为目标+理由+完成标准，无 booster | — | 已完成 |
| P2 | VERIFIER_SYSTEM / DISPROVER_SYSTEM / RECHECK_SYSTEM | 简短、给出判定标准、无 booster | 保留 | — | 无改动 |
| P3 | classifier def.yml "When unsure… pick the higher one" | 风险不对称的决策规则，不是 booster | 保留 | — | 无改动 |
| P4 | verify SKILL.md 5 步、"Do not report success without steps 1-5" | 对照书面完成标准的检查 → keep list | 保留 | — | 无改动 |
| P5 | steward SKILL.md "Never: merge…" | 权限边界（安全层）→ keep list | 保留 | — | 无改动 |
| P6 | verify-on-stop.sh / guard-bash.sh | 确定性检查 → keep list | 保留 | — | 无改动 |
| P7 | templates/CLAUDE.md "'Looks done' is not done" | 一句话说明理由，不是仪式 | 保留 | 低 | 无改动 |

"Worth adding" 检查：问题上报工具、时间感知——不适用（单次结构化调用、无工具、无长循环）。

## 3. 验证计划（Step 7）

This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

1. 准备 20–50 个带已知缺陷的历史 PR（`addyflow/evals.py` 的格式），用 `/claude-api build-eval` 建 eval。
2. 基线：当前配置跑一遍，记录 recall/precision 与 `usage`（缓存命中率应 > 0）。
3. 逐项单变量实验：verifiers 1/3/5（H5）、lens 数（H6）、每角色 effort（H4）、max_tokens（H3，看 truncated）。
4. 只保留在 eval 上不降质量且省成本的改动；结果写回本文件。

## 4. 后续：Sonnet 实测

第 3 节的验证计划已用 Sonnet 作后端执行一次，见 `audits/2026-12-09-sonnet-eval.md`（发现并修复了 4 个引擎缺陷）。
