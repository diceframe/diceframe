# S0-MM10B：存档动作的结果行携带条件

> 任务书。2026-12-02。基线：`main`（#989/#990/#992/#1007 已合；#1010 在评审）。

## 1. 问题

`Constrictor Snake` / `Giant Constrictor Snake` 的 Constrict 是标准形状：

```
Strength Saving Throw: DC 12, one Medium or smaller creature the snake can see
within 5 feet. Failure: 7 (3d4) Bludgeoning damage, and the target has the
Grappled condition (escape DC 12).
```

引擎收下了伤害，**丢掉了后半句**——所以两只都记作 `Constrict (rider)` 缺口。

## 2. 事实（三处，都是探针确认的）

1. **引擎早就能收这种行。** `save_action` 的 `on_fail` 允许两行，一行伤害、一行效果项：
   ```python
   on_fail = [{"damage": [...]}, {"condition": "grappled", "escape_dc": 12}]
   ```
   我写探针跑 `validate_save_action`，通过。`_apply_effect_items` 是唯一应用点，
   `escape_dc` 会被 `escape` 意图兑现。

2. **导入器已经有了写这行的出口，只是喂不进去。** `parse_save_action` 会调
   `_save_action_condition_rows`，后者委托 `parse_riders`；而 `parse_riders` 的
   `_RIDER_ON_HIT_RE` 在 "condition" 之后只允许 `until …` 或句末，**不允许
   `(escape DC 12)`**，于是整条 rider 匹配失败、条件行是空的。

3. **动作级体型门不存在。** `one Medium or smaller creature` 这个前提没有字段可写：
   `max_target_size` 只存在于结果行，探针确认动作级会被拒。没有它，Huge 生物也能被
   蛇缠住——这不是"少读一句"，是读错。

## 3. 契约

- 结果行不变（`condition` / `escape_dc` 已在 `SAVE_ACTION_ROW_FIELDS` 里）。
- `save_action` 新增可选字段 `max_target_size`（闭集：`tiny|small|medium|large|huge|gargantuan`），
  语义是"这个动作只能选体型不超过它的目标"，与结果行里同名字段的含义一致，
  但作用在**目标选择**上。

## 4. 校验

- 契约层：`max_target_size` 必须是闭集值；
- 意图层：目标体型大于声明值时拒绝，文案说清是"目标太大"，不是"目标不存在"；
- 目标体型未知（旧数据没有 `size`）：**fail closed**，按拒绝处理——宁可这条动作暂时
  不能对未知体型的怪使用，也不要静默放过。

## 5. 导入器

- `_RIDER_ON_HIT_RE` 允许 `(escape DC N)` 后缀，并把 `escape` 传进 rider；
- `one <size> or smaller creature` → 动作级 `max_target_size`；
- 仍然整条拒绝的形状（**本片不碰**）：
  - `First Failure` / `Second Failure` / `Subsequent Failures`（分档失败）——
    Cockatrice 的 Petrifying Bite、Death Dog 的 Bite 都属于这一类；
  - `repeats the save`（每回合再豁免）；
  - 目标类型谓词（`isn't an Undead or elf`、`is a Humanoid`）——Ghoul 与五只兽化人；
  - 依附（Stirge、Animated Rug of Smothering）；
  - 位移前提（Allosaurus、Warhorse Skeleton）。

## 6. 验收

- 一只 `Constrict` 落地：失败吃伤害**并且**拿到 `grappled`，带 `escape_dc`；
- 同一批次里 `escape` 意图能把它挣脱（走既有路径，不新写）；
- 目标体型超过声明 → 拒绝；体型未知 → 拒绝；
- 一维与网格各一条（网格是另一套位置结构，存档动作不受它影响，但要把这件事断言出来）；
- 导入器：Constrict 正例（两行 + 体型门）、五种拒绝形状的反例各一条；
- 目录：两只 constrictor 变完整。

## 7. 为什么收益只有 2 只

全库有 22 条动作是"豁免失败 → 伤害 + 条件"的形状，但 **CR ≤ 5 的目录里只有这两只**；
其余是成年/远古龙与魔鬼（CR 11+），属于后续扩 CR 的范围。这一片的价值在于把**结果行
的另一半**接通：引擎支持、契约允许、导入器却从不产出——和 MM10A 同一类"接线"工作。

## 8. 不做

- 分档失败、重复豁免、依附、类型谓词：各自需要新的状态或谓词，见 §5 清单。
- 攻击附带效果（rider）携带 `save_repeat`：目录内唯二的候选（Cockatrice / Death Dog）
  都是分档失败，等的不是这个字段。
