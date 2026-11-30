# FD6b 任务书（修订）：专长取得的一个入口与来源规则

- 日期：2026-11-27（原版）；**2026-11-29 修订**
- 状态：待批准 → 按 FD2b 的实际落定重写
- 上游依据：`FD2_FEAT_ACQUISITION_AND_PROVENANCE_TASK_SPEC_2026-11-27.md` §2.1（重复取得按 `repeatable` 拒绝）、§3.1（**来源是派生视图，不新增存档字段**）；`FD6A_...` §2.4；GAP-53
- 前置：FD2b（#903，来源派生 + `acquire`）、FD3（#913，池归一）、FD6A（#902，槽定义）
- 边界：不改任何专长的效果；不加存档字段；不删 `class_feature_grants`（FD6c）

## 0. 为什么重写

原版（2026-11-27）的核心设计是新增 `features.feat_grants` 存档数组，与 `feat_refs` 并存，
由唯一的 `acquire_many` 维护。同一天定稿的 FD2 §3.1 给出了相反判断：**来源可以从
`background_ref` / `species_ref` / `class_feature_feat_choices` / `progression.history` 还原，
不需要新字段**。

FD2b（#903）已经按后一种判断落地：`features/feat_provenance.py` 提供 `FeatProvenance`、
`feat_provenance()`（派生）、`owned_feat_refs()`（索引）与 `acquire()`（重复拒绝）。本任务书
据此重写，原版的 `feat_grants` 存储、「归一化旧档」、「索引与记录一致性」三节整体删除——它们
是同一个问题的第二套方案，而第一套已经在代码里。

## 1. 现状（2026-11-29 逐点核实）

### 1.1 写入已经收口了一半

| 来源 | 写入位置 | 派生时如何被读到 |
|---|---|---|
| 背景 | `background.feat_ref`（只读） | `feat_provenance()` 直接读 |
| 物种 | `species_feat_refs` | 同上 |
| 职业 1 级槽 | `class_feature_feat_choices` | 同上 |
| 升级槽 | `progression.history[level].feat_ref` / `epic_boon_ref` | 同上（按 history 走） |
| 特性槽 | `feature_choices` | 同上 |

`derivation.py` 的建卡路径已在 #903 改为 `feat_provenance(...)` + `owned_feat_refs(...)`
（765 / 769 行），`feat_refs` 每次派生都重算。

### 1.2 还有一处手工维护索引

`progression/choices.py:238-242` 的修复路径：

```python
if feat_ref and feat_ref != PLAIN_ABILITY_FEAT_REF:
    owned = features.setdefault("feat_refs", [])
    if feat_ref not in owned:
        owned.append(feat_ref)
```

下一次派生就会被 `owned_feat_refs(provenance)` 覆盖，所以它是**死逻辑**：要么与派生一致（白做），
要么在不一致的窗口里被读者看到（索引与记录分叉）。这一段是本片要删的最后一个写入点。

### 1.3 来源规则没有实现

`acquire()` 只校验两件事：`repeatable` 与"同一来源给两次"。**它不校验这个来源允不允许给这条**：

| 规则 | 现在在哪里 | 问题 |
|---|---|---|
| 数量（`count`） | `species.feat_choice.count` / `choice.count` 各自校验 | 三处各写一遍 |
| 类别（`category`） | 建卡时 `_validate_feature_choices` 校验一次，升级时按等级表 | 两套 |
| 白名单（`allowed_refs` / `enabled_options`） | `_validate_feature_choices` + `advancement._feat_options` | 两套 |

结果是"这个来源能不能给这条"分散在三个模块，新增一个来源（例如专长域 C2 的第三方包）必须
在三处同时记得改。

### 1.4 四条战斗风格仍声明槽位关系

`content/feats/{archery,defense,great_weapon_fighting,two_weapon_fighting}.json` 里的
`requires: [{kind: "feature", id: "fighting_style"}]` 与 `choice.category` 表达同一件事。
两处并存时，"哪个授予路径有效"变成数据问题，而它应该是结构问题。

（原版指向 `advancement_feat_catalogs/srd_advancement_feats.json`，该文件已被 FD3 删除。）

## 2. 契约

### 2.1 不新增存档字段

沿用 FD2 §3.1：来源是派生视图。`feat_refs` 保持 `list[str]` 形状（全仓 60+ 读者），
由 `owned_feat_refs()` 维护，任何写入点不再手工 append。

### 2.2 `FeatGrantRule`：来源声明的翻译

```python
# features/feat_provenance.py
@dataclass(frozen=True, slots=True)
class FeatGrantRule:
    count: int                        # 这个来源允许给几条
    category: str = ""                # 空 = 不限类别
    allowed_refs: tuple[str, ...] = ()  # 空 = 不限（交给 category）
```

三个适配器，各读一种声明：

| 适配器 | 读什么 |
|---|---|
| `rule_from_species(species)` | `feat_choice{count, allowed_refs}` |
| `rule_from_feature(definition)` | `choice{count, category, enabled_options}` |
| `rule_from_advancement(definitions, category)` | `count=1`、`category`；`allows_plain_increase=True`（ASI 槽） |

### 2.3 `acquire()` 增加规则校验

```python
def acquire(
    existing, ref, source, *,
    repeatable: bool,
    rule: FeatGrantRule | None = None,
) -> tuple[FeatProvenance, ...]
```

`rule` 非空时依次校验（fail closed，报错含 ref、来源与违反的那条）：

| 条件 | 错误 |
|---|---|
| ref 的 category ≠ `rule.category`（category 非空时） | 不在该槽接受的类别 |
| `rule.allowed_refs` 非空且 ref 不在其中 | 不在可执行白名单 |
| 同一 `(source_kind, source_ref)` 给出超过 `rule.count` 条 | 数量不符 |

`count` 用"同来源已有条数 + 1 > count"判定，而不是在调用点先数一遍——否则又是两份实现。

### 2.4 两个写入点改调 `acquire()`

| 位置 | 改为 |
|---|---|
| `choices.py:238-242` 的 `owned.append` | 删除；`feat_refs` 交给派生 |
| `advancement.py` 写 `history[level].feat_ref` 之后 | `refresh_feat_refs(...)`：索引从来源重算，替代原来两处手工 append |

两条写入路径的共同点是"写来源、再刷新索引"，而不是"写来源、再往索引里追加"。
升级路径的"这个槽允不允许给这一条"已由 `_feat_options` 与 `_validate_feature_choices`
在提交前回答，所以它只需要刷新，不需要第二个 `acquire` 预检——第二份校验会与
选项层分叉，那是本片要消灭的形状。

### 2.5 删四条 `requires: feature`

`content/feats/` 的四条各删 `requires`。`feature` 这个 kind 仍被
`feat_requirements` 支持（判定读 resolver 的 owned 集），但当前 SRD 内容里已无消费者：
PHB 的 War Caster 用它，三书批次进来时会重新出现，届时不需要改判定代码。

## 3. 实现落点（白名单）

1. `src/rulesets/dnd2024/features/feat_provenance.py`：`FeatGrantRule` + 三个适配器 + `acquire` 的 `rule` 参数
2. `src/rulesets/dnd2024/progression/choices.py`：删 `owned.append`；调用 `acquire`
3. `src/rulesets/dnd2024/progression/advancement.py`：提交前用 `acquire` 预检
4. `templates/rulesets/dnd2024_srd/content/feats/{archery,defense,great_weapon_fighting,two_weapon_fighting}.json`
5. `tests/rulesets/test_dnd2024_feat_acquisition.py`（新建）；`test_dnd2024_feat_provenance.py`（补规则用例）
6. `pyproject.toml`（若新增文件）

## 4. 非目标与停止条件

**非目标**：`feat_grants` 存档字段（原版方案，已由 FD2b 取代）；删 `class_feature_grants`
（FD6c）；人类 `allowed_refs` 改 category（FD6c）；`feat_refs` 的元素形状（60+ 读者，须独立评审）；
专长效果；origin 专长池（FD3 已完成）。

**停止条件**：

- 需要改 `feat_refs` 的形状 → 停止；
- 需要为旧档报错 → 停止（旧档只归一化，不判损坏）；
- 需要让 `feat_provenance()` 依赖池的 id 顺序 → 停止（顺序由来源决定，不由池决定）。

## 5. 验收矩阵

1. 背景给的 Alert：`feat_provenance` 一条 `{ref: "feat:alert", source_kind: "background", source_ref: "background:soldier"}`（回归）。
2. 4 级选的 Grappler：`source_kind: "advancement"`, `level: 4`；`feat_refs` 与 provenance 顺序一致。
3. `repeatable: false` 的专长由两个来源给出 → `FeatAcquisitionError`，报错含两个来源（回归）。
4. `repeatable: true`（Skilled）由背景与升级各给一次 → 允许，两条记录。
5. **类别规则**：`general` 槽接受一条 `fighting_style` 专长 → 拒绝，报错含该类别。
6. **白名单规则**：物种 `allowed_refs` 不含的 ref → 拒绝。
7. **数量规则**：同一来源给两条而 `count=1` → 拒绝。
8. **索引不再手工维护**：修复路径跑完后 `features.feat_refs` 与 `owned_feat_refs(feat_provenance(...))` 逐项相等。
9. 四条战斗风格不再声明 `requires`；把它们装到一个没有 `fighting_style` 特性的角色上仍不可选（类别规则拦住）。
10. 全量回归 + ruff + mypy。

## 6. 与 FD2b 的分工

| 问题 | 归属 |
|---|---|
| 这条专长是哪个来源给的 | FD2b（`feat_provenance`，派生） |
| 重复取得是否允许 | FD2b（`acquire` 的 `repeatable` 判定） |
| 这个来源允不允许给这一条 | **FD6b**（`FeatGrantRule`） |
| 索引由谁维护 | **FD6b**（删掉最后一个手工 append，只留派生） |
| 槽位关系存在哪 | **FD6b**（删 `requires: feature`，只留 `choice.category`） |

## 7. 执行记录（2026-11-29）

### 7.1 落点

| 层 | 文件 |
|---|---|
| 规则 | `features/feat_provenance.py`：`FeatGrantRule` + `rule_from_species/feature/advancement`；`acquire` 的 `rule`/`definitions`；`refresh_feat_refs` |
| 修复路径 | `progression/choices.py`：删 `feat_refs.append`，改为 `_check_acquisition` + `refresh_feat_refs` |
| 升级路径 | `progression/advancement.py`：删两处 append（含伪专长那条），改为 `refresh_feat_refs` |
| 内容 | 四条战斗风格删 `requires: [feature: fighting_style]` |
| 测试 | 新建 `test_dnd2024_feat_acquisition.py`（6 条）；`feat_requirements` 两条改写 |

### 7.2 独立审核（1 阻塞 / 4 应修 / 5 可选）

| # | 发现 | 处理 |
|---|---|---|
| B1 | 删掉 append 后修复路径**没有任何一处重算** `feat_refs`：history 记了 grappler、存档索引里没有，下一次选同一条不会被 `already_owned` 拦住 | 新增 `refresh_feat_refs`：从 `feat_provenance` 重算，在两条写入路径收尾时调用。这不是"恢复 append"，是"写来源、再刷新索引" |
| A1 | `advancement.py:1052-1054` 仍在手工 append，而且会把伪专长写进 `feat_refs` | 一并删除，改为刷新。伪专长由 `feat_provenance` 排除，不再可能混进索引 |
| A2 | 数量校验排在重复判定之前，同来源给两次时报"数量不符"而不是"已经给过" | 数量校验移到重复判定之后 |
| A3 | §5-8（索引一致）只有合成 sheet 的用例 | 补一条走真实修复入口的用例：4 级修复 grappler 后 `feat_refs` 含它，且与 `owned_feat_refs` 逐项相等 |
| A4 | §2.5 称"War Caster 用 feature kind"，但删后内容层已无任何 `feature` 前置 | 改为"该 kind 仍被支持，当前无消费者，PHB 批次会重新出现" |

可选里采纳：任务书 §2.4 与实现对齐（升级路径只刷新，不做第二份预检）；`rule_from_species` 的 `count: 0` 语义待 FD6c；槽身份不进数量聚合（当前无多槽同源场景）。

### 7.3 验证

- `tests/rulesets` 全量、`tests/architecture`、全量 `tests/` 见 PR 正文。
