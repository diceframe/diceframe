# P4 任务书：法术授予通用化（列表 / 属性 / 免费次数 / 替换）

- 日期：2026-11-29
- 状态：开工
- 上游依据：`FEAT_TRACK_PLAN_2026-11-26.md` §3 的 P4；`FEAT_DOMAIN_SURVEY_2026-11-26.md` F5
- 前置：FD1（声明模型 v2，已合）
- 边界：不改施法结算本身；不改存档 schema 版本；不动三书的法术数据

## 1. 现状（2026-11-29 逐点核实）

### 1.1 一条专长有专用的存储与读取链

Magic Initiate 的答案落在 `spellcasting.magic_initiate`，一项一条：

```json
{"feat_ref": "feat:magic_initiate_wizard", "spell_list": "wizard",
 "spellcasting_ability": "int", "cantrip_ids": [...], "level_1_spell_id": "shield",
 "free_cast_used": false, "source_ref": "srd-5.2.1:p87:magic-initiate"}
```

- 生成：`character/derivation.py:979-997`（读 `definition.parameters["spell_list"]` 与 `feat_choice_answers`）；
- 消费：`spells/feat_spells.py:24`（`feat_spell_grants` 产出可施放项，1 环那条带 `free_cast_available`）；
- 免费施放：`spells/casting.py:187` 发 `dnd2024.feat_spell.free_cast_spent`，`spend_feat_free_cast` 落账；长休由 `restore_feat_free_casts` 恢复。

这条链**只有 Magic Initiate 在用**：模块文档写的就是 "origin feats (Magic Initiate)"。

### 1.2 选项是手抄的

`content/feats/magic_initiate_wizard.json` 的 `choice_specs` 里：

- `cantrips`：15 个 `option_ids`；
- `level_1_spell`：30 个 `option_ids`；
- `spellcasting_ability`：硬编码 `["int", "wis", "cha"]`。

而法术目录里每条法术已经带 `class_refs`（如 `acid_splash` → `["class:sorcerer", "class:wizard"]`）。手抄列表与目录是同一份事实的两次写入：

- 目录新增一条 wizard 0 环法术 → 这里不会出现，**且没有任何校验会报**；
- 手抄列表里有、目录里没有 → 建卡时选得到、施放时才炸。

### 1.3 四个概念散在四处

| 概念 | 现在在哪 |
|---|---|
| 列表 | `parameters.spell_list`（只被 derivation 读一次） |
| 属性 | `choice_specs.spellcasting_ability`（硬编码三个） |
| 免费次数 | 隐式：`feat_spells.py` 对"1 环那一条"无条件写 `free_cast_available` |
| 替换 | **不存在**。`choice_specs` 只有正向选择，没有"升级时换一个" |

第三方的法术授予专长（三书的 Fey-Touched、Shadow-Touched 一类）要进来，这四样都得各改一处。

## 2. 契约

### 2.1 参数键（专长声明侧）

```json
"parameters": {
  "spell_list": "wizard",
  "spell_grant_cantrips": 2,
  "spell_grant_level_1": 1,
  "spell_grant_free_cast": 1,
  "spellcasting_ability_choice": ["int", "wis", "cha"],
  "spell_grant_replacement": "level_up"
}
```

| 键 | 含义 | 缺省 |
|---|---|---|
| `spell_list` | 选项来源：目录里 `class_refs` 含 `class:<list>` 的法术 | 必填 |
| `spell_grant_cantrips` | 戏法数量 | 0 |
| `spell_grant_level_1` | 1 环数量 | 0 |
| `spell_grant_free_cast` | 每长休免费施放次数，**上限 1**（消费端是"一次免费"的布尔） | 0（不产生免费面） |
| ~~`spellcasting_ability_choice`~~ | **不实现**：属性候选是规则集自己的数据（int/wis/cha 三个 id），留在 `choice_specs` 的 `spellcasting_ability` 槽里；把它做成参数会让 `games` 域看见 D&D 的属性表 | — |
| `spell_grant_replacement` | `"level_up"` = 每次升级可替换一个戏法；空 = 不可替换 | 空 |

所有键进 FD1 的参数注册表，**每个键必须有读者**（FD1 的门禁）。没有读者的键在加载期被拒。

### 2.2 选项从目录派生

`builder` 生成 `choice_specs` 的候选时，若声明了 `spell_list`：

- 戏法候选 = 目录里 `level == 0` 且 `class_refs` 含该 list 的法术，按 `id` 排序；
- 1 环候选 = `level == 1` 的同类；
- 两条都**不再读 `option_ids`**；若数据里同时给了 `option_ids` 与 `spell_list`，加载期拒绝（两个来源会分叉）。

### 2.3 免费次数由声明决定

`feat_spell_grants` 的 `free_cast_available` 从"这条是 1 环"改为"声明的 `spell_grant_free_cast` > 0 且该条属于被授予的 1 环"。`spend_feat_free_cast` 按 `feat_ref` 记账（现状不变），次数上限来自声明。

### 2.4 替换

`spell_grant_replacement: "level_up"` 时，升级流程在一个新的 `spell_grant_replacement` 选择里接受"换掉一个戏法、换上一个新的"：

- 目标必须是同 list、同环级的戏法；
- 替换写回 `spellcasting.magic_initiate[].cantrip_ids`，不新增条目；
- 非升级时提交 → 拒绝（与专长取得的规则一致）。

## 3. 实现落点

1. `src/rulesets/dnd2024/features/feat_models.py`：`FEAT_PARAMETER_KEYS` 增加四个键（若词表在此）
2. `src/rulesets/dnd2024/features/parameter_registry.py`：登记四个键的 reader 与值域
3. `src/rulesets/dnd2024/character/builder.py`：`choice_specs` 的候选按 `spell_list` 从目录派生
4. `src/rulesets/dnd2024/spells/feat_spells.py`：免费次数读声明
5. `src/rulesets/dnd2024/progression/advancement.py`：替换选择
6. `content/feats/magic_initiate_{cleric,druid,wizard}.json`：改用新键，删 `option_ids`
7. 测试：`tests/rulesets/test_dnd2024_feat_spell_grants.py`（新建）+ `test_dnd2024_character_builder.py` 补一条

## 4. 非目标与停止条件

**非目标**：三书的法术数据；`Magic Initiate` 之外的施法者职业槽（`spell_choice_*` 族不动）；法术结算与反应窗口；存档迁移（`magic_initiate` 字段形状不变）。

**停止条件**：

- 需要改 `spellcasting.magic_initiate` 的元素形状 → 停止（存档字段，须独立评审）；
- 需要在目录里新增"法术列表"这种实体 → 停止（`class_refs` 已够，另立更小的片）；
- 需要为旧档报错 → 停止（旧档的 `cantrip_ids` 只校验合法性，不重写）。

## 5. 验收矩阵

1. 三条 Magic Initiate 的候选数与目录一致（wizard 0 环 15、1 环 30；cleric/druid 各自的数量从目录算）。
2. 夹具里给目录加一条 wizard 0 环法术 → 建卡候选里出现它，**不改任何代码**。
3. 同时声明 `option_ids` 与 `spell_list` → 加载期拒绝。
4. `spell_grant_free_cast: 0` 的专长：1 环法术仍可施放但没有免费面（`free_cast_available` 不存在）。
5. `free_cast: 1`：免费施放一次后再次施放要求法术位，长休后恢复。
6. `spell_grant_replacement: "level_up"` 的专长：升级时可替换一个戏法，替换后 `cantrip_ids` 更新、条目数不变。
7. 非升级路径提交替换 → 拒绝。
8. 全量回归 + ruff + mypy。
