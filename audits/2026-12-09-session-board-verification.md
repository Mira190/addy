# 用 session board 做独立验证（2026-12-09）

目的：不再只看自己写的 eval，而是让彼此独立的云端会话从三个方向检查 addyflow。三个会话都是 Sonnet，都固定在 commit fbf645f：

| 会话 | 任务 | 看得到什么 |
|---|---|---|
| ① 审计 | 复现 ablation 报告的数字，检查标签和判分，审查最近三个改动的代码 | addy 仓库 |
| ② 盲审 | 像资深工程师一样人工审查 click 的 6 个近期 commit，能跑的就跑代码复现 | 只看 click，不看 addyflow 的输出 |
| ③ 实战 | 原样用 `addyflow review --backend relay` 审同样 6 个 commit，由 Sonnet 子代理回答请求 | addy 和 click |

6 个 commit：7e2545f、7996a89、90a2973、f8c5a8e、fc518e4、a6256bf。它们都是近几周才合入的，所以 click 的后续历史里还没有对应的修复，后续历史不能当作标准答案。标准答案只能靠复现。

## 1. 实战会话暴露了一个真实的产品 bug

③ 的结果无效：6 个 commit 里有 4 个以 exit 3（"达到轮次上限，重新评估"）结束，`findings: []`。③ 的诊断是对的：

- **账本按分支名作键。** 在同一个 clone 里切换 commit，6 个 commit 共用一个账本。
- **同一棵树的重跑也算一轮。** relay 流程需要反复运行直到没有待答请求，于是很快撞上 3 轮上限。
- **最严重的是，从第 2 轮起会切换到"增量 diff"。** 增量 diff 是"上次审过的树 → 当前树"，而上次那棵树属于另一个 commit。模型因此看到两个无关 commit 之间的大 diff，并把它们报成"回退了上游改动"。例如 f8c5a8e 的 intent 请求从 4 个文件膨胀到 40 个。

这在真实使用中同样会发生：分支名被复用、rebase 到新的上游、在 detached HEAD 上审查，都会触发。我们自己的 eval 从不走 CLI 的账本，所以从来没测到这里。

**修复（commit fa376db）：**
1. 同一棵树已有完成的结果时直接重放，不消耗轮次。结果为 incomplete 的除外，那种需要重试。
2. detached HEAD 用 `detached-<sha>` 作键。
3. 如果"自上次审查以来"的增量 diff 触及本次改动之外的文件，就判定账本属于另一个改动，重新开始一轮全新审查，不再拿无关代码去 diff。

三条各有回归测试。`test_loop` 的端到端测试也相应改了：以前它断言"同树重跑 = 第 2 轮"，这正是 bug 本身。

③ 在收到我的修复说明后，没有按"另一个会话"的要求切换代码版本，理由是这超出了用户的原始指令。这样做是对的。所以重跑由我在本会话里完成，命令相同，代码换成 fa376db（`evals/dogfood_click/step.sh`）。

## 2. 修复后的实战结果

- 6/6 个 commit 都在第 1 轮结束，没有一个 exit 3。
- 完成后每个 commit 又重跑了 2 次以上，全部打印"already reviewed in cycle 1"，账本仍是 1 轮。
- 共 33 次模型调用，约 1.56M 输入 token。全部回答都是盲答：每个请求由新的 Sonnet 代理只看请求文件作答；同一候选的不同票由不同代理投。

| commit | addyflow 输出 |
|---|---|
| 7e2545f | clean（finder 0 条） |
| 7996a89 | clean（finder 0 条） |
| 90a2973 | clean（finder 0 条） |
| fc518e4 | clean（finder 0 条） |
| f8c5a8e | 🔴 testing.py:65 控制字节从原始字节流里被删掉，不管字符集，也不管是不是二进制数据（2/2 票）<br>🔴 testing.py:70 被删掉的字节让 read1/read/readline 返回 b""，TextIOWrapper 把它当成流中途的 EOF（2/3 票） |
| a6256bf | 🟡 _termui_impl.py:539 缩写的 `--raw` 不再被识别为 raw 模式（2/2）<br>🟡 _termui_impl.py:542 短选项簇里的 'r' 即使是选项值（`-pError`）或 `-+R` 重置也被当作 raw（2/2） |

验证阶段否决了 4 条：f8c5a8e 的 3 条（都属于设计如此且有文档，比如"故意在 prompt 时暂停回显"），以及 a6256bf 的"Windows 上 less.exe 修复走不到"（2:0 否决，理由是旧代码就是这样，不是本次引入的）。

## 3. 裁决：addyflow 对比盲审

只有能复现、或能从代码直接确认的，才算"确认的缺陷"。

| # | 缺陷 | 确认方式 | 盲审 ② | addyflow |
|---|---|---|---|---|
| 1 | f8c5a8e 二进制 stdin 里的 0x04/0x1a 被吞掉 | 在 click HEAD 复现：命令只读到 `b'\x01\x02\n'` | ✅ high | ✅ important |
| 2 | f8c5a8e 中途返回 b""，被当作 EOF | ② 跑代码复现 | ✅ high | ✅ important |
| 3 | a6256bf `-pError`、`-+R` 被判为 raw | 在 click HEAD 复现：两者都返回 True | ✅ medium | ✅ nit |
| 4 | a6256bf `cmd_path.stem` 让 `less.sh` 也被当成 less（注释说 POSIX 精确匹配） | 读代码确认 | ✅ medium | ❌ 漏 |
| 5 | a6256bf `--raw` 缩写不再被识别（旧的子串检查能识别） | 在 HEAD 确认返回 False；less 允许无歧义的长选项缩写 | ❌ 漏 | ✅ nit |

**盲审报出、但不成立或无法确认的：**
- **90a2973 "context_settings 与 extra 冲突抛 TypeError"（② 评为 high）不是缺陷。** 这个 commit 自己加了 `test_context_settings_duplicates_extra`，明确要求重复键抛出这个 TypeError。文档说的"优先"指的是压过命令自己声明的设置。addyflow 的 edge_cases 角度也注意到了这一点，并且正确地没有报。
- fc518e4 中断落在 `exit_code` 赋值之前的竞态：② 自己评为 low，窗口极窄，没有复现。
- 两条文档措辞问题，以及 f8c5a8e "readlines 与 readline 不一致"：都没有复现，记为无法确认。
- a6256bf "Windows 上颜色设置不生效"：addyflow 的 intent 角度同样找到了，但两票否决，理由是旧代码就有、不在本 PR 范围内。我认为这个否决站得住，但这是判断问题，不计入任何一方。

**汇总（样本很小，只能看方向）：**

| | 确认缺陷召回 | 报出的 important/high 里有多少是真的 | 干净 commit |
|---|---|---|---|
| 盲审 ②（人工式，能跑代码） | 4/5 | 2/3（90a2973 那条 high 不成立） | 2 个判为干净 |
| addyflow standard | 4/5 | 2/2；全部 4 条报告都是真的 | 4 个判为干净，与可确认的结论一致 |

结论：
- 在这 6 个真实、无标签的 commit 上，addyflow 的召回与一位会跑代码的盲审者相当（各漏 1 条，漏的还不是同一条），而且报告零误报。
- 盲审者给出了一条 high 级别的误报；addyflow 的多角度加验证把类似的说法挡住了。
- 严重度上有一处分歧：a6256bf 的 raw 检测问题，addyflow 评为 nit，② 评为 medium。旧代码同样会误判 `-pError`，所以 addyflow 的"修得不完整，不是新引入的回归"更准确。

## 4. 审计会话 ① 的发现与处理

| 发现 | 处理 |
|---|---|
| 上下文预算不是上限，实测 356K/200K | 已修（fa376db）：分隔符、占位行、引用说明全部计入；先缩小测试和文档的窗口直至替换为具名占位，再缩小源码窗口，最小只保留改动行本身。原来超预算的 click commit 现在都 ≤200,000。有回归测试 |
| 删除行的窗口用了旧侧行号 | 已修：diff 解析时记录每个删除对应的新侧位置。有测试（复现审计的 150 行插入 + 删除场景） |
| 二进制文件纯改名导致 UnicodeDecodeError，整个审查崩溃 | 已修：git 输出以 errors=replace 解码。有测试 |
| `str.splitlines()` 会在换页符等字符处断行，行号与 git 不一致 | 已修：统一按 `\n` 切分（`diff.split_lines`）。有测试 |
| dedupe 用 `dataclasses.replace` 共享了 verifier_notes 列表，投票会写进 stages["raw"] | 已修，有测试 |
| 提前停止投票"与投满完全相同"的说法过头 | 改写为：去留结论相同（① 穷举 n≤7 的所有票序验证过），但票数、被跳过那票的错误不同。仍认为可以接受：被跳过的那票不会改变结论 |
| completion-nested 用例其实有两个 bug，总数应是 14 不是 13 | 已改：链式分支作为第二个答案（第 582 行）。14 个 bug 下：standard 14/14，quick 13/14 |
| §3、§6 还是修复前的数字；"省 27% token"其实是省 27% 调用、25% token；"30 倍"应为 38 倍 | 已在报告中更正，§9 给出最终数字 |
| 样本太小，不足以支撑"standard 优于 quick"、"一个角度就够" | 同意。见 §5 |

未修，记录在案：
- 同一角度内两条完全相同的发现不会被合并（这是设计取舍）。
- `_grep` 遇到含冒号的路径会解析错。
- 引用上限按 git 路径顺序截断。

## 5. 诚实的结论

- **这次 session board 验证最大的价值是找到了 eval 测不到的 bug。** 账本问题会让真实用户在第二次运行时得到"回退了上游"之类的幻觉发现，或者直接得到一个空的 exit 3。离线 eval 不走 CLI 账本，所以测不到。
- **两个工作流问题。** 一个 Sonnet 答题代理复制了另一个请求的分析（已隔离重答）；实战会话拒绝执行同级会话发来的指令。前者说明盲答规则需要持续抽查，后者说明跨会话编排时，每次改变实验条件都需要用户本人批准。
- **数字仍然很小。** v2 的 14 个 bug、7 个干净 PR，加上实战 6 个 commit 里确认的 5 个缺陷，不足以下统计结论。quick 与 standard 只差 1 个 bug（flag-value）。默认级别保持 standard 的理由是那 1 个真实回归，以及零误报，而不是显著性。
