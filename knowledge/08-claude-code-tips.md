# 08 Claude Code 技巧、命令与产品功能

> 范围：index.json 中标 `tips` / `product` 的帖子，加上 X Article `2115326629488824753`（Getting started with Claude Code Mods）。其他文章里出现的命令放在第 7 节作交叉索引。命令、设置名、数字一律照抄原帖；"（引文）"表示内容出自 Addy 引用转发的他人帖子，不是他本人的原话。反引号内为帖子 ID。

---

## 1. 模型与 effort 选择

| 是什么 | 命令 / 设置（原文） | 何时用 | 出处 |
|---|---|---|---|
| 日常默认：Opus 5.5 + medium effort | 文中建议从 `/effort medium` 起步，按需调整 | 绝大多数编码与知识工作的起点 | `2121732470118965298`, `2115688494865465370`, `2102646645594652818`, `2119869672573251887` |
| 先升 effort，再换模型 | —（原则） | Opus 5.5 吃力时先提高 effort；仍不行再上 Fable 5.2 | `2121732470118965298` |
| Fable 5.2 只用于真正的难题 | — | "big migrations, long unattended runs"；最有野心、开放式的技术工作 | `2121732470118965298`, `2119869672573251887` |
| 模型选择长文（Addy 本人所写，帖中链接） | 换模型前的顺序：先确认模型能自我验证 → effort 升一级 → 再换更大模型，且从较低 effort 起步；`/effort status` 查看当前 effort | 不确定选哪个模型时 | `2121732470118965298`（链接 claude.dev/blog/which-claude-model-should-you-build-with） |
| Sonnet 5.5 | — | 范围清楚的日常任务：修 bug、写文档、做幻灯片 | `2104633511584084309` |
| 子代理用更便宜的模型 | `CLAUDE_CODE_SUBAGENT_MODEL=opus`（引文，Lydia Hallie；Addy 评为 "Great tip!"） | 主会话用 Fable 时，子代理很少需要 Fable 级推理，可省用量 | `2099210491059122471` |
| Haiku 5.5 当子代理 | — | Addy 团队把它和 Opus 5.5 搭配做子代理；引文补充适合摘要、compaction、数据库查询等高量低价任务 | `2107896466522222699` |
| 单回合临时加 effort | 在 Claude 工作时输入 `ultrathink` | 任务比预想难时；只提高本回合剩余部分的 effort；终端、最新版本 | `2116986087390486816` |
| 引用的基准数据 | （引文，Garry Tan）52 个 Claude Code 2.1.322 编码任务上 Fable 5.2 vs Opus 5.5 解出率 82.7% vs 84.6%，每个解出任务成本 2.80x | 支撑"编码默认留在 Opus 5.5" | `2121732470118965298` |

## 2. 上下文与技能卫生

| 是什么 | 命令 / 设置（原文） | 何时用 | 出处 |
|---|---|---|---|
| 技能清理命令组，"每个回答一个不同的问题" | `/skill-doctor` → 你用了哪些技能；`/skills` 后按 `t` → 每个技能的开销；`/doctor` → 修复安装问题和 CLAUDE.md 债务；`/context` → 当前窗口里有什么；`/usage` → 什么在消耗额度 | 上下文膨胀、额度消耗过快、技能过多时 | `2098297991019057363` |
| 找出为旧模型写的指令 | `/doctor prompt-audit` | 新模型发布后清理自己的指令：删掉一些，只加回模型确实漏掉的 | `2115688494865465370` |
| AGENTS.md 回退 | 无 CLAUDE.md 时自动读取 AGENTS.md；引文：从 2.1.277 起，可在 `/config` 里开关 | 仓库只有 AGENTS.md 时 | `2101010420282855566` |
| 用技能和工具搜索代替新增子代理 | — | 想加子代理前先查是不是系统提示臃肿；只在并行、需要新上下文、单代理选不对工具时保留子代理 | `2114967833708732607` |
| "You should know" 插件：扫描 Claude 输出中你可能漏看的重要信息 | `/plugin enable cc-plugin-you-should-know@builtin` | 怕错过 Claude 输出里的关键信息时 | `2106288676796055820` |

## 3. 技能 / 插件的评测

| 是什么 | 命令 / 设置（原文） | 何时用 | 出处 |
|---|---|---|---|
| 测试技能或插件是否真的改进了 Claude 的回答 | `claude plugin eval init`，在插件目录里告诉 Claude 好结果长什么样，它会写测试用例；然后 `claude plugin eval .` | 发布或修改技能/插件前 | `2101921871092658655` |
| 校验插件 / 查看 mod 挂了哪些钩子、调用了什么 | `claude plugin validate`（对 mod 目录运行） | 写完 mod 后自检；安装别人的 mod 前审查 | `2115326629488824753` |

## 4. Mods、主题、输出风格

### 4.1 Mods 概念（`2105908136154673323`, `2115326629488824753`）

- **是什么**：在会话里运行的小型 JS/TS 文件，可监听事件、改写行为、绘制 UI；作为插件分享 (`2105908136154673323`)。技术上是"打包在插件里的 hooks"，可看到会话内所有事件：工具调用、提交 prompt、回合与会话起止、斜杠命令、每次 UI 渲染 (`2115326629488824753`)。
- **三种动作**：Observe（放行并观察）、Rewrite（改写事件给后续钩子）、Answer（自己处理，默认行为不执行）。描述需求时用这三个词想清楚："拒绝某类命令"是 answer，"每回合后快照"是 observe (`2115326629488824753`)。
- **与 settings hook 的区别**：settings hook 是每次事件跑一次的 shell 命令；mod 只加载一次，保有自己的状态和 UI，还能回调 Claude Code（开 pane、起进程、注册斜杠命令或模型可调用的工具）(`2115326629488824753`)。
- Claude Code 自己的 AGENTS.md 支持和 `/diff` pane 就是用 mod 实现的，代码在 anthropics/claude-code 的 `mods/` 目录 (`2115326629488824753`)。

### 4.2 创建与迭代

| 步骤 | 命令 / 做法（原文） | 出处 |
|---|---|---|
| 用自然语言让 Claude 写 mod | 运行 `claude`，描述想看到的东西；逐个批准 Claude 写的文件；问是否启用 hot reloading 时答 yes；回合结束 mod 出现。prompt 不必提事件、状态或 API | `2115326629488824753` |
| 边问边改 | 例如 "make Storm start at 70%"、"add the dollar cost at the end"，无需重启 | `2115326629488824753` |
| 调试 | 视觉元素消失时运行 `claude --debug`，找 "a hook returned a tree that does not validate" 一行 | `2115326629488824753` |
| API 参考 | API 可能随版本变化；加载 mod 时类型声明写入 mod 的 `.claude-plugin/types/`，以此为当前版本参考 | `2115326629488824753` |
| 保留 mod | 这样建的 mod 只在当前会话加载、目录会被清理；把目录从 `~/.claude/dev-mods/<session-id>/` 复制出来，按插件安装 | `2115326629488824753` |

### 4.3 发布、安装与安全

| 是什么 | 命令 / 做法（原文） | 出处 |
|---|---|---|
| 发布 | 放进 GitHub 仓库并加 marketplace 文件；照常推送更新；可在 claude.ai/directory/manage 提交到 Claude 目录 | `2115326629488824753` |
| 安装（三条命令） | `/plugin marketplace add` 仓库（如 your-org/my-mods）；`/plugin install` mod 名（如 `token-weather@my-mods`）并选 scope；mod 没自动启动时 `/reload-plugins` | `2115326629488824753` |
| 安全 | mod 不在沙箱里：能读文件和密钥、起进程、发网络请求、批准工具调用。读源码、只装信任的作者的；装前用 `claude plugin validate` 看它挂什么、调什么 | `2115326629488824753` |
| 引文补充 | mods 随插件分发，在 CLI 或桌面版用 `/plugin` 安装 | `2105908136154673323` |

### 4.4 示例 mod（`2115326629488824753`，代码在 anthropics/claude-code-playground）

- **Token Weather**：每回合后在 prompt 上方一行显示上下文窗口占用（天气图标、百分比、token 数、近几回合迷你图、本回合新增）；纯 observe + 渲染。
- **Blast Radius**：拦截可能危险的 Bash（`rm -rf`、`git reset --hard`、`git clean`、force push、数据库迁移），用 dry run（如 `git status --porcelain`、`git clean -n`）算出影响，弹 Proceed/Cancel；按 2 拒绝、按 1 照常执行；10 分钟无响应则拒绝。它只读命令文本，`$(…)`、别名、脚本可绕过——是安全网不是防火墙，硬拦截要用 permission rules。
- **Replay Theater**：只观察 Edit/Write，回合结束后输入 `/replay`（或 `ctrl+x` 再 `Tab` 聚焦横条，再按 `r`）逐步回放 diff；子代理的编辑并入主回合。
- 社区 mod：Daniel Avila 的 `/stack`（列出技能、子代理、命令、hooks、MCP、插件）；pro-vi 的 cc-stretch（伸缩文本）；halluton 的 Mindful Claude（呼吸动画）；Federico Viticci 的 RemCTL（Today mod 显示当天提醒）。
- 方法：每个 mod 从一个问题开始（还剩多少上下文？要跑什么命令？刚改了什么？），告诉 Claude 想看到什么、在什么条件下，实现交给 Claude。

### 4.5 主题与输出风格

| 是什么 | 命令 / 设置（原文） | 何时用 | 出处 |
|---|---|---|---|
| 主题 = 带干净 UI 外观的 mod：响应式动画背景、自定义配色，直接让 Claude 生成 | 直接告诉 Claude 想要的样子；引文：桌面版，可用 theme-examples 插件起步 | 想定制外观时 | `2121489809453776909` |
| Concise 输出风格 | `/config` → Output style，或在 settings.json 加 `"outputStyle": "Concise"` | 想要简短直接的结果；需要细节时仍可追问 | `2118958843501920268` |

## 5. Projects、云会话、Code Mode、Claude Ship

### 5.1 Projects 与云会话

| 是什么 | 命令 / 设置（原文） | 何时用 | 出处 |
|---|---|---|---|
| Project：持续的对话，Claude 把目标拆成线程，在云端并行跑，关电脑后继续 | — | 一串相关工作、跨越多个会话时；指令、仓库、记忆只设一次；批量交出任务后回到 Overview pane 看哪些完成、哪些 PR 就绪、哪些等你回答 | `2100634616147464492`, `2108624231210844181`, `2115688494865465370` |
| 并行的前提 | — | 单个会话能不靠你完成之后，并行会话才划算；没有 Project 时你得自己当多个会话的经理 | `2115688494865465370` |
| 云会话 | 从 claude.ai/code、Claude app 或 `claude --cloud` 启动 | 想合上电脑时。运行在独立 VM、仓库是全新 clone，开始前先 push；任务需要本机独有资源时留在本地；可用手机查看、回答问题，然后审 diff、开 PR | `2115688494865465370`, `2103137385038942481` |

### 5.2 Code Mode（实验性，`2124229492248019362`）

- **是什么**：Claude 写并运行 JavaScript 来完成多步工具调用——在一个脚本里并行跑多条命令、传参、过滤输出，而不是一次一个工具调用，以提高速度和上下文效率。
- **启用**：`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1 claude`，或把该环境变量写进 `~/.claude/settings.json`。
- **查看生成的脚本**：在 transcript 查看器里按 `Ctrl+O` 展开折叠的 Code 行。
- **后台运行**：在 auto 或 bypassPermissions 模式下，脚本可在后台跑最多两小时（测试套件、复杂构建），期间可继续交互；`/tasks` 查看和控制后台脚本。
- **权限**：脚本内每个工具调用仍受 deny/ask 权限策略、沙箱约束和 PreToolUse hooks 约束；可专门给 REPL 工具定义 hook，执行前检查生成的 JS，或在读入上下文前脱敏 token。
- **适合**：多文件审计、批量编辑、并行搜索+过滤。反馈用 `/feedback`。

### 5.3 Claude Ship（`2124960211287101656`）

| 组件 | 要点 |
|---|---|
| Code Review（GA） | 对 PR 做多维深度审查：收集发现、对抗式验证、分类、发评论；每个仓库可选 Quick / Standard / Deep |
| PR Steward（beta） | 处理失败的 CI、合并冲突和评论，保持 PR 为绿；每次 push 后说明做了什么、如何撤销；用 Claude 评论指挥或叫停；不设计为批准或合并 |
| Claude Approvals（beta） | 执行团队写在仓库文件里的策略，"a smarter CODEOWNERS"；可参考 Code Review 结果和自定义自然语言分类器；建议先 observe-only 模式，再在分支保护里设为必需检查 |
| 开发者用法 | 升级本地 CLI，准备推送时输入 `/ship`：推送、建 PR、审查、处理反馈和失败检查；能否合并由权限和分支保护决定 |
| 管理员用法 | 按仓库启用；Code Review 与 PR Steward 按仓库开关，Approvals 在已连接仓库默认分支上有策略文件时启动；可设 Code Review 和 PR Steward 的花费上限 |
| 可用范围与计费 | GitHub 仓库，Team 与 Enterprise 计划；按 token 计费，随 PR 数、审查深度、Steward 投入而变 |

## 6. 价格、额度、补偿

| 日期 | 内容（原文数字） | 出处 |
|---|---|---|
| 2026-09-22 | Opus 5.5 比 Opus 5 成本低 40%，cache read 便宜 60% | `2102436416437580159` |
| 2026-09-23 | Pro/Max/Team 用户获得一次 banked reset | `2102646645594652818` |
| 2026-09-24 | 云会话 GA 一次性额度：Pro $100、Max $250；先花额度再回到计划用量 | `2103137385038942481` |
| 2026-09-27 | Opus 5.5 降价直接体现在额度上：比 Opus 5 多用约 25%；cache read 便宜 60%，输出快 30% | `2104275234178351297` |
| 2026-10-10 | Max 与 Team 含每月 API 额度：Max 5x $100、Max 20x $200；引文：Team 最多 $500（共享池）；可用于 API、Managed Agents、Agent SDK | `2108860029982163013` |
| 2026-11-26 | Pro/Max/Ultra/Team 的 11 月 10 日完整重置在 Settings > Usage 里，有效至 12 月 10 日；Max 与 Ultra 可领每月 API 额度（$100/$200）；5.2 发布时未用的 Fable 限额重置有效至 3 月 8 日 | `2126034792424919200` |
| 2026-11-23 | Claude Ship 按 token 计费，管理员可设花费上限 | `2124960211287101656` |

## 7. 其他帖子里出现的命令（交叉索引）

不属于 `tips`/`product` 标签，但 Addy 在文章中给出了具体命令；方法论本身见 01-methods-catalog。

| 命令 / 设置 | 用途（原文要点） | 出处 |
|---|---|---|
| `/goal` | 给长时间后台任务设定条件，由另一个模型在每回合后检查 | `2115688494865465370`, `2119332146485891501`, `2122590683055993308` |
| auto mode | 新版终端交互会话默认；由分类器审查动作而非权限弹窗；不保证安全，汇报时让它给出命令和输出或截图 | `2115688494865465370`, `2119332146485891501` |
| Stop hook | 在类型检查通过前不让回合结束 | `2119332146485891501` |
| `/code-review` | 把 diff 交给没看过对话的子代理审查；可只要正确性问题、忽略风格；effort 从 low 到 max，记住上次的 effort；ultra 在云端运行、需登录、可能单独计费；后台 `--fix` 的修改可能不被 `/rewind` 捕获，先 commit；本地版读 CLAUDE.md 不读 REVIEW.md | `2098662421644853433`, `2115688494865465370`, `2119332146485891501`, `2125492213903978917` |
| `/security-review` | 本地安全审查；也有开源的 security review GitHub Action | `2114604912520921136` |
| plan mode | 先迭代计划再委托编码 | `2119332146485891501` |
| `/batch` | 把大型机械改动拆成 5–30 个任务、展示计划、在独立 worktree 中执行、每个开一个 PR | `2119332146485891501` |
| `/rewind` | 把代码和对话回滚到更早的点 | `2119332146485891501` |
| Esc | 发现跑偏立即打断 | `2119332146485891501` |
| `/ship` 细节 | 无 PR 时：按 `git add -A` 方式提交（先跑 `git status`）、建分支、写提交信息（可 Esc 中止）、以你的身份推送建 PR、跑 `/code-review`、监视 PR 最多七天；不提交疑似密钥文件和规则文件（CLAUDE.md、REVIEW.md、`.claude/`、`.github/`）；公开仓库不替你提交；`+name` 指定额外 bot；`/ship terms` 查看条款 | `2125492213903978917` |
| watch 前提 | 需 `gh auth login`；非 auto 模式每个提示都会停；bypass-permissions 下不 watch；Windows 上不启动 watch；保持分支检出，另开 worktree 干别的；仓库 `.claude/settings.json` 里有针对 Bash 的 PreToolUse 或 PermissionRequest hook 时 watch 无法启动 | `2125492213903978917` |
| `/steward`、`/steward stop`、`/ship stop` | 只跑 watch，不先审查；不带 PR 号则看当前分支；已打 Steward 标签的 PR 不跑本地 watch | `2125492213903978917` |
| `@claude steward`、`@claude stop`、`@claude approve`、`@claude approvals rerun` | PR 评论里启动/停止 PR Steward、作者补席位、清理陈旧结果 | `2125492213903978917` |
| `.claude/approvals.yml` | Approvals 策略（从默认分支读）：`seats`、advisory 行、override、`mode: observe`、`nested: inherit` | `2125492213903978917` |
| `.claude/classifiers/<name>/def.yml` | 自定义分类器（默认分支），每次运行计费，observe 模式也计费 | `2125492213903978917` |
| `.claude/skills/verify/SKILL.md`、`.claude/skills/steward/SKILL.md` | 启动/验证应用的步骤；PR 维护规则（本地 watch 读工作目录，PR Steward 读默认分支） | `2122590683055993308`, `2125492213903978917` |

## 8. 模型与产品发布一览

| 日期 | 内容 | 关键数字（原文） | 出处 |
|---|---|---|---|
| 2026-09-17 | Claude Code Projects 开始推出（部分 Pro/Max 用户，云会话） | — | `2100634616147464492` |
| 2026-09-18 | Claude Code 支持 AGENTS.md（无 CLAUDE.md 时回退） | 版本 2.1.277（引文） | `2101010420282855566` |
| 2026-09-22 | Claude Opus 5.5 发布 | 成本低 40%，cache read 便宜 60%，多数任务达 Fable 5.1 水平 | `2102436416437580159` |
| 2026-09-23 | Opus 5.5 成为 Addy 的日常主力 | — | `2102646645594652818` |
| 2026-09-24 | Opus 5.5 逐帧用 JS 绘制 "how browsers work" 动画 | 40 秒 | `2103009037164110327` |
| 2026-09-24 | Claude Code 云会话 GA | Pro $100 / Max $250 一次性额度 | `2103137385038942481` |
| 2026-09-27 | Opus 5.5 额度更耐用 | 约 25%；输出快 30% | `2104275234178351297` |
| 2026-09-28 | Claude Sonnet 5.5 发布 | 快 30%，多数工作成本最多低 30% | `2104633511584084309` |
| 2026-10-01 | claude.dev 开发者站上线 | — | `2105539239949877335` |
| 2026-10-02 | Claude Code mods 发布 | — | `2105908136154673323` |
| 2026-10-03 | "You should know" 内置插件 | — | `2106288676796055820` |
| 2026-10-07 | Claude Haiku 5.5 发布，可调 effort | 运行成本比 Haiku 4.5 低约 75% | `2107896466522222699` |
| 2026-10-09 | Projects 向 Pro/Max 开放 | — | `2108624231210844181` |
| 2026-10-10 | Max/Team 每月 API 额度 | $100 / $200 | `2108860029982163013` |
| 2026-10-21 | Claude Duet（主动式 agent app）研究预览候补 | 运行在 Opus 5.5，6,000 个连接器/插件 | `2113015448203862255` |
| 2026-11-04 | 游戏规则更新：可以用游戏名描述玩法，Claude 做同类原创游戏；要求复制原作时会提议做类似的 | 版本 2.1.317 | `2117848568535106001` |
| 2026-11-05 | X 网页端在慢网络下加载提速（非 Claude 产品） | 8–13 倍 | `2118132652280783064` |
| 2026-11-07 | Concise 输出风格 | — | `2118958843501920268` |
| 2026-11-09 | Claude Fable 5.2 发布 | 输出最多快 30%（对比 Fable 5.1） | `2119869672573251887` |
| 2026-11-14 | Claude Code 主题（基于 mods） | — | `2121489809453776909` |
| 2026-11-21 | Code Mode（实验性） | 后台脚本最长两小时 | `2124229492248019362` |
| 2026-11-23 | Claude Ship（Code Review GA，PR Steward 与 Approvals beta） | — | `2124960211287101656` |
| 2026-11-26 | 重置与额度提醒 | 12 月 10 日 / 3 月 8 日截止 | `2126034792424919200` |
| 2026-12-05 | Claude changelog 页面上线，汇总 Claude、Claude Code、Claude Platform 更新 | — | `2129109534765703570` |
