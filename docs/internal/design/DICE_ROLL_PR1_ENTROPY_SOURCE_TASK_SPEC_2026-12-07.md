# PR-1 分任务书：掷骰熵源收敛（无行为变化）

- 日期：2026-12-07
- 父任务书：`DICE_ROLL_SOVEREIGNTY_TASK_SPEC_2026-12-07.md` §8 PR-1
- 分支：`fix/dnd2024-dice-entropy-source`
- 基座：`origin/main` @ `680737a51`（#1047 之后；rebase 前是 `d204bba83`）
- 目标：**消灭"模块内自建随机源"这一模式，建立唯一的服务端熵入口，并为可注入留出参数**。
  本 PR **不改变任何掷骰结果的分布**，不引入玩家熵。

> 本文件在实施后经过一次独立审核并修订：初版只盯着 `SystemRandom`，漏了
> `random.randint`（§2.3）；行号、测试数量、ruff 规则的说法也有错。修订处
> 标注了「审核修订」，避免下一个人照着旧版去找代码。

---

## 1. 范围锁定

### 1.1 做什么

1. `src/engine/dice_rng.py` 新增 `server_rng()`——服务端熵的唯一默认入口。
2. `add_player_to_active_combat` 增加关键字参数 `rng=None`，默认取 `server_rng()`。
3. `recharge_for_rest` 增加关键字参数 `rng=None`，默认取 `server_rng()`；
   随机源从"每件物品各建一个"改为"整次休息共用一个"。
4. `resolve_ability_check` 的无注入分支从进程级 `random.randint` 改为 `server_rng()`
   （**审核修订**：初版遗漏，见 §2.3）。
5. 迁移 3 条既有测试的打桩点：它们原来 monkeypatch 的是 `charges_module.SystemRandom`，
   符号被搬走后会 `AttributeError`（见 §4.6）。
6. 10 条行为测试 + 1 条架构守卫（AST）。

### 1.2 不做什么

| 不做 | 理由 |
|---|---|
| 引入 `CommittedRng` / 玩家手势熵 | 那是 PR-2 |
| 改 `on_player_join` 的签名 | 它是 `RulesetRuntimeHooks` 通用协议（`contracts.py:323`），加必填参数会污染 generic 层；见 §2.1 |
| 改 `resting/engine.py::_recharge_items` | 它调用 `recharge_for_rest` 时不传 rng，走默认即可；再往上追需要改 rest 服务入口，属 R1/R2 范围 |
| 给事件加 `entropy_source` 字段 | 那是 PR-2 的数据契约 |
| 改 `dice_rng.roll` / `roll_die` 的签名 | 它们是 public API，调用方自己控制熵 |
| 改 `director/wilderness_encounter.py` 的 `random.Random()` | 它抽的是遭遇候选，不是骰值，且需要可播种源做确定性测试；在架构守卫里列为显式例外 |

---

## 2. 与父任务书的偏差

父任务书 §8 写的是"改为走注入 rng"。**核查后该表述不成立**，本 PR 采用"可选注入 + 统一默认入口"。

### 2.1 `add_player_to_active_combat` 拿不到 rng

```
src/rulesets/contracts.py:323            def on_player_join(self, instance, user_id) -> None: ...
src/rulesets/dnd2024/runtime.py:1322     def on_player_join(self, instance, user_id) -> None
src/webui/services/characters.py:1900    runtime.on_player_join(inst, uid)
```

`characters.py` 这一层没有 rng，且 `on_player_join` 是跨规则集协议签名。
把 `rng` 加成必填参数会同时改动 3 个文件并污染 generic contract。

**因此**：`add_player_to_active_combat` 加**可选** `rng`，`on_player_join` 签名不动、不传，
行为与今天一致（`SystemRandom`），但接口上已经可以注入。PR-2 若要给"中途加入"接玩家熵，
再单独决定是否扩展 hook 协议——那需要 ADR，不该夹在 PR-1 里。

### 2.2 `recharge_for_rest` 同理

```
src/rulesets/dnd2024/items/charges.py:277    def recharge_for_rest(canonical, bundle, held_refs, rest)
src/rulesets/dnd2024/resting/engine.py:707   return recharge_for_rest(character, self.bundle, held_refs, rest)
```

`_recharge_items` 及其上层（rest 服务）没有 rng。本 PR 只给 `recharge_for_rest`
加可选参数，调用方不传，行为不变。

### 2.3 初版漏了 `resolve_ability_check`（审核修订）

```
src/rulesets/dnd2024/runtime.py:1235
    die = int(rng.randint(1, 20)) if rng is not None else random.randint(1, 20)
```

这是**玩家技能/属性检定**的 d20（GAP-4 GM 点名检定）。它已经是"可选注入"的正确形态，
但无注入分支走的是**进程级 `random.randint`**（全局 MT 实例），不是统一入口。
生产路径 `webui/rule_loading.py:107` 调用时不传 rng，所以每一颗技能检定骰都从这里出。

初版只 `grep SystemRandom`，因此漏掉了它——这正是"字符串匹配不能代替语法检查"的实例。
本 PR 一并收敛，并新增两条测试与一条 AST 守卫。

### 2.4 为什么仍然值得单独立 PR

收敛前后，`src/rulesets/dnd2024/` 内对 `random` 的直接调用共四处，只有一处不是骰：

| 位置（基座 `680737a51`） | 是什么 | 处理 |
|---|---|---|
| `combat/engine.py:646` | 中途加入战斗的先攻 d20 | 收敛到 `server_rng()` + 可选注入 |
| `items/charges.py:294` | 长休回充的骰量 | 同上；随机源由逐件改为整次休息一个 |
| `runtime.py:1235` | 技能/属性检定 d20 | 收敛到 `server_rng()` |
| `director/wilderness_encounter.py:107`、`wilderness_turn.py:70` | 遭遇候选抽样 | 非骰，列为架构守卫的显式例外 |

这三处骰子路径存在一天，"所有骰子都走可替换入口"这句话就是假的；PR-2 接入玩家熵时，
必然有人漏掉一处，然后出现"我掷的骰受控、先攻/技能检定不受控"。

### 2.5 本地全绿不等于守卫通过（CI 才发现的）

本分支原先基于 `d204bba83`。`#1047` 之后 main 前进到 `680737a51`，新增了
`director/wilderness_turn.py:70` 的 `random.Random()`。GitHub 对 PR 跑的是
**head 与最新 main 的合并结果**，所以架构守卫在 CI 上红了，而本地全量 13272 条全绿。

这不是守卫的缺陷，是分工：本地基座落后时，本地绿只证明"旧 main 上没有违规"。
rebase 后本地复现了同一条失败（`{'director/wilderness_turn.py': [(70, 'random.Random()')]}`），
确认能抓住，才把它补进例外。

---

## 3. 定点事实（基座实测）

| 位置 | 内容 |
|---|---|
| `src/engine/dice_rng.py:60` | `roll_die`，直接用模块级 `random.randint` |
| `src/engine/dice_rng.py:127` | `roll(formula)`，无 rng 参数 |
| `src/rulesets/dnd2024/combat/engine.py:646` | `SystemRandom().randint(1, 20)`（中途加入先攻） |
| `src/rulesets/dnd2024/items/charges.py:294` | `source = ...`（长休回充骰量，原为循环体内 `SystemRandom()`） |
| `src/rulesets/dnd2024/runtime.py:1235` | `server_rng().randint(1, 20)`（技能检定，无注入时） |
| `src/rulesets/dnd2024/director/wilderness_encounter.py:107` | `random.Random()`（遭遇候选，非骰，例外） |
| `src/rulesets/dnd2024/director/wilderness_turn.py:70` | `random.Random()`（同上，#1047 引入） |
| `tests/rulesets/dnd2024_monk_common.py:23` | `SequenceRng`，确定性 `randint` 测试源 |

全仓 `rng` 只被用到 `randint` 一个方法，`roll_die` 那 2 处是模块函数不是对象方法。
所以"可注入"的接口面就是 `randint(a, b) -> int`。

---

## 4. 精确改动

### 4.1 `src/engine/dice_rng.py`

新增（在 `roll_die` 之前）：

```python
def server_rng() -> random.Random:
    """服务端熵源的唯一默认入口。

    掷骰的熵只应来自两处：调用方显式注入的 rng，或本函数。
    规则代码里不要直接构造 ``SystemRandom()``——那会让"这个骰子从哪来"
    散落在各处，后续接入玩家熵时必然漏掉一处，留下"一部分骰受控、
    一部分不受控"的裂缝。
    """
    return random.SystemRandom()
```

### 4.2 `combat/engine.py`

```python
def add_player_to_active_combat(
    self, instance: Any, user_id: str, *, rng: Any | None = None,
) -> dict[str, Any]:
    ...
    roll = int((rng if rng is not None else server_rng()).randint(1, 20))
```

**必须用 `is not None`，不能用 `rng or server_rng()`。** `or` 会误伤任何 falsy 的
自定义 rng（例如实现了 `__bool__` 的包装类），这类静默降级在测试里看不出来——
本 PR 有一条专门测它的用例。

`int(...)` 与全仓 `int(rng.randint(...))` 保持一致：`rng` 是 `Any`，不收敛类型会让
下游拿到非 int。

### 4.3 `items/charges.py`

```python
def recharge_for_rest(
    canonical: dict[str, Any], bundle: Any, held_refs: Iterable[str], rest: str,
    *, rng: Any | None = None,
) -> list[dict[str, Any]]:
    ...
    if rest not in {"short", "long"}:
        raise ChargesError("rest must be short or long")
    source = rng if rng is not None else server_rng()
```

循环体内：

```python
rolls = [source.randint(1, sides) for _ in range(count)]
```

原来 `rng = SystemRandom()` 在**每个 item 的循环体内**构造。改为循环外一次：
`SystemRandom` 无内部状态（`randint` → `getrandbits` → `os.urandom`），共用与逐件新建
分布等价；但循环内反复构造会让"注入"变成"每件各注入一次"的误解，也让 PR-2
没法把一整次休息的熵串成一条流。

### 4.4 `runtime.py`

```python
die = int(rng.randint(1, 20)) if rng is not None else server_rng().randint(1, 20)
```

同时删除文件顶部的 `import random`（该文件仅此一处使用）。

### 4.5 不改的部分

- `dice_rng.roll` / `roll_die` / `parse_dice_expression` 完全不动。
- `manual_rolls.py` 不动（它是 GM 工具，语义是补规则空洞，不是玩家掷骰）。
- `ruleset_gameplay.py` / `hosted_combat.py` / `round_processor.py` 的注入点不动。
- 任何事件字段、存档形状不动。

### 4.6 既有测试的打桩点迁移（审核后补）

`tests/rulesets/test_dnd2024_item_activation.py` 有 3 处：

```python
monkeypatch.setattr(charges_module, "SystemRandom", lambda: FixedRandom())
```

它们打的是"模块里那个类"，符号被搬走后直接 `AttributeError`。改为：

```python
monkeypatch.setattr(charges_module, "server_rng", lambda: FixedRandom())
```

**只改打桩目标，不改任何断言。** 三条用例的意图（长休回充、短休不回充、骰量回充）完全不变。

这个打桩其实比原来更强：原来钉的是实现细节（"这个模块里有个 SystemRandom"），
现在钉的是契约（"默认熵从这里来"）。全量回归第一次跑出这 3 条红，正是"改实现必须
同步改打桩点"的实证——也让 §5.1 的 E-07~E-10 与它们形成了两层覆盖。

全仓 `grep "setattr.*SystemRandom"` 已确认没有第四处。

---

## 5. 测试矩阵

### 5.1 行为测试：`tests/rulesets/test_dnd2024_dice_entropy_source.py`（10 条）

| 编号 | 断言 |
|---|---|
| E-01 | `server_rng()` 返回 `random.SystemRandom`（不是 `Random`），值域正确 |
| E-02 | 注入源决定中途加入的先攻骰；同时把 `server_rng` 打桩成"被调即 fail" |
| E-03 | falsy 的注入源不被 `or` 吞掉 |
| E-04 | 未注入时先攻骰走 `server_rng`（spy 计数 == 1） |
| E-05 | 技能检定用注入源；`server_rng` 打桩为 fail |
| E-06 | 技能检定未注入时走 `server_rng`（初版漏掉的路径） |
| E-07 | 回充骰量用注入源；`server_rng` 打桩为 fail |
| E-08 | 回充的 falsy 注入源不被吞掉 |
| E-09 | 回充未注入时走 `server_rng` |
| E-10 | 一次休息里两件物品**共用同一个** source（`calls == 2`） |

**每条注入测试都断言 `calls`，不只断言骰面。** 骰面会碰巧相等：d20 是 1/20，
d4 是 1/4。初版 E-04 只用 `SequenceRng([2])` 断言 `rolls == [2]`，把实现改成
"完全忽略注入参数"后仍然全绿——审核用一次注释注入证明了这一点，随后改成计数断言。
这是本 PR 唯一一次"测试假绿"的实证。

**不复用 `SequenceRng`**：它 `pop` 到空后返回 `minimum`，无法区分"被调用几次"，
也测不出 falsy。因此新增 `_SpyRng`（计数）与 `_FalsyRng`（`__bool__` 为 False）。

### 5.2 架构守卫：`tests/architecture/test_dice_entropy_sources.py`（1 条）

用 **AST** 而不是字符串匹配，因为初版的字符串扫描有两个真实缺陷：

- **漏报**：只匹配 `SystemRandom`，`random.randint` 完全看不见（§2.3 就是这么漏的）；
- **误报**：`dice_rng.server_rng` 的 docstring 里写着"不要构造 SystemRandom()"，
  一旦这段说明被复制进 dnd2024 就会红。

守卫检查 `ImportFrom(module="random", name="SystemRandom")` 与
`Call(Attribute(Name("random"), 方法名))`，方法名集合为
`randint/randrange/randbytes/getrandbits/choice/choices/sample/shuffle/Random`。

例外：`NON_DICE_MODULES = {"director/wilderness_encounter.py", "director/wilderness_turn.py"}`，
注释说明这两个是 director 的遭遇抽样族——滚一行表格、抽候选，不掷 d20，且需要可播种源
做确定性测试。名单只减不增。

**这个例外名单是 CI 逼出来的（审核后补）**：本分支基于 `d204bba83`，而 `#1047` 之后 main
前进到 `680737a51` 并新增了 `director/wilderness_turn.py:70` 的 `random.Random()`。
GitHub 对 PR 跑的是 head 与最新 main 的合并结果，于是守卫在 CI 上先红了一次，
本地却全绿——**本地基座落后 main 时，本地全绿不构成"守卫通过"的证据**。
rebase 后本地复现了同一条失败，才补进例外。

**已知盲区**：`__import__("random")`、`getattr(random, "randint")` 这类动态反射不覆盖。
写进 docstring 而不是假装没有——实测 `__import__` 确实能绕过。

---

## 6. 门禁

```
ruff check src/
mypy
pytest tests/rulesets/test_dnd2024_dice_entropy_source.py tests/architecture/test_dice_entropy_sources.py
pytest tests/rulesets/test_dnd2024_combat.py tests/rulesets/test_dnd2024_combat_start_features.py
pytest tests/rulesets/test_dnd2024_item_review_remediation.py tests/test_manual_rolls.py
pytest tests/rulesets/test_dnd2024_item_activation.py tests/rulesets/test_dnd2024_rest_decision.py
```

`test_dnd2024_item_activation.py` 是第一次全量回归里唯一红的新增项（3 条），
原因是 §4.6 的打桩点，不是行为变化。定向重跑 35 条全绿。

**关于 ruff 与 mypy 的实际覆盖（审核修订）**：

- `pyproject.toml` 的 `[tool.ruff.lint] select = ["E9", "F63", "F7", "F82"]` **不含 F401**。
  所以"删 import 后 ruff 会抓"这句话不成立——本 PR 的残留引用检查靠架构守卫和人工 `grep`。
- 三个改动文件**都不在** `[tool.mypy] files` 白名单里，CI 的 mypy 对它们是空跑。
  本 PR 额外手动跑了 `mypy src/engine/dice_rng.py src/rulesets/dnd2024/items/charges.py`，
  结果 `Success: no issues found`。

---

## 7. 验收判据

1. `tests/architecture/test_dice_entropy_sources.py` 绿（新增任何模块级随机源即红）。
2. 调用方不传 rng 时，行为与基座逐字段一致（既有 138 条测试全绿，未改任何断言）。
3. 传入 `_SpyRng` 时，`calls` 恰为 1（或 2，两条物品各一次），骰面由它决定。
4. 无新增事件字段、无存档形状变化、无 locale 文案变化。

---

## 8. 已知风险

| 风险 | 处置 |
|---|---|
| 架构守卫的 `NON_DICE_MODULES` 变成新的杂物间 | 注释写明"只减不增"，且每条要说明为什么不是骰 |
| 本地基座落后 main 时，本地全量绿不代表守卫通过 | 已在 CI 上实测发生过一次（§2.5）；rebase 后必须重跑架构守卫 |
| `__import__` / `getattr` 能绕过守卫 | docstring 明示盲区，靠 review；不假装完备 |
| `recharge_for_rest` 循环内改循环外被误读为行为变化 | commit body 写明 `SystemRandom` 无状态 |
| `server_rng()` 在无注入时每次构造一个 `SystemRandom` | 构造极轻（无状态），不做缓存——缓存反而会让"每次掷骰用同一对象"成为假设 |
| 测试直接 import 其它测试文件的私有 helper | 项目已有先例（`from test_dnd2024_survivor import _instance, _sheet`） |
