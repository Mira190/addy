# addy — Addy Osmani 的 agent 时代工程方法：蒸馏 + 可运行流水线

把 [@addyosmani](https://x.com/addyosmani) 在 X 上 2026-09-07 至 2026-12-09 的全部发言（58 条帖子，其中 9 篇 X Article，外加 1 条提及）按第一性原理整理成知识库，并把其中的 code review / 验证流程还原成一条可以直接装进仓库的流水线 **addyflow**。

> addyflow 是根据公开文章对流程的**独立实现**，不是 Anthropic 产品（Code Review、PR Steward、Claude Approvals、`/ship`）的源码，也与 Anthropic 无关。

## 目录

| 路径 | 内容 |
|---|---|
| `knowledge/` | 中文知识库。从 `00-first-principles.md` 读起；`01-methods-catalog.md` 是全部方法的总表；`traceability.md` 把每条原则对应到帖子、代码和测试 |
| `corpus/` | 帖子索引（`posts.md`、`index.json`）、外链清单（`sources.md`）、人工标注的主题（`topics.yml`）。全文不入库，用 `scripts/fetch_corpus.py` 下载到 `corpus/raw/` |
| `addyflow/` | 流水线（Python ≥ 3.10，唯一运行时依赖 PyYAML；调模型时需要 `anthropic`） |
| `templates/` | 直接拷进你的仓库的配置：`pipeline.yml`、`REVIEW.md`、`CLAUDE.md`、`.claude/approvals.yml`、分类器、verify/steward skill、hooks、PR 模板、CI workflow |
| `tests/` | 50 个测试，包括基于 Hypothesis 的属性测试和真实 git 仓库里的端到端测试 |
| `vendor/agent-skills/` | Addy 自己开源的 [agent-skills](https://github.com/addyosmani/agent-skills)（MIT），固定在 `57d90c8b`，见 `vendor/README.md` |

## 流水线一览

文章描述的是 6 层检查 + 回滚（`2114604912520921136`），addyflow 一层对应一组模块：

```
 1 提 PR 前验证     addyflow verify            pipeline.yml 里的检查，便宜的先跑，失败即停；证据绑定 git tree
                   addyflow commit-msg        commit 关卡 off/observe/enforce，写入 Verified-By trailer
 2 AI 代码评审      addyflow review            并行 finder → 独立 verifier 投票 → 过滤 → Important/Nit/Pre-existing
 3 安全评审         addyflow review --security
 4 自动检查 + 模板   addyflow gate              CI、PR 模板 Testing/Risk/How to revert、未关闭的评审 thread
 5 按风险的人工批准  addyflow approvals         .claude/approvals.yml（从默认分支读）+ 风险分类 + 自定义分类器
 6 发布            gate.rollout_readiness      flag、内部先行、分阶段、一步回滚（就绪检查）
 7 回滚与改进       addyflow eval / metrics     事故语料逐阶段 recall、人力指标 + 回滚护栏、规则挖掘
```

评审会收敛：最多 3 轮，之后返回 `re-evaluate`；第 2 轮起只审新 diff；已报过的不再报；每条 finding 带 bug 类别。规则文件（REVIEW.md、CLAUDE.md、审批策略、分类器、检查清单、pipeline.yml）一律从 base 分支读取，PR 改不了评判它的规则。

## 安装与使用

```bash
pip install -e ".[anthropic,test]"
```

```bash
python -m pytest -q
```

在你的仓库里：

```bash
cp -r /path/to/addy/templates/. . && mv github/workflows/addyflow.yml .github/workflows/ && rmdir -p github/workflows
```

```bash
cp templates/hooks/commit-msg .git/hooks/commit-msg && chmod +x .git/hooks/commit-msg
```

然后编辑 `pipeline.yml` 里的检查命令。常用命令：

```bash
addyflow verify
```

```bash
addyflow review --base origin/main
```

```bash
addyflow review --base origin/main --worktree --level quick
```

```bash
addyflow approvals --base origin/main --pr pr.json
```

```bash
addyflow gate --base origin/main --pr pr.json
```

`review`、`approvals`（仅当策略引用了 `repo/` 分类器时）和 `eval` 需要调用模型：设置 `ANTHROPIC_API_KEY`，或在本机用 `ant auth login` 登录。默认模型 `claude-opus-5-5`、effort `medium`（"Opus 5.5 at medium is a great daily driver ... raise the effort before you switch models"，`2121732470118965298`），可在 `pipeline.yml` 修改。`--backend none` 可以在不调用模型的情况下跑其余步骤。

`pr.json` 是 PR 的事实描述（作者、head sha、正文、批准记录等），CI workflow 示例里有从 GitHub 事件生成它的脚本。

## 刷新语料

```bash
python scripts/fetch_corpus.py
```

```bash
python scripts/build_index.py
```

数据来源是 X 的备份镜像 [xnews-opal](https://xnews-opal.vercel.app/#/people/addyosmani)。新帖子需要先在 `corpus/topics.yml` 里标主题，`build_index.py` 会列出未标注的帖子。

## 版权与引用

- 本仓库原创的代码和文档采用 MIT 许可（`LICENSE`）。
- `corpus/` 只收录每条帖子不超过 280 字符的摘录和原帖链接；`knowledge/` 是转述，英文短引均标注帖子 ID。完整原文版权归作者所有，请到原帖阅读。
- `vendor/agent-skills/` 保留其原始 MIT 许可。
