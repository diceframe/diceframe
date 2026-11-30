# FD6c 任务书（修订）：清掉两处"没有读者的所有权副本"

- 日期：2026-11-27（原版）；**2026-11-29 重写并启动**
- 状态：进行中
- 上游依据：FD6b（`FeatGrantRule` 与 `rule_from_species`）、FD3（专长池按 kind 枚举）
- 前置：FD6b（#915）、FD3（#913）。原版写的"必须先有 `acquire_many` 与 `feat_grants`"**已过时**：
  FD6b 重写后没有 `feat_grants`，规则在 `features/feat_provenance.py` 的 `acquire(rule=...)`
- 边界：不动其它"有 id 无定义"的授予点（`eldritch_invocations` / `divine_order` /
  `weapon_mastery`）；不建模 `ability_score_improvement` / `epic_boon` / `subclass_feature`
  三个哨兵 id

## 1. 现状（2026-11-29 复核）

### 1.1 `features.class_feature_grants` 只写不读

`progression/advancement.py:1063`：

```python
grants = features.setdefault("class_feature_grants", [])
if not grants:
    ... level-1 snapshot
grants.extend(... target_level ...)
```

`grep -rn "class_feature_grants" src/ frontend-v2/src` 只有这一处写入，**零读者**。它想回答
"角色拥有哪些特性"，而这个问题由 `resolver._granted_feature_keys`（职业表 + 等级 + 子职的纯函数）
回答，141 处消费者走重算。

### 1.2 人类种族的 `allowed_refs` 手抄了 origin 专长全集

`species/human.json`：

```json
"feat_choice": {"count": 1, "allowed_refs": ["feat:alert", "feat:magic_initiate_cleric",
  "feat:magic_initiate_druid", "feat:magic_initiate_wizard", "feat:savage_attacker",
  "feat:skilled"]}
```

**六条与 origin 池并不相同：池里是 7 条，漏掉的是 `feat:lucky`**（`content/feats/lucky.json`
目前是 unverified 桩，`lucky_points` 没有派生）。这条不是理论风险——手抄列表已经漏了一条，
而漏掉的表现是"玩家选不到"，不会报错。改成 `category: "origin"` 之后，人类会看到 7 条，
`lucky` 重新可选；它的桩状态由 `automation_level: unverified` 表达，不是池的问题。

## 2. 契约

### 2.1 删除 `class_feature_grants`

- 删 `advancement.py` 的写入；
- 旧档里已有的该字段在读入时丢弃（它是派生值，删掉不丢信息）；再写出的存档不含它；
- **它是存档字段**：按 `feat_refs` 的先例，写进 PR 正文的"外部契约变化"一节。

### 2.2 `feat_choice` 支持 `category`

| 字段组合 | 含义 |
|---|---|
| `allowed_refs` 非空、`category` 空 | 显式白名单（现状） |
| `allowed_refs` 空、`category` 非空 | 该 category 的全部专长 |
| 两者都空 | **加载期拒绝**（等于"任意专长"） |
| 两者都非空 | 加载期拒绝（两个来源会分叉） |

三处读法：

| 位置 | 现在 | 改为 |
|---|---|---|
| `feat_provenance.rule_from_species` | 只读 `count` + `allowed_refs` | 读 `category`，满足组合表 |
| `character/builder._validate_choice_refs` | 只读 `allowed_refs` | `kind == "feat"` 且给了 category 时，按池里的 category 展开 |
| `species/human.json` | 六条 `allowed_refs` | `{"count": 1, "category": "origin"}` |

（原版写的落点是 `character/validation.py`；实际校验函数在 `character/builder.py`，
`validation.py` 只是调用方。）

## 3. 实现落点

1. `src/rulesets/dnd2024/progression/advancement.py`：删 `class_feature_grants` 的写入
2. `src/rulesets/dnd2024/features/feat_provenance.py`：`rule_from_species` 读 category
3. `src/rulesets/dnd2024/character/builder.py`：`_validate_choice_refs` 支持 feat category
4. `templates/rulesets/dnd2024_srd/content/species/human.json`
5. `tests/rulesets/test_dnd2024_feat_acquisition.py`（category 规则）+ 新建或补一条人类选择的用例

## 4. 非目标与停止条件

**非目标**：其它授予点的 id 建模；三个哨兵 id；`feat_refs` 形状；FD6b 已定的规则。

**停止条件**：

- 发现 `class_feature_grants` 有任何读者（含脚本、导出格式、前端）→ 停止，改为"给它一个读者"；
- `feat_choice` 的 category 需要改变 `species_feat_refs` 的元素形状 → 停止；
- 需要为旧档报错 → 停止（旧字段只能丢弃，不能判损坏）。

## 5. 验收矩阵

1. `grep -rn "class_feature_grants" src/ frontend-v2/src` 为 0。
2. 旧档含 `class_feature_grants`：读入不报错、再写出不含该字段。
3. 人类选 `feat:alert` 通过；选 `feat:archery`（非 origin）被拒。
4. 夹具新增一条 `category: "origin"` 的专长后，人类的选择池自动包含它（不改代码）。
5. `feat_choice` 同时声明 `allowed_refs` 与 `category` → 加载期拒绝。
6. 全量回归 + ruff + mypy。


## 6. 审核（2026-11-29）

| # | 发现 | 处理 |
|---|---|---|
| B1 | 建卡的**选项池**仍按 `allowed_refs` 过滤（`builder.py` 的 `species_feats`），人类改 category 后池为空，`d20_skills` 41 条与 `simple_grants`/`unarmed_strike` 17 条因 `species feat requires exactly 1 different choices` 失败 | 池与校验改读同一份展开结果，在 `return {` 之前算一次 |
| B2 | `test_dnd2024_progression.py:114` 仍读 `class_feature_grants` | 改为只用 resolver 断言（下一行本来就有） |
| 应修 | §1.2 "六条与 origin 池逐项相同"不成立：池是 7 条，漏的是 `lucky` | 已订正；这正是手抄列表会漏的实例 |
| 应修 | both-empty 的拒绝没有测试 | 补一条 |
| 可选 | §5-2（旧档字段丢弃）、§5-4（新建卡路径自动可选）缺用例 | §5-4 的 builder 路径由 B1 的修复覆盖（池按 category 展开）；§5-2 由审核实测确认行为正确，暂不补用例 |
