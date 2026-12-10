# real_v2 优化轮次（2026-12-10）

用 real_v2（68 个真实回归 bug，dev 40 / holdout 28）做的一轮优化。规则和上一篇
（`2026-12-10-real-v2-eval.md`）一致：

- 只在 dev 上迭代，候选必须过 `selfimprove.gate`（任何一个 case 退步即拒绝）。
- 通过 dev 门的候选才在 holdout 上跑一次确认；每次 holdout 调用都记在 `holdout_log.jsonl`。
- 所有模型调用都由 Sonnet 通过 relay 盲答；判定先按位置（同文件 ±5 行），再由另一个
  Sonnet 法官判断是否是"同一个缺陷"。

## 起点：基线到底弱在哪

`standard`（correctness / edge_cases / intent 三个 lens，3 票 2 过）在 dev 上召回 29/40 = 72.5%。

1. **精度不是问题。** 38 条没对上答案的 important 发现，盲审判定 37 条是真 bug（有几条直接跑代码复现），
   见 `adjudication-dev-standard.json`。所以优化方向是召回，不是压误报。
2. **三个 lens 高度重叠。** dev 上 30 个原始命中里，correctness 25、intent 25、edge_cases 27；
   各自独有的只有 1、1、2 个。再加同类 lens 收益很小，要加就加看问题角度不同的。
3. **漏掉的 bug 有共性。** 大多是"改了别人依赖的东西"：默认值、签名、序列化格式、子类继承的行为、
   最低支持的 Python 版本。现有 lens 都在看"这段代码对不对"，没人问"谁依赖旧行为"。

据此新增了 `contracts` lens（`addyflow/review/prompts.py`）。

## 候选与结果

| 候选 | 改动 | dev 召回 | 对比基线 | 结论 |
|---|---|---|---|---|
| 基线 `standard` | 3 lens | 29/40 | — | — |
| 1 `standard_contracts` | 用 contracts 替换 intent | 31/40 | 好 3 / 坏 1 | **门拒绝**（rich-829cd5f7 只有 intent 能抓到） |
| 2 `standard_plus_contracts` | 保留三个，再加 contracts | 31/40 | 好 2 / 坏 0 | **通过** |
| 3 `plus_contracts_vsys2` | 候选 2 + 新验证器提示词 | 31/40 | 与候选 2 完全相同 | 无收益，不采纳 |

候选 2 的两个增益要分开看：

- `rich-062488ff`（3.11 也有 `co_positions`，版本门却写成 3.12）是 contracts lens 抓到的，两个含
  contracts 的候选都抓到了，法官判定也没有争议。
- `rich-d598f371` 在基线里其实也找到了，只是被验证投票否掉；这次投票通过了。这属于投票噪声，不能算在 contracts 头上。

所以诚实的说法是：dev 上 contracts 带来 1 个稳定增益，另 1 个是运气。

### 候选 3：为什么验证器改了没用

候选 2 有 3 个 case 是"原始命中、被验证否掉"。看投票理由，很多写的是"这个改动是有意的，所以不是缺陷"。
于是试了 `VERIFIER_SYSTEM_V2`，补一句"看起来有意不等于正确，要看谁会被打破"。

结果 dev 上一个都没变，那 3 个 case 依然被否。细看后发现验证器其实是对的：那几条发现只是**位置**对上了，
说的不是同一个问题。例如 httpx 那条说"带通配符的 NO_PROXY 失效"，而旧代码本来就不支持通配符；
rich 那条说 `isatty()` 返回 None，但调用方全都只做真值判断。验证器不是过严，所以没有采纳 v2。
代码里保留了可切换的 `verifier_system` 参数，默认值不变。

## holdout 确认（只跑一次）

| | 召回 | 原始命中 | 调用次数 |
|---|---|---|---|
| 基线 `standard` | 22/28 = 78.6% | 23 | 232 |
| 候选 2 | 23/28 = 82.1% | 24 | 273 |

配对比较：好 1 / 坏 0，门通过。唯一的增益 `rich-caafa9c6`（attrs 分支里的局部变量 `fields`
遮蔽了 `dataclasses.fields`）由法官判为同一缺陷；同一位置另外 5 条说递归保护、`__repr__` 的发现
都被判为"不同问题"，说明这次判定不是放水。

两个 split 合计：51/68（75.0%）→ 54/68（79.4%），68 个 case 里没有一个退步。

## 采纳与代价

- `config.LEVELS["standard"]` 和 `"deep"` 加入 `contracts`。
- real_v2 的 `standard` 变体改为显式固定三个 lens，这样历史答案仍然可复现：重跑报告没有产生任何新请求。
- 代价：每个 PR 多 1 次 finder 调用，加上它带来的验证票。实测调用次数约 +18%～20%
  （dev 323→389，holdout 232→273）。relay 估算的输入 token 偏高，因为 AnthropicBackend 对共享前缀
  做了 prompt caching，实际计费的增量会小于这个数字。

## 统计上的保留

增益很小（dev +2、holdout +1），配对符号检验分别是 p=0.5 和 p=1.0，bootstrap 区间的下界都是 0。
能确定的是"没有退步，且方向一致"；不能说"显著提升"。采纳的理由是门规则（零退步）加上两个 split
方向一致，而不是显著性。

## 下一步值得做的

1. **验证投票的随机性**：同一条发现在不同轮次里时过时不过（`rich-d598f371`）。可以试 5 票 3 过，
   或者对 2:1 的票再追加投票，先在 dev 上量化翻转率。
2. **法官一致性**：holdout 有一批法官 `why` 字段是模板化的一句话。增益 case 我都人工复核过，
   但应该给所有翻转的 case 加第二个独立法官。
3. **扩充 holdout**：28 个 case 只能看出大的回退，看不出 +1 这种差异。新挖 case 应优先补 holdout。
