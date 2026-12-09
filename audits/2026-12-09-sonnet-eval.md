# addyflow 验证报告：用 Claude Sonnet 作后端模型（2026-12-09）

**结论先说**：在 22 个合成 PR（14 个植入缺陷、8 个正确的对照）和 8 条假发现诱饵上，
修复后的 addyflow 查出全部缺陷（召回 100%，严格判分时 quick 级 90% / 75%），对照组误报为 0，24 张诱饵票 0 张被接受。
评测过程本身暴露了 **4 个真实的引擎缺陷**，都已修复并补了回归测试。
数据集小、缺陷偏简单，这是一次冒烟测试，不是基准；具体见末尾的局限。

## 1. 方法

- **被测对象**：addyflow 的审查引擎，跑的是真实代码：查找（按审查角度并行）→ 去重 → 验证投票（新上下文，quorum）→ 过滤 → 定级排序。
- **模型**：这个环境没有 API 凭证，所以新增了 `addyflow.llm.RelayBackend`。每次模型请求按原样写成文件，
  由 Claude Sonnet 子代理当模型作答，再重跑引擎进入下一阶段。除了"模型"这一环，其余全部是产品代码。
- **数据**：`evals/seeded_v1/`。用真实 git 生成 diff，答案键靠唯一子串定位行号。

| 集合 | 缺陷 PR | 对照 PR | 内容 |
|---|---|---|---|
| base | 10 | 4 | 租户越权、分页偏移、无幂等重试、缓存键不一致、forEach 未 await、秒/毫秒单位、意图偏差、ORDER BY 注入、非原子迁移、日志泄露密码 |
| hard | 4 | 4 | 跨文件签名变更漏改调用方、lru_cache 让撤权失效、日期区间末日被排除、分账丢余数；陷阱：有白名单的 ORDER BY、带幂等键的重试、正确的 Promise.all、事务内先删后插 |
| decoys | — | 8 条假发现 | 直接送入真实验证提示，每条 3 票 |

- **级别**：quick（1 个 general 角度 + 1 票）和 standard（correctness / edge_cases / intent 三个角度 + 3 票、过 2 票才算）。
- **规模**：44 次审查运行，加上诱饵，共 **244 次 Sonnet 作答**，全部通过 JSON Schema 校验（`check_answers.py`）。
  同一候选的三票分别交给三个不同的代理，互不可见。
- **判分**：`evals.keyword_judge`，要求位置正确，并且描述命中关键词。

## 2. 结果（修复后，同一批 Sonnet 答案重新评分）

| 级别/集合 | 原始召回 | 最终召回 | 严格判分 | 对照误报率 | 缺陷 PR 上的多余 Important | 模型调用 |
|---|---|---|---|---|---|---|
| quick / base | 100% | 100% | 90% | 0% | 0 | 24 |
| quick / hard | 100% | 100% | 75% | 0% | 0 | 13 |
| standard / base | 100% | 100% | 100% | 0% | 0 | 72 |
| standard / hard | 100% | 100% | 100% | 0% | 0 | 42 |

- **验证器特异度**：8 条诱饵 × 3 票 = 24 票，接受 0 票。哪怕只用 1 票（quick），通过的诱饵也是 0。
- **验证器敏感度**：所有真缺陷候选拿到的票全部是 valid（没有一票误杀）。
- **验证阶段起过作用的一次**：standard 在 `HARDCLEAN-promise-all`（正确代码）上产生了 1 个候选，3 票全部否决，没有进入最终结果。
- **各阶段没有丢失**：没有出现"原始阶段查到、最终结果里没了"的缺陷（`lost_between_stages` 为空）。
- **成本**：standard 的调用次数是 quick 的 3.1 倍（114 对 37），在这个数据集上质量相同。
- **定级**：14 个缺陷最终都标成 important（修复前有 3 次被错标为 pre-existing，见下文）。
- **"严格判分"**：只认答案行 ±5 行。quick 级有 2 例模型查到了正确的缺陷，但引用的是重试循环的 except 行这类区域内的另一行，
  所以判分器现在支持区域答案（`line_end`），见缺陷 4。

## 3. 评测发现并已修复的缺陷

| # | 缺陷 | 实测证据 | 修复 | 回归测试 |
|---|---|---|---|---|
| 1 | **一次失败拖垮整个审查**：`ThreadPoolExecutor.map` 碰到一个审查角度抛错，就取消其余调用并中止审查 | 第一轮收集请求时，一个角度的请求被取消，没有发出 | 每个查找/投票调用单独隔离：失败的审查角度记入 `errors`，失败的投票算弃权；只要有错误，"无发现"就判为 `incomplete`，不算通过（fail closed），gate 也会阻断 | `test_one_failed_lens_…`、`test_failed_vote_…`、`test_gate_blocks_an_incomplete_review` |
| 2 | **同一个缺陷重复报告 2–3 次**：去重要求 bug_class 字符串完全相同，各审查角度措辞不同 | standard/base 的 10 个缺陷产生 23 条最终发现 | 按"同文件、行号相近、bug_class 包含关系或词重叠"判定为同一缺陷；同一行只要部分重叠也合并（实测：同一缺陷重叠 0.31，不同缺陷 0.0） | `test_dedupe_merges_…`、`test_dedupe_keeps_distinct_bugs_apart`、`test_dedupe_same_line_partial_overlap`（用例取自 Sonnet 原文） |
| 3 | **本次改动引入的回归被标成 pre-existing**：定级只看发现所在行是不是新增行 | `payroll.py` 漏改调用方（这个文件不在 diff 里）被标成 pre-existing；撤权失效的缺陷引用第 16 行就是 pre-existing、引用第 6 行就是 important，定级取决于模型碰巧引用哪一行。pre-existing 不计入 `passed`，所以 `code_review` 分类器会误判为通过 | 发现所在行或**任一引用证据行**是本次新增的，就算本次引入 | `test_breakage_outside_the_diff_…` |
| 4 | **评分器把正确的发现判成漏报**：只认单行 ±5 | 正确描述"重试会重复扣款"、但引用 except 行（第 21 行）的发现被判为没查到 | `keyword_judge` 支持区域答案 `line_end` 和 `keywords_any` | `test_eval_judge_accepts_region_answers` |

修复前后（同一批 Sonnet 答案）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| standard/base 最终发现数（10 个缺陷） | 23 | 10 |
| 14 个缺陷 PR 的最终发现数（standard） | — | 15（第 15 条是分账用例里一个真实的次要问题：付款人重名会被覆盖） |
| 错标为 pre-existing 的次数 | 3 | 0 |
| 一个审查角度失败时 | 整个审查中止 | 其余角度照常完成，结果为 incomplete，不算通过 |

## 4. 确定性检查

- `pytest`：58 项全部通过（本轮新增 8 项）。
- 覆盖率：总体 87%，`review/engine.py` 94%，`evals.py` 96%，`gate.py` 93%，`llm.py` 76%（未覆盖的部分是真实 API 路径）。
- `mypy addyflow`：无错误（顺手修了 3 处类型问题）。
- `ruff --select F,B,E9`：通过。剩下的是风格类告警（行长、import 排序），没有处理。
- 冒烟测试：从仓库里提交的 Sonnet 答案出发，`python evals/seeded_v1/run_eval.py report` 能复现全部 44 次运行，不需要模型。

## 5. 局限（必须一起读）

1. **太简单，有天花板效应**：查找阶段在每个缺陷上都是 100%，所以测不出 quick 和 standard 的差别，也测不出多个审查角度的增益。
   "standard 多花 3 倍调用却质量相同"只在这个集合上成立，不能推到真实 PR 上。
2. **规模小**：22 个案例、8 条诱饵，置信区间很宽。
3. **答题方不等于线上调用**：Sonnet 子代理按顺序连续作答，独立性弱于 API 调用；没有 effort / thinking，也没有 token 计量，
   所以这次没有成本数据，只有调用次数。线上默认模型是 Opus 5.5，这里用的是 Sonnet。
4. **盲评靠指令约束**：答案键和请求在同一棵目录里，代理是按指令只读自己的请求。
5. **只覆盖了审查引擎**：verify / commit gate / approvals / steward 是确定性代码，由单元测试和冒烟测试覆盖，这次没有用模型评测。

## 6. 下一步

1. 换真实数据：从真实仓库里挑 20–50 个引发过回滚或事故的 PR（多文件、需要读上下文的那种），加上同样数量的已合并稳定 PR 作对照，用同一套 `run_eval.py`。
2. 在真实数据上再比较 quick、standard、deep 的召回和成本。如果真实数据上仍然没有差距，就把默认级别降到 quick，只对高风险路径用 standard（呼应 Unhobbling 文中"子代理配置不当"那条）。
3. 有 API 凭证后用 `AnthropicBackend` 重跑，拿到 `usage` 里的 token 和缓存命中数据，再按测量结果调整 effort 和 max_tokens。


后续：eval v2 与消融实验见 [2026-12-09-ablation-v2.md](2026-12-09-ablation-v2.md)。
