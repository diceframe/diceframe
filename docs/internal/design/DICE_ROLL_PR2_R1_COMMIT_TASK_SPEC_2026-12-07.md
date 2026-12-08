# PR-2 分任务书：R1 承担（玩家熵参与掷骰）

- 日期：2026-12-07
- 父任务书：`DICE_ROLL_SOVEREIGNTY_TASK_SPEC_2026-12-07.md` §8 PR-2
- 分支：`feat/dnd2024-dice-roll-r1`
- 基座：`fix/dnd2024-dice-entropy-source` @ `f17a12508`（PR #1059，未合并，故本 PR 叠在它上面）
- 目标：**玩家的手参与产生骰值，且事后可查**。一次 `HMAC(seed, entropy‖stream)` 派生随机流，
  零额外往返、不挂起、不引入超时。

---

## 1. 范围锁定

### 1.1 做什么

| 交付 | 落点 |
|---|---|
| 承诺式随机流（拒绝采样、counter 单调、`getstate` 可远程传输） | 新增 `src/engine/dice_commit.py` |
| 每 run 一个种子，惰性生成并随存档持久化 | `ruleset_state["dice"]["seed"]` |
| 玩家 intent 用 `CommittedRng`；自动段换**另一个** rng | `hosted_combat` / `ruleset_transactions` / `automation` |
| 带骰事件加 `entropy_source` / `entropy_digest` | 四个 apply 边界 |
| 熵不进收据身份、不进预览种子 | `remote_adapter` / `_preview_seed` |
| 前端手势熵采集与提交 | 新增 `src/lib/gestureEntropy.ts` + `submitRulesetIntent` |

### 1.2 不做什么

| 不做 | 理由 |
|---|---|
| R2 停顿（`roll_request` / `pause_on` / 超时降级） | PR-3/4；本 PR 全程 R1 |
| `pending_decisions` 新 kind、`validation` 闸门白名单、`_PUBLIC_DECISION_FIELDS` | 全部属于 R2 |
| 存档迁移与历史事件回填 | PR-5。本 PR 只做惰性生成；旧档首次掷骰时补 seed |
| 前端骰盘视觉重做、`armed` 态、全桌广播 | PR-4 |
| 逐 actor 的熵隔离（见 §2.2） | 需要引擎级 actor→rng 接缝，另立 ADR |
| `manual_rolls` 合并 | 父任务书 §2.6 已否决 |

---

## 2. 与父任务书的偏差（全部为实测推翻，不是口味）

### 2.1 主路径不是 `ruleset_gameplay.py:542`，是 `hosted_combat`

父任务书 §4.3 写"`ruleset_gameplay.py:542` 附近换成 `CommittedRng`"。实测该行已不存在，
且真正的分叉在这里：

```
src/webui/services/ruleset_gameplay.py:1126
    if dependencies.seat_runtime is not None and isinstance(runtime, HostedIntentChoiceRuntime) ...
src/webui/assembly/game_domain.py:624
    seat_runtime=ai_seat_runtime if deps.has_config_state else None
```

`Dnd2024Runtime` 结构上满足 `HostedIntentChoiceRuntime`（`runtime.py:1297/1308` 有那两个方法），
所以**生产环境的 dnd2024 玩家 intent 走 `hosted_combat.plan_and_commit`**，不走
`ruleset_transactions.execute_intent_transaction`。后者只在没有 seat runtime 时兜底。

结论：两条路都要改。只改一条，另一半玩家的骰仍然是服务端的。

### 2.2 `entropy_source` 描述"流的来源"，**而且这条流只服务它的主人**

父任务书 §3.2 判据 4 要求"敌方骰恒为 `server`"。第一版实现把这条改写成了"按流来源标注"，
并接受"玩家动作内的敌方豁免骰标 `gesture`"——**这是错的，不是偏差**。

玩家放火球，敌人的豁免由 `resolve_intent` 里同一个 `rng` 掷出：

```
src/rulesets/dnd2024/combat/saving_throws.py  _saving_throw_check(...)
    actor_id=敌人，rng=玩家那条流
```

两个后果都不该接受：

1. 审计把敌人的运气记在玩家账上——"每一颗骰都能回答它从哪来"这句在这里是假的；
2. 玩家换一份手势熵就换一条流，而那条流会连带决定敌人能否豁免。他的动作不该有这份因果，
   而且"同一份手印掷出的骰取决于对手做了几次豁免"会让玩家流不再是"他的"。

正确口径：**`entropy_source` 回答"这颗骰该由谁的手掷"，以及"那个人的手在不在"**。三档，
判据只有一处：`dice_identity.rightful_roller(instance, actor_id)`，rng 层与标签层共用。

| 标签 | 含义 | 附带字段 |
|---|---|---|
| `gesture` / `timing` | 该掷的人就是提交者 | `entropy_digest` |
| `deferred` | 该掷的是**另一个能指名的人**，他的手不在这次提交里 | `entropy_owner: player:<uid>` |
| `server` | 没有可指名的人：AI 托管席位、无人类 GM 的纯 NPC | — |

"另一个人"包括队友，也包括人类 GM：

* 你放雷鸣波、队友掷豁免 ⇒ `deferred`，欠队友；
* 你放雷鸣波、哥布林掷豁免 ⇒ 这局有**人类 GM**时欠 GM，没有人类 GM 时才是 `server`；
* 人类 GM 操作哥布林攻击你 ⇒ 攻击骰是 `gesture`（提交的是 GM 本人），你的豁免 `deferred` 欠你。

第一版把这一整类写成 `server`，等于说"没有人该掷它"。多人类桌上这不是措辞问题：
`deferred` 是 R2 停等要用的排队依据，写成 `server` 那条记录就不存在了。

实现分两层，同源同一个判据：

* rng 层：`CommittedRng.for_actor(rightful)` —— 主人的骰留在主人流上，别人的骰走一条
  **从同一个种子派生、与客户端熵无关**的独立流（`HMAC(seed, "others"‖stream)`）。
  不能从 `_key` 派生：`_key` 含客户端熵，那样客户端挑一份熵就连哥布林的豁免一起挑了。
  `dice_identity.dice_for(instance, rng, actor_id)` 是引擎侧入口，不承诺式流原样返回。
* 标签层：`Provenance.owner` + `provenance_fields(...)`，`combat/engine.py` 的
  `player_joined` 也用它（那条路径绕开四个 apply 边界）。没有 `actor_id` 的骰事件
  （`resource.changed` 的伤害）仍算主人的：那是他为自己的动作掷的伤害。

接入点三处：`saving_throws._saving_throw_check`（所有豁免，含区域、驱散、骑乘效果）、
`check_windows._reroll_check` / `_finish_check_window` / `_finish_damage_window`（窗口骰
属于窗口主人，不属于提交决策的人）。自动段的骰**不是**"恒为 `server`"：AI 席位的骰是
`server`，落在人类席位上的骰是 `deferred`——那正是"这一掷本该等他"的记录，也是 R2 的入口。

**这条不是"可以留给后续"的缺口**：R1 的立论是"玩家的骰属于玩家"，不是"玩家参与的每一步
都属于玩家"。前者立不住，整片就没有意义。

### 2.3 `CommittedRng` 必须实现 `getstate()`

父任务书 §4.1 的类只要求 `randint`。但注入点上游有一条 P0 注释：

```
src/webui/services/ruleset_gameplay.py:103-110
    # 可序列化（getstate DTO）：外部 ruleset runtime 的 stdio 适配器必须能
    # 把 rng 传给子进程——SystemRandom 显式不支持 getstate，直接崩溃（P0）
src/rulesets/remote_adapter.py:137
    elif callable(getattr(value, "getstate", None)): result = {"state": value.getstate()}
```

不实现 `getstate`，远程 runtime 的每一次玩家 intent 都会 `RuntimeProbeError`。实现为
`{"v": 1, "key": <hex>, "counter": n}`，并配 `setstate` 保证可续。

### 2.4 熵必须排除在**收据身份**之外

```
src/rulesets/remote_adapter.py:328    receipt_payload={"intent": deepcopy(intent)}
src/rulesets/runtime_probe.py:104-110 ledger 按 request_id 命中，digest 不同则直接 raise
                                      "request_id was reused with a different payload"
```

`request_id` 是 `intent:{scope}:{intent_id}`。熵进 payload 的后果：客户端网络重试会重新采样
一份熵 → 同一个 `request_id` 不同 digest → **异常，而不是幂等重放**。

收据身份回答的是"问了什么"，不是"哪只手按的"。所以 `resolve_intent` 的 receipt payload
必须剔除 `entropy` / `entropy_source`。

### 2.5 熵必须排除在**预览种子**之外

```
src/webui/services/ruleset_gameplay.py:928-943  _preview_seed
```

`_preview_seed` 用 intent 机械字段派生一个确定性种子。若熵参与，预览会随每次手势变化，
覆盖层就成了"再抽一次"；更糟的是若预览与真实派生同源，玩家可以**反复预览直到看见 20 再提交**，
判据 3（熵不能被精确控制）当场失效。`_preview_seed` 的排除集加上 `entropy` / `entropy_source`，
并加一条测试钉死"同一 payload 不同熵 ⇒ 预览批次相同"。

### 2.6 前端采样器放在 `src/lib/`，且不做客户端哈希

原计划的 `src/features/play/dice/useGestureEntropy.ts` 有两个问题，都是写代码时才暴露的：

1. **路径分层倒挂**。接线点在 `src/api/rulesets.ts`，而 `api → features` 是反向依赖，
   现有 lint 规则（`import/no-restricted-paths` 一类）与阅读顺序都不接受。
   采样器本身不依赖任何 Vue 运行时，与 `src/lib/` 下已有的纯工具同类，于是落到
   `src/lib/gestureEntropy.ts`，`api` 与 `features` 都从 `lib` 单向取用。
2. **不需要哈希**。原计划写的是"nonce 16 字节 + 采样点，客户端算 sha256"。
   实际不需要：熵的作用是**因果**（玩家手动过这个数），不是保密；服务端用一份每局生成、
   玩家读不到的 seed 做 HMAC，所以这段字节就算全零，骰子仍不可预测。
   而客户端要做 sha256 就得有 `crypto.subtle`，自建局多数跑在 `http://192.168.x.x`，
   那里没有安全上下文，也就没有 `crypto.subtle`——为了一个不需要的性质，要么手写 sha256，
   要么引一个供应商依赖。改成直接交原始字节（服务端只收 16..64 字节 hex）。
3. **定长 32 字节**：8 字节会话 nonce（`crypto.getRandomValues`）+ 8 个 `(dx, dy, dt)`
   采样点 × 3 字节。定长让"同一段手势"在两次提交里不会因采样点个数不同而长度不同。
   整满 8 个点走 `gesture`，否则 nonce + `performance.now()` 走 `timing`。
4. **类型命名用 camelCase**（`entropySource`），在组装 HTTP body 时才映射成
   `entropy_source`。TS 侧跟着 `entropy_digest` 这类 snake 字段走会把两种风格混进同一个
   接口定义里。
5. **采样即消费**：`sampleGestureEntropy()` 读完轨迹就清空。不清的话，一次提交之后玩家
   不再移动，下一次提交会沿用同一批采样点——那已经不是这一次的手势了。
6. **生命周期必须成对**：`PlayView` 被 `KeepAlive` 保活，组件不会卸载，于是
   `onMounted` 挂上的 `window` 监听在切走之后仍然活着——玩家在别的工作台里点鼠标
   也在采样。所以 `onDeactivated` 摘监听、`onActivated` 换一份干净轨迹再挂回去。
   这件事下沉成 `setGestureTrackingActive(active)`（幂等，进入时清轨迹），
   让"进出一次"可以被单独测，而不是散在组件生命周期的四个钩子里。
7. **前端类型不宣告 `manual_attested`**：它是 R3 的实体骰申报，服务端当前不接受
   这个值（`CLIENT_DICE_SOURCES = {"gesture","timing"}`）。客户端先于服务端宣告一种
   自己读不懂的来源，只会让人以为它已经能用。

---

## 3. 定点事实（基座 `f17a12508` 实测）

| 位置 | 内容 |
|---|---|
| `src/webui/services/ruleset_gameplay.py:67` | `_default_rng`：`random.Random(secrets.randbits(128))` |
| `src/webui/services/ruleset_gameplay.py:110` | `rng_factory` 字段（可注入，测试用） |
| `src/webui/services/ruleset_gameplay.py:928-943` | `_preview_seed`，排除 `intent_id`/`expected_version`/`submitted_by` |
| `src/webui/services/hosted_combat.py:71` | `rng = rng_factory()`：初始 intent 与自动阶梯**共用一个** |
| `src/webui/services/hosted_combat.py:83` | `runtime.resolve_intent(staged, prepared_intent, rng)` |
| `src/webui/services/hosted_combat.py:124` | `advance_automatic_intents_with_choice(..., rng, ...)` |
| `src/webui/services/ruleset_transactions.py:191` | `rng = rng_factory()`（兜底路径） |
| `src/webui/services/ruleset_transactions.py:250/332` | 自动段复用同一个 `rng` ← §1.3 第 3 条的那个点 |
| `src/webui/services/ruleset_transactions.py:263` | `runtime.resolve_intent(staged, prepared, rng)` |
| `src/rulesets/automation.py:123/192` | 自动阶梯唯一的两个 `apply_event_batch` 点 |
| `src/webui/services/sequential_actions.py:304` | 顺序动作的 `apply_event_batch` |
| `src/rulesets/remote_adapter.py:328` | `receipt_payload={"intent": deepcopy(intent)}` |
| `src/rulesets/runtime_probe.py:104-110` | 同 request_id 不同 digest ⇒ raise |
| `src/rulesets/dnd2024/combat/engine.py:220` | 同 `intent_id` 命中 prior batch，`replayed: True` |
| `src/engine/modules/ruleset_runtime.py:82/102/106` | `read_state` / `state`（可变）/ `replace_state` |
| `src/rulesets/dnd2024/runtime.py:220` | `initialize_new_run` 用 `replace_state` 重置 ⇒ seed 必须惰性重建 |
| `src/rulesets/dnd2024/campaign/engine.py:707` | `gameplay_view` 只读 `state["campaign"]` ⇒ seed 不会漏进视图（仍加测试） |
| `src/rulesets/dnd2024/combat/saving_throws.py:347-357` | 检定事件形状：`type/kind/actor_id/rolls/natural/modifier/total/target/success/roll_id` |
| `src/rulesets/dnd2024/combat/area_settlement.py:907-912` | 伤害事件形状：`resource.changed` + `rolls`，**无** `roll_id` |
| `frontend-v2/src/api/rulesets.ts:361` | `submitRulesetIntent`：全前端唯一的 intent 提交入口 |

全仓 `rng` 只用到 `randint` 一个方法（PR-1 已复查），所以 `CommittedRng` 不需要实现别的。

---

## 4. 精确改动

### 4.1 新增 `src/engine/dice_commit.py`

```python
DICE_SOURCE_SERVER = "server"
DICE_SOURCES = frozenset({"gesture", "timing", "server", "manual_attested"})

class CommittedRng:
    """Deterministic stream from (server_seed, player_entropy, stream_id)."""

    def __init__(self, *, seed: bytes, entropy: bytes, stream: str) -> None: ...
    def randint(self, a: int, b: int) -> int: ...
    def getstate(self) -> dict[str, Any]: ...
    def setstate(self, state: dict[str, Any]) -> None: ...
    @property
    def entropy_digest(self) -> str: ...
```

实现要求：

1. **拒绝采样，不取模。** `limit = (1 << 256) - ((1 << 256) % span)`，落在 `[0, limit)` 才接受。
2. **counter 单调、每个随机数消费一块。** 同一 stream 内第 N 个 `randint` 与调用顺序绑定：
   entropy 决定的是"流"而非"单个骰"，引擎在某分支多掷一次会让后续整体平移——确定、可复现，
   是预期行为。
3. **`stream` 只由确定性输入构成**：`f"{run_id}:{intent_id}:{actor_id}"`。构造函数注释写明
   禁止时间戳 / `uuid4()` / `id()`，并说明理由（重放会得到不同结果，审计价值归零）。
4. **`getstate` 返回 JSON 可序列化的 `{"v": 1, "key": hex, "counter": n}`**（§2.3）。
5. `span == 1` 直接返回 `a`，不消费 counter。

同模块的纯函数：

| 函数 | 契约 |
|---|---|
| `parse_intent_entropy(intent)` | → `(bytes \| None, source)`。`entropy` 必须是 16..64 字节的 hex；`entropy_source` 必须在 `{"gesture","timing"}` 内。任一不合法或缺失 ⇒ `(None, "server")`，并 `logger.warning` 一次（不抛） |
| `entropy_digest(entropy)` | `sha256(entropy).hexdigest()`，64 hex。存 digest 不存原值 |
| `intent_stream(instance, intent)` | `f"{run_id}:{intent_id}:{actor_id}"`；`intent_id` 缺失返回 `""`（调用方据此降级 server） |
| `run_seed(instance)` | 读 `ruleset_state["dice"]["seed"]`；缺失/非法则 `secrets.token_hex(32)` 写入并返回 `bytes` |
| `stamp_dice_provenance(batch, source, digest)` | 给 `batch["events"]` 里 `roll_id` 存在或 `rolls` 键存在的事件加两个字段；其它事件不动 |

### 4.2 种子

`run_seed` 写入 `src.engine.modules.ruleset_runtime.state(instance)["dice"]["seed"]`。
调用方只传 **staged** 实例（两条事务路径都先 fork），所以 `transaction.publish` 会把它带进活实例。
`initialize_new_run` 的 `replace_state` 会清掉它，下次掷骰重新生成——这是对的：新 run 新种子。

### 4.3 分流

| 位置 | 改动 |
|---|---|
| `hosted_combat.py:71` | `rng, provenance = intent_rng(staged, prepared_intent, rng_factory)`；阶梯另起 `ladder_rng = rng_factory()` |
| `hosted_combat.py:83` | 初始 intent 用 `rng`；apply 前 `stamp_dice_provenance(batch, provenance)` |
| `hosted_combat.py:124` | 阶梯用 `ladder_rng` |
| `ruleset_transactions.py:191` | 同上换成 `intent_rng` |
| `ruleset_transactions.py:250/332` | 阶梯改 `rng_factory()`，**不再复用玩家 rng** |
| `ruleset_transactions.py:263` | 用 intent rng；apply 前 stamp |
| `sequential_actions.py:304` | apply 前 stamp（顺序动作属于同一份玩家熵） |
| `automation.py:123/192` | 阶梯批次统一 stamp `server`（覆盖敌人回合、AI 席位、Director、resume） |

`intent_rng(instance, intent, fallback)` 的判定：`entropy` 缺失或 `intent_id` 缺失 ⇒
`(fallback(), Provenance("server", None))`。**不给没有 `intent_id` 的意图造流**——
那会让"同一个动作重复两次"得到同一批骰，因为兜底种子只能从载荷派生。

### 4.4 事件溯源

只有三个新字段，不加原值：

| 字段 | 值 |
|---|---|
| `entropy_source` | `"gesture"` / `"timing"` / `"deferred"` / `"server"` |
| `entropy_digest` | 64 hex；`deferred` / `server` 时为 `None` |
| `entropy_owner` | 只在 `deferred` 出现：该掷这颗骰的人（`player:<uid>`） |

stamping 在 **apply 之前**（`apply_event_batch` 会把事件抄进 ledger，之后再改只改到响应副本）。

刻意不做的事：不改 `_PUBLIC_DAMAGE_FIELDS`（`resource.changed` 在批次里本来就整份透传，
`visibility.py:145` 只过滤 `enemies` 与 pending decision），也不批量回填历史事件。

### 4.5 收据与预览加固

| 位置 | 改动 |
|---|---|
| `remote_adapter.py:328` | `receipt_payload={"intent": _without_entropy(intent)}`，剔除 `entropy`/`entropy_source` |
| `ruleset_gameplay.py:935-938` | `_preview_seed` 的排除集加 `entropy`/`entropy_source` |

两处都配测试（R-10、R-11），因为它们的失效方式是"平时没事，重试/预览时才炸"。

### 4.6 前端

`frontend-v2/src/lib/gestureEntropy.ts`（落点与形态的偏差见 §2.6）：

| 导出 | 行为 |
|---|---|
| `attachGestureTracking(target?)` | 在 `window`（或注入的 `EventTarget`）捕获阶段挂一个 `passive` 的 `pointermove`。重复调用幂等，返回 `detach` |
| `resetGestureTracking()` | 清轨迹、清基准点，**保留**会话 nonce（换局/换座位用） |
| `setGestureTrackingActive(active, target?)` | 进入/离开"玩家正在按鼠标的页面"。`false` 摘监听，`true` 先清轨迹再挂。幂等 |
| `sampleGestureEntropy()` | → `{ entropy, entropySource: "gesture" \| "timing" }`，**读完即清空轨迹** |

- 轨迹滑窗保留最近 8 个 `(dx, dy, dt)`，每个分量 clamp 到单字节；越靠近按下时刻越能代表"这一下"；
- 整满 8 个点 → `gesture`，字节 = nonce ‖ 采样点（32 字节）；
- 不足 → `timing`，字节 = nonce ‖ `performance.now()` 的 float64（16 字节）；
- `crypto.getRandomValues` 不可用 → `null`，调用方不带熵 ⇒ 服务端如实标 `server`。
  **不伪造来源、不做纯 JS sha256 兜底**：没有 CSPRNG 的部署本来也不该假装有客户端熵。

接线点只有一个：`api/rulesets.ts` 的 `submitRulesetIntent`，内部
`intent.entropy === undefined ? sampleGestureEntropy() : null`，命中才拼
`{ ...intent, entropy, entropy_source }`。调用方自带熵时不覆盖。
`previewRulesetCast` 与 `resolveRulesetDecision` **不**带熵（前者是安全前提 §2.5，后者属 PR-3）。

`api/types.ts`：`CheckResult` 加 `entropy_source?`、`entropy_digest?`
（`entropy_source` 只列 `gesture`/`timing`/`server`，不含 R3 的 `manual_attested`）。

`PlayView.vue`：`onMounted` / `onActivated` 打开、`onDeactivated` / `onBeforeUnmount` 关闭，
全部走 `setGestureTrackingActive`。**`onDeactivated` 不能省**：`PlayView` 被 `KeepAlive`
保活，组件不卸载，`onMounted` 挂上的 `window` 监听在切走之后仍然活着——玩家在别的
工作台里点鼠标也在采样，而这段轨迹会变成他下一次提交的"手"。

---

## 5. 测试矩阵

### 5.1 `tests/test_dice_commit_rng.py`

| 编号 | 断言 |
|---|---|
| R-01 | 同 `(seed, entropy, stream)` 两个实例，各 200 个 `randint(1,20)` 逐位相同 |
| R-02 | 10^4 组不同 entropy，序列两两不同（比较前 8 个值） |
| R-03 | d6 掷 10^5 次，六面频次卡方统计量 < 临界值（df=5, p=0.001 ⇒ 20.515）；取模实现会远超 |
| R-04 | 打桩 `time.time` / `uuid.uuid4` 为 raise 后，`intent_stream()` 仍返回同一字符串 |
| R-04b | `getstate()` 往返：`setstate(getstate())` 后继续序列与未中断的实例逐位相同 |
| R-04c | `parse_intent_entropy` 的四种失败形态（缺失 / 非 hex / 超长 / 未知 source）都返回 `server` 且不抛 |

### 5.2 `tests/test_dice_roll_sovereignty_flow.py`

| 编号 | 断言 |
|---|---|
| R-05 | 带手势熵的玩家 intent：`check.resolved` 与伤害事件的 `entropy_source == "gesture"`、digest 为 64 hex 且等于 `sha256(entropy)` |
| R-06 | 同 `intent_id` 连发 3 次（每次不同熵），三次批次逐字相同，`replayed` 为真，ledger 只增 1 批 |
| R-07 | 非法 intent（无目标）不写 `dice.seed`、不产生 `entropy_digest` |
| R-08 | 自动段批次里没有手印：`entropy_source ∈ {"server","deferred"}` 且 `entropy_digest is None`（AI 席位的骰 `server`，落在人类席位上的骰 `deferred`）；玩家 rng 与阶梯 rng **不是同一对象**（用 spy 工厂断计数 == 2） |
| R-08b | 人类玩家 + 不带卡的人类 GM：哥布林与被波及者的豁免都是 `deferred`，`entropy_owner == "player:<gm_uid>"`；同一局把 `gm_uid` 清空后变成 `server`。不变量：`gesture`/`timing` 事件的 `actor_id` 只能是提交者，`deferred` 事件必须指名另一个人 |
| R-08c | `CommittedRng.for_actor` 的单元断言：主人的骰推进自己的 counter，别人的骰**不推进**；同一份提交里所有别人的骰共用同一条流；**换一份客户端熵不改变别人的骰**（安全性质：熵是客户端挑的） |
| R-08d | 标签层与骰层同源：`rightful_roller` 同时决定选哪条流、写哪个标签；没有 `actor_id` 的伤害事件仍算主人的 |
| R-08e | 中途加入：人类席位 → `deferred` + `entropy_owner`；同一席位托管给 AI → `server` 且无 `entropy_owner` |
| R-09 | `gameplay_view` 与 intent 响应里都不出现 seed 原值（递归搜 hex 与 `"seed"` 键） |
| R-10 | 远程 runtime：同 `intent_id` 两次提交、不同熵，不 raise，第二次命中收据（transport 只被调 1 次） |
| R-11 | 同一 payload 两组不同熵，`_preview_seed` 相同（预览批次逐字相同） |

### 5.3 回归面

`tests/rulesets/test_dnd2024_*`、`tests/test_remote_ruleset_adapter.py`、
`tests/test_check_and_gm_command_flow.py`、`tests/test_combat_check_authority.py`、
`tests/rulesets/dnd2024_monk_common.py` 的 `SequenceRng` 用例——**断言落在骰值与事件流上，
不落在视图字段**。

---

## 6. 门禁

- `ruff check src/`
- `mypy`（新文件不在 `pyproject.toml` 的 `files` 白名单里 ⇒ 必须手动加进去，否则 CI 空跑）
- 全量 `pytest tests/`（basetemp 指 E 盘）
- 前端 `vue-tsc -b --force`、`vitest run`、`eslint src tests --max-warnings 0`
- 前后端全量**不同时跑**

## 7. 验收判据

1. 同一 intent + 同一 entropy ⇒ 逐位相同的骰（R-01/R-06）。
2. 不同 entropy ⇒ 分布与 `SystemRandom` 无统计差异（R-03）。
3. 玩家无法通过预览或重试把"自然 20"抬高（R-06/R-11）。
4. 自动段的骰恒为 `server`，且与玩家熵无关（R-08）。

## 8. 已知风险与未实现

| 风险 | 处置 |
|---|---|
| 熵是客户端自述（`gesture` vs `timing` 无法验证） | 标签只用于审计叙述，不参与任何判定；伪造它不改变骰值 |
| `getstate` 的 JSON 形态是**单向**契约（本仓无消费方） | 往返自测（R-04b）+ 注释说明；远程子进程若需续跑，按 `{"v","key","counter"}` 重建 |
| 惰性 seed 在事务回滚时会丢 | 可接受：那一轮没有产出任何骰；下次重新生成 |
| `stream` 里 `actor_id` 在 GM 代掷时等于 GM | R-12 属 PR-3；本 PR 只保证自动段与玩家段分开 |
| `deferred` 的骰仍由服务端掷出 | 这是 R1 的定义：不打扰、不挂起。R2 会把 `deferred` 换成"停下来等 `entropy_owner` 的手" |
| 同伴/召唤物没有 `owner_uid`，一律算作 GM 代掷 | 与敌人同一条规则。补一张"同伴归属"表属于宠物系统，不在本片 |
| 短休的 `spend_hit_die` 仍无来源 | 走 `complete_rest` + operation log，不经 `apply_batch`；休息域的归属契约要先定 |

---

## 9. 独立审核后的修订

审阅 9 条，四条真缺陷、五条是口径问题。全部改在提交里，不留给"下一个 PR"。

### 9.1 远程 runtime 的正常重试会被打成 `INTENT_REJECTED`（最严重）

`resolve_intent` 命中 probe 收据后，回给宿主的是**子进程算出的原始批次**：它既没有
`replayed` 键，也没有 `entropy_source`。原实现据此判"非重放"→ 用新熵重新盖章 →
`apply_event_batch` 发现同 `batch_id` 内容变了 → `batch_id conflicts with recorded events`。
**一次网络重试变成一次失败的攻击**，而这正是 §2.4 想避免的事。

修法：盖章的判据从 `resolved["replayed"]` 换成账本——`is_batch_recorded(instance, batch)`
（走 `ledger.find_batch` 的 O(1) 索引）。账本才是权威：它不依赖 runtime 愿不愿意
如实报告自己重放了。

反向注入验证：把 `is_batch_recorded` 改成恒返回 `False`（等价于原实现），
`test_same_intent_id_replays_the_same_dice` 与 `test_stamping_asks_the_ledger_not_the_runtime_marker`
同时红。

### 9.2 先攻骰没有来源

`dnd2024.combat.started` 只带 `initiative_rolls`，没有 `roll_id`/`rolls`/`roll`，
于是**整场战役里掷得最多的那颗骰**在审计里查不到来源。`_DICE_EVENT_KEYS` 补上
`initiative_rolls`，加 `test_initiative_dice_carry_their_source`。

测试这边还有一层同源问题：`_dice_events` 原来 import `dice_commit._DICE_EVENT_KEYS`
做筛选——用被测实现的常量筛被测实现写下的字段，漏掉的事件形态会在两侧同时静默。
改成测试文件里自己的硬编码清单。

### 9.3 KeepAlive 下采样器不复位

`PlayView` 被 `App.vue` 保活，`onDeactivated` 不解绑、`onActivated` 不重挂：
离开游玩页之后仍在全窗口采样，换局时上一局的轨迹会跟着进第一次提交。
修法见 §2.6 第 6 点（`setGestureTrackingActive`）。这条用例不依赖 Vue：
`starts and stops as the page is entered and left` 模拟"进 → 出 → 进"。

### 9.4 `randint` 在超宽区间上死循环

`span > 2^256` 时 `limit = 2^256 - (2^256 % span) = 0`，拒绝采样永不接受、`while` 空转。
骰子够不到（最大 d100），但 `randint` 是公开契约。改为抛 `ValueError`。

### 9.5 口径与清理

- `stamp_batches` 无调用方 → 删除；
- `types.ts` 去掉 `manual_attested`（服务端不接受，见 §2.6 第 7 点）；
- `test_rejected_intent_never_touches_the_seed` 的 docstring 写着"校验发生在造流之前"，
  **不成立**：`intent_rng` 在 `resolve_intent` 之前调用，种子已经生成在 staged 副本里。
  改名为 `..._never_persists_a_seed`，并写明它钉的是"事务没 publish、种子随之丢弃"；
- `test_automatic_segment_never_uses_the_player_stream` 里的
  `entropy_source == "server"` 由 `automation` 无条件盖章保证，任何实现都绿。
  真正有辨别力的是 `handed_out` 非空 + 其中没有 `CommittedRng`（阶梯若共用玩家流，
  工厂根本不会被调用）。注释里写明这一点，避免后人把它当分流断言。

### 9.6 审阅提出、本 PR 明确不修

| 缺口 | 为什么不在这里修 |
|---|---|
| `spend_hit_die`（`roll`，`resting/engine.py`）绕过四个 apply 边界，事件无来源 | 休息走 `ruleset_rest.py` 的 `complete_rest`，事件只进 `ruleset_operation_log`，不经过 `apply_event_batch`。要在那里盖章得先决定"休息骰属于谁"——短休是玩家自己花的生命骰，和战斗 intent 不是同一类提交。属休息域的契约问题，不在本 PR 里猜 |
| 远程 runtime 的 `_instance_dto` 会把 `ruleset_state` 整份发给子进程，其中含 `dice.seed` | 剥离它会让远程 runtime 的保存往返丢种子；正确做法是给"实例 DTO"划出 secret 字段，属 ADR 级契约变更。本 PR 只记录："插件可见每局种子，玩家不可见" |
| `strip_entropy` 是浅层剥离，`plan.steps[i].params.entropy` 仍会进批次身份 | 前端只会写顶层；深层出现是客户端自伤。写成深度剥离会把"身份忽略哪些字段"变成一处需要跟随 schema 演进的规则，收益不抵成本 |

### 9.7 敌方骰曾经挂玩家的手印——这一条第一版写错了，不是"偏差"

第一版把"玩家动作里的敌方豁免标 `gesture`"写成 §2.2 的口径，并配了一条测试
（`test_other_actors_dice_inside_a_player_action_share_its_stream`）断言它。**那是把一个错误
固化成契约**：任务书用"R-08b 记录已知缺口"的说法，测试用 `assert {...} == {"gesture"}`
的写法，两处一起说"这是设计"。

错在哪：

* **方向反了。** `entropy_source` 标在敌人的 d20 上，等于告诉审计"这颗骰来自玩家的手"。
  缺失来源是数据不全，错标来源是数据说谎——后者更糟，因为审计会据此得出错误结论。
* **因果也错了。** 玩家换一份手势熵就换一条流，那条流若同时决定敌人能否豁免，玩家的动作
  就有了它不该有的因果。更隐蔽的是：对手掷了几次豁免会挤动玩家流后面的每一步，同一份
  手印掷出的骰取决于战况，那条流也就不再"是他的"。

修法（两层，同源同一个 `owner`）：

1. rng 层 `CommittedRng.for_actor(actor_id)`：主人的骰留在主人流上，别人的骰回服务端源，
   同一份提交里所有别人的骰共用一条新流；`dice_identity.dice_for` 是引擎侧入口。
2. 标签层 `Provenance.owner`：`stamp_dice_provenance` 按事件 `actor_id` 判，别人的骰标
   `server` + `digest = None`；没有 `actor_id` 的伤害事件仍算主人的。

接入三处：`saving_throws._saving_throw_check`、`check_windows._reroll_check` /
`_finish_check_window` / `_finish_damage_window`。另补 `player_joined` 的默认路径标注
（引擎绕开四个 apply 边界，只能在事件构造处写）。

测试换了断言方向：敌方豁免与"被自己人法术波及的同伴"都必须是 `server`；加一条不变量
——带非 `server` 来源且带 `actor_id` 的骰事件，`actor_id` 必须等于提交 intent 的人。
另加两条单元断言：别人的骰**不推进**玩家流的 counter；标签层与骰层用同一个 `owner`。

反向注入各验一层：`for_actor` 恒返回自己 → 只有单元测试红（**集成测试的标签断言抓不到
骰层的错**，这正是加单元测试的原因）；`stamp` 不看 `owner` → 集成与单元同时红。


### 9.8 多人类桌：`server` 曾经把"另一个人"和"没有人"混成一类

第一版只有两档：提交者 / 其余全部。第二版（9.7）把其余全部标成 `server`，并在任务书里
写成"敌方骰恒为 server"。这个判据在**单人类局**里看起来对，在多人类桌上直接失真：

| 局面 | 第一版标签 | 事实 |
|---|---|---|
| 我放雷鸣波，队友掷豁免 | `server` | 那颗骰该由队友掷，他就在桌边 |
| 我放雷鸣波，哥布林掷豁免，桌边有人类 GM | `server` | 那颗骰该由 GM 掷 |
| 人类 GM 操作哥布林攻击我，我掷豁免 | 我的标 `server` | 我的豁免该由我掷 |
| AI 托管我的席位，敌人打过来 | `server` | 对：没有人该掷 |

前三行的共同点是"有一个人该掷，只是他不在这次提交里"。写成 `server` 不是措辞松，而是
把一条审计事实删掉：`server` 说"没有人该掷它"。而 R2 的停等正是靠这条事实排队的。

修法只有一处判据：`rightful_roller(instance, actor_id)`。

* `player:<uid>`：`uid` 在 `players` 且 `is_human_controlled` ⇒ 这个席位本人；
  席位被 AI 托管或未认领 ⇒ 空。**不落到 GM 分支**：AI 替谁托管，那一掷就与 GM 无关。
* 其余（`enemy:` / `companion:` / 未知）：由主持的人代掷 ⇒ 人类 GM 在桌边时是 GM，
  否则为空。

于是同一个函数同时决定两件事——rng 选哪条流、事件写哪个标签——它们不可能各改一半。
`stamp_dice_provenance` 与 `combat/engine.py` 的 `player_joined` 共用
`provenance_fields`，所以绕开四个 apply 边界的那条路径也在同一套判据上。

顺带修掉一个更细的错：人类 GM 代操作敌人时，第一版拿 `intent["actor_id"]`（`enemy:...`）
当 owner，于是 GM 自己那颗攻击骰被判成"别人的"、标了 `server`。owner 必须取
`submitter_owner(instance, intent)`——GM 代掷时是 `player:<gm_uid>`。

还有一处安全性质在这轮被明确：别人的流**不能**从含客户端熵的 `_key` 派生。否则客户端
挑一份熵就能连带挑哥布林的豁免，等于把敌人的运气交回给玩家。改为
`HMAC(seed, "others"‖stream)`：确定性（重放一致）、与熵无关。

三条反向注入各验一层：`rightful_roller` 不给 GM 返回人 → 三条 `deferred` 用例红；
AI 席位也返回人 → `server` 两条红；`_other_key` 改从 `_key` 派生 → 熵无关性用例红。
