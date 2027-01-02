# ADR-0020: 按局模块内容作用域与显式存档选择

- Status: Accepted (local implementation; unreleased)
- Date: 2027-01-02

> 本 ADR 记录模组内容生态重构中“一个游戏到底使用哪些已安装包”的长期边界：安装/宿主启用/单局选择三者分离；显式局按自身闭包读取、组合与结算；旧局继续走默认全局环境；两者之间用可校验的选择记录与锁凭据隔开。实现按主题拆分在堆叠 PR 中，公开契约以 ADR 与 [架构文档](../ARCHITECTURE_CN.md) 为准；维护者内部施工记录不随仓库分发。

## Context

- 现有模型只有“宿主已安装 + 已启用”两级。任何启用的内容包都会进入所有游戏的全局目录、组合 bundle、资料册、地图资产与内容包锁域：一局新选内容会改变其它局的可用内容，甚至让旧存档变成只读。
- 开局与建卡页面需要在真正创建游戏前回答“选了哪些包、闭包依赖是什么、是否可继续”，但预览与创建若各自解析选择，会出现确认与实际落档不一致。
- 显式新局需要把自己的选择结果持久化并通过导入/导出、重置、新局与 GM 重盖锁保持一致；旧版客户端读到新档时必须拒绝而不是静默丢弃字段。
- 现有 `content_pack_lock` 只覆盖全局启用域，无法表达“本局按所选包闭包判定漂移/组合健康”；资料册、地图资产、冒险绑定与 AI 检索也各自从全局来源读取。

## Decision

### 1. 三个决定分离：安装、宿主启用、单局选择

- **安装**仍由插件安装/校验流程决定；**宿主启用**仍是全局运行状态；**单局选择**是规则中立的纯解析问题：`src/content_modules/module_selection.py::resolve_selection` 只消费归一化描述符，解析显式根（请求 + 冒险 owner）的硬依赖闭包，输出有序模块与稳定 blocker 码，失败时不产生可执行集合。
- 选择记录写入实例的 `modules.module_selection`（非 eager、版本化、8 键结构），不新增存档顶层字段；`src/engine/modules/module_selection.py` 负责记录形态校验、是否可代表为持久记录、显式局闭包与锁配对。
- 区分三种选择模式：`legacy`（无记录，保持旧全局语义）、`explicit`（记录与配对锁一致）、`protected_invalid`（记录缺键/半写入/与锁互相矛盾）。`protected_invalid` 对读取、组合、写入与检索一律 fail closed，不猜测、不修复、不静默退化为 legacy。

### 2. 可用范围（availability scope）与旧局保护

- 主持人持有的 `availability_scope`（`src/plugin_host/availability_scope.py`，默认 `global`）允许把**可隔离的静态 catalog 内容包**标为 `explicit_games_only`：旧局的全局模组目录、插件冒险来源、内容包锁域、声明式视图投影与地图资产都不再消费该包；启用候选包不会让旧档只读或改变旧档解析结果。
- 带执行能力（entrypoint、`mechanics` 贡献）、非 catalog 交付或非 content-pack 类型不接受该范围；禁用包不因范围变为可加载。范围持久化在宿主数据目录，卸载时删除记录；重启恢复。全局默认值保证存量行为零变化。
- 显式新局通过自身选择闭包读取候选包；显式局锁预检按记录中的包 id 在全部已安装宿主运行时中查找，不把全局包折叠进显式锁。

### 3. 单局内容作用域（content scope）与 fail-closed

- `src/content_modules/game_context.py` 提供不可变单局内容上下文与显式引用解析；`src/webui/content_scope.py::instance_scope_runtimes` 是运行期唯一闭包解析入口：
  - `legacy`/`None` 返回 `None`，调用方保持既有全局/SRD 回退链完全不变；
  - BuilderContext（`allowed_package_ids`）与显式局只取允许/已选包；缺包、未启用/禁用/失败或 `protected_invalid` 抛 `ModuleStateError`，绝不静默丢包或退化为全局/纯 SRD；
  - 规则集目录、L5b 组合、长休/仪式/升级/工作台/旅行营地/物品名解析/角色投影等入口统一透传 `instance`（外部 runtime 以签名探测兼容），组合异常在严格模式包装为 `ModuleStateError` 并上抛。
- 资料册：`src/lorebook/resolver.py::resolve_active_books` 对 module/plugin 来源书按本局选择过滤（`protected_invalid` 排除、`explicit` 仅保留已选包或本局 `book_refs` 明确指定的书、`legacy` 不变）；`LoreRetriever` 以按 scope 的独立 matcher 快照执行检索，避免同世界多局并发串索引；`ensure_world` 后的快捷返回仅适用于 legacy 局。
- 地图与素材：地图资产列表与背景选择经由 `instance` 闭包过滤，越界背景拒绝且不写档；冒险运行时在绑定解析时校验包完整性与规则/运行时兼容性，漂移或跨规则越权在产生副作用前拒绝；模块卸载/禁用/更新守卫在存档扫描失败或存在不可读存档时 fail closed（只读列表保持容错）。

### 4. 只读预览、确认标识与原子显式开局

- `src/webui/services/game_preview.py` 只对携带版本化 `module_selection` 的请求提供只读预览（协商门），复用同一选择解析器与冒险解析器；不创建游戏、不写库、不落盘。响应区分 GM/玩家可见详情。
- `selection_revision` 是规则/运行时、世界与规范世界模板摘要、冒险身份（id/来源/version/format/content_digest）、已选包（id/原因/版本/语义摘要）、blocker 与权限修订的规范 JSON sha256；语言与 `requested` 排序不改变它，上述任一输入变化即翻转。服务端保存已签发修订以便创建前重放比对并产生结构化 diffs。
- 显式创建入口受默认关闭的内部开关控制；开启时强制非空 `creation_request_id`，以 `(owner, request_id)` + 请求规范化指纹实现并发/顺序幂等回执与冲突拒绝。创建事务在首次权威持久化之前成对安装 `module_selection` 与带 `selection_digest` 交叉凭据的 `content_pack_lock`，提交前再次校验配对；失败使用精确事务补偿回滚（世界模板、世界书、复制条目、本次新建库卡、配对槽位），不做事后补丁。
- 建卡上下文（`src/webui/services/builder_context.py`）在服务端持有 owner、规则、允许包与版本/语义摘要基线，每次 choices/validate/derive/finalize 调用重新复核存在性、归属、规则绑定与环境漂移，返回稳定错误码与可修复差异；客户端不携带权威解析结果。

### 5. 存档兼容与迁移

- 实例存档 schema 版本从 48 抬到 49，仅作为 **Reader fence**：不物化新槽、不为旧档推断 `module_selection`；旧版 runtime（含 5.1.2）读取/恢复/导入 v49 存档直接拒绝。
- 加载时保留未注册的非 dict 槽值（不再静默丢弃半写入或前向字段证据）；显式局的重置/新局继承其选择记录并由预检阻止半写入；GM 重盖锁只在记录自洽且运行时绑定可解析时成立，否则保守返回只读，不猜测历史。
- 导出/导入保留显式选择与锁配对；无效/半写入/矛盾记录保持 fail closed。legacy 存档的盖章与漂移规则保持不变。

### 6. 已知边界（不在本 ADR 实现承诺内）

- 真实历史 5.1.2 脱敏存档的字节级兼容样本尚未纳入验证；当前以合成夹具与真实运行时栈验证。
- 远程/外部 ruleset runtime adapter 的深度按局隔离、AI 上下文的压缩回放/流式/错误正文全链路、前端完整入口与五语词条属后续工作项；本 ADR 只承诺服务端作用域、隔离与 fail-closed 边界。
- `availability_scope` 当前通过服务 API 设置，管理 UI 与 HTTP 入口属后续产品线。

## Alternatives Considered

| 方案 | 取舍 |
|---|---|
| 继续以“已安装 + 全局启用”作为唯一内容作用域 | 无法满足一局新选内容不影响旧局的要求，且会让旧存档被新包锁成只读；不采用 |
| 为每局复制整套内容或独立全局快照 | 存储与热更新成本高、包身份与跨局共享缓存难一致；不采用 |
| 遇到缺失/脏选择记录时猜一个闭包或退化为全局 | 会静默扩大或缩小玩家可用内容并破坏存档可复现性；一律 fail closed |
| 迁移时直接物化 `module_selection` | 会让旧存档被赋予未曾确认的选择含义；只抬版本 fence，不推断 |
| 新建 `module_selection` 顶层存档字段 | 破坏既有 `modules` 槽/快照/导入导出边界；沿用模块槽与配对锁 |

## Consequences

- 全局旧路径行为保持不变（`legacy` 分支与默认 `global` 范围），新能力通过显式选择、显式局与候选范围 opt-in。
- 多了一组必须成对维护的凭据：选择记录摘要、锁槽 `selection_digest`、schema 49 fence 与各类阅读入口的 `protected_invalid` fail-closed；测试需覆盖并发、半写入、热更新与跨局交错。
- 新模块位于中立层（`src/content_modules/`、`src/engine/modules/`）或明确宿主/WebUI 边界（`plugin_host`、`webui/content_scope.py`、服务与组合根），规则集只经公开 runtime 契约消费实例作用域。
