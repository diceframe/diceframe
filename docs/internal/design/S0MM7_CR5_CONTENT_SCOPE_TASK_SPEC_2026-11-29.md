# 任务书：S0-MM7 CR 5 填量与缺口判定（**未完成**）

| 项 | 值 |
|---|---|
| 切片 | S0-MM7（MM 线第三条数据片，接 S0-MM1/2/3a–d/4/5/6） |
| 载体 | `scripts/rulesets/import_srd_beasts.py`（判定）与 `content/monster_catalogs/srd_monsters.json`（数据） |
| 数据源 | open5e v2，`document__key=srd-2024`，本地过滤 `cr <= CR_MAX`（API 的 `cr__lte` 仍不生效） |
| 基线 | `origin/main` = `73b9ed84`；工作树 `E:/w43`，分支 `feat/dnd2024-s0mm4-cr4`（= #900 head） |
| 状态 | **未完成，未提交。** 数据已回退到已提交的 160 条；只有判定修复在工作树里 |

## 0. 这轮发生了什么（务必先读）

最初的口径是"CR 上限 4 → 5，只收不需要新原语的怪"，据此入库了
`giant-shark` / `hill-giant` / `otyugh`，提交 `b99bbf78`。

**独立审核推翻了其中两只**：Otyugh 的 Tentacle Slam 原文是
"Failure: 16 (3d8+3) Bludgeoning damage, **and the target has the Stunned condition** until the start of the otyugh's next turn"，
而 `parse_save_action` 只读伤害、`unmapped()` 的 rider 线索检查只覆盖攻击路径，
于是这只"招牌被砍掉一半"的怪被判成零缺口。

顺着这条线查下去，判定层有四个互不相同的问题（见 §2），修完后**已交付的 CR 2–4
档位里也有 7 只需要移出**（其中 4 只是 S0-MM6 刚做完的 Parry）。

所以本切片现在的形态是：**判定修复 + 下一档填量**，但数据重生成会删掉已交付条目，
那是独立决定，需要维护者确认口径后再跑。

## 1. 缺口判定的四个问题

| # | 问题 | 证据 |
|---|---|---|
| 1 | `parse_save_action` 只读 `on_fail` 的伤害；`unmapped()` 只对攻击做 `_CLAIMS_A_RIDER` 检查，save 动作整条跳过 | Otyugh 的 Tentacle Slam（Stunned 丢失） |
| 2 | `parse_riders` 的 `until` 是可选的，`So` 会吃掉 `Poisoned condition. Whenever the Poisoned target…` 里的 `s`，于是"没有期限的条件"被判成"解析成功" | Otyugh 的 Bite（每次长休 DC 15、HP 上限 −5 的疾病段整段消失） |
| 3 | 同一击上第二个体型门（`and … it has the Prone condition`）被静默丢掉 | 目前 SRD 里没有触发样例，属预防 |
| 4 | `unmapped()` 与 `map_*` 是两份实现（"再解析一遍 prose"），天然会分叉 | 问题 1–3 的共同根因 |

修法：判定改成**读回已落地的 profile**（与产物同源），并补一条硬线索——
"这段话说了一个没有期限的条件"（`has the X condition.` 后面紧跟非 `until` 的分句）
就是缺口，因为引擎只剩"按遭遇"的兜底，那是数据泄漏，不是规则。

## 2. 修完后 CR ≤ 4 的影响面（实测）

用新判定重跑，`entries` 157 → 150、`incomplete` 76 → 82、`skipped` 61 → 90（CR ≤ 4 口径下）：

| 类 | 条目 | 原因 |
|---|---|---|
| **被移出 entries** | `knight`(3)、`bandit-captain`(2)、`warrior-veteran`(3) | `Parry (Reaction)`：S0-MM6 收的 Parry 引擎按"加熟练加值"落地，而 Knight 原文是 +2 |
| | `hill-giant`(5)、`otyugh`(5) | 无期限条件 / save 动作丢 Stunned |
| | `ankylosaurus`(3)、`winter-wolf`(2) | `Tail` / `Bite` 的 `prone` 没有期限词 |
| **incomplete 新增** | `wolf`、`dire-wolf`、`mastiff`、`brown-bear` | `Bite`/`Claw` 的 `prone` 没有期限词 |
| | `constrictor-snake` | `Constrict` 的 rider 未被解析 |
| | `noble` | `Parry` 加值问题 |

**这就是必须先问的问题**：已交付档位（CR 0–1）里那些"没有期限的 prone/poisoned"
是否要按缺口记账？它们的事件本来就在按遭遇兜底（`GAP-38` 已登记过这一类），
把它们记成 incomplete 是诚实，但会改 82/90 这两个数字与既有断言。

## 3. 数据侧还没做

重跑 `--max-cr 5` 在 CR 5 里只剩 **1 只**零缺口：`giant-shark`
（`hill-giant` 的 Tree Club 无期限，`otyugh` 的两处见上）。也就是说
"CR 5 只收不施法的"这条口径在修复后的判定下**几乎没有内容可收**。

剩下的 CR 5 需要的新原语，实测归类：

| 原语 | 需要的怪 | 说明 |
|---|---|---|
| save 动作的多目标/区域 | 5 条 Young Dragon 的吐息 | 现在 `save action` 只接受一个 `target_id`（`validation_movement.py`），无法表达 30 尺锥/线 |
| 吐息附带条件 | Young Brass（Sleep）等 | save 动作的 `on_fail` 只有 `damage`/`item` 两种载荷 |
| 无期限条件的规则语义 | Hill Giant、Otyugh、Triceratops、Ankylosaurus… | 与 §2 的问题同源：要么加"直到 X"的第三种期限，要么承认"没有期限"是合法时长 |

注：Wyvern（CR 6）实测零缺口，只要把上限提到 6 就能进——这是最便宜的一步。

## 4. 本轮验收

- `tests/rulesets/test_dnd2024_srd_importer.py`：20 passed
- `tests/rulesets/test_dnd2024_monster_catalog.py` + `monster_facts` + `form_panel`：120 passed
- `ruff`：通过
- 全量：未跑（用户要求次日）
