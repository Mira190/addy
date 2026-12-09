# seeded_v1：用 Sonnet 当后端模型跑 addyflow 的评测

这里跑的都是 addyflow 真实的审查代码：查找 → 去重 → 投票 → 过滤 → 排序，再加评分。只有模型这一环被换掉了。
`addyflow.llm.RelayBackend` 会把每次模型请求（role、system、prompt、schema）写到 `relay/requests/`；外部答题方（本次是 Claude Sonnet 子代理）把 JSON 答案写到 `relay/answers/`。
请求的 key 是 role + system + prompt 的哈希，所以重跑结果是确定的。`relay/` 里已经存了本次 Sonnet 的全部答案，不用模型也能重现报告：

```bash
python run_eval.py report     # 召回 / 误报 / 各阶段丢失 / 调用次数
python decoys.py report       # 验证器能否拒绝看起来像真的假发现
```

换一个模型重测：清空 `relay/answers/`，先跑 `python run_eval.py step`，把 `relay/requests/` 里的请求交给新模型答完，
再跑 `step`（进入下一阶段），重复直到没有待答请求，最后跑 `report`。
改动了提示词、模型或工具之后要重新评分（2122590683055993308："Rescore the reviewer any time you change its prompts, tools or model"）。

## 数据集

- `build_cases.py` 用真实 git 生成 diff。答案行号通过头文件里的唯一子串定位，代码和答案键不会对不上。
- `cases.jsonl`：10 个植入缺陷的 PR，加 4 个正确的 PR 作对照。
- `hard.jsonl`：4 个更隐蔽的缺陷，加 4 个"像 bug 但其实正确"的陷阱。
- `decoys.py`：8 条貌似合理的假发现，直接送进真实的验证提示，测验证器的特异度。

全部代码都是为本评测合成的，不来自任何真实项目。

## 已知局限

- 规模小（22 个案例 + 8 个诱饵），只能当冒烟测试，不能当基准。缺陷都是单点、单文件为主。
- 答题方是 Claude Code 里的 Sonnet 子代理，不是 API 调用：同一个代理会按顺序连续答多个请求，独立性比 API 调用弱；
  也没有 effort / thinking 设置，不计 token。不同票号（verifier:0/1/2）交给不同代理，保证同一个候选的三票来自三个独立上下文。
- 子代理按指令只读自己的请求文件，但同一个目录里有答案键，盲评靠指令约束，不是硬隔离。
