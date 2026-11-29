# FD3 任务书：专长目录的归一与 source-aware 解耦

- 日期：2026-11-27
- 状态：待批准（含 1 个决策点，见 §2.1）
- 修订：2026-11-28 按当前代码订正 §1.2 的读取点（FD1/FD2 重构后由七处收拢为四处，新增 `feat_slots.py`），
  补充 §8 的前置现状与开工顺序；其余契约未变
- 上游依据：`FEAT_DOMAIN_SURVEY_2026-11-26.md` §3 末尾两条"阶段二旧账"、GAP-53
- 前置：与 FD1 并行可行（FD1 改条目形状，FD3 改条目所在的位置）；FD2 依赖 FD1，与 FD3 无强序
- 边界：不含任何专长的效果，不含 FD1 的模型，不含 FD2 的取得逻辑

## 1. 问题陈述（已逐点核实）

### 1.1 同一概念用了两种 kind

`src/rulesets/bundle.py::_load_entities`（186-216）按每个 JSON 的 `kind` 字段建索引，同 kind 同 id 即拒绝。
当前专长分布在两种 kind 下：

| kind | 实体数 | 形态 |
|---|---|---|
| `feat` | 7（alert / lucky / skilled / savage_attacker / magic_initiate_{cleric,druid,wizard}） | 一条一个文件 |
| `advancement_feat_catalog` | 1（`srd_advancement_feats`） | 一个文件装 13 条 |

所以"专长池"这个概念在装配层不存在：要拿全部 20 条，得同时读两种 kind，而第二种还得知道**那个文件的 id**。

catalog 的 `feats` 是 **dict（id → 数据）**，不是数组——拆分脚本与验收断言都要按 dict 写，不要写成 `for item in catalog["feats"]`。

### 1.2 七个读取点写死了那个 id

`bundle.get(kind, entity_id)` 的签名是 `src/rulesets/bundle.py:57`——**它是精确取，不是默认值**。
因此下面几处的 `"srd_advancement_feats"` 是硬编码实体 id，不是回退（2026-11-28 复核，FD1/FD2 重构后
已从七处收拢为四处）：

```
features/feat_models.py:481
features/feat_slots.py:25
features/resolver.py:1332
progression/advancement.py:177
```

原任务书列出的 `character/derivation.py:86`、`character/validation.py:283`、`features/models.py:401`、
`features/resolver.py:1699/1733` 已随 FD1 的模型统一与 FD2 的取得逻辑收拢，不再直接读 catalog；
`features/resolver.py:1754` 只剩一条注释在解释"不读原始目录"。`features/feat_slots.py` 是本片写完之后
新增的文件，原清单没有它——开工时以本节为准。

后果：任何新增的专长目录（三书、第三方）即使放进 bundle 也不会被读到，除非改代码。这就是
GAP-53 的实际内容——不是"没有 origin 池"，是**池的位置被写死在代码里**。

同一模式还出现在 `subclass_catalog: "srd_subclasses"`（`advancement.py:1930`），属同类债务，本片不动
（见 §5），但归一后的形状要对它可用。

### 1.3 冲突检测已经存在，不需要重造

`_load_entities` 对 `(kind, id)` 重复直接 `RulesetBundleError`。所以"两个 source 声明同一条专长"
天然 fail closed。FD3 不必自建冲突检测——但要在文档里写明这个语义（覆盖需改 id 或走 preset，不能靠文件顺序）。

## 2. 决策点

### 2.1 13 条拆成 13 个 `feat` 实体，还是加一个聚合读取器 —— 需批准

| 方案 | 做法 | 代价 |
|---|---|---|
| **A 拆成实体**（推荐） | `srd_advancement_feats.json` 的 13 条各成一个 `kind: "feat"` 文件；catalog 文件退化为只存 labels 与元数据（或删除） | 13 个新文件 + locales 迁移；4 处读取点改 `bundle.list("feat")`；每条要各自声明 `automation_level`（GWF 在 FD7 之后已有 clamp，可作为第一条 `deterministic` 的样例；grappler 与 7 条恩惠仍 `guided`） |
| B 聚合读取器 | 新建 `feat_index(bundle)` 合并 `list("feat")` + `get("advancement_feat_catalog", "srd_advancement_feats")["feats"]`，7 处改调它 | 不动数据；但"两种 kind 表达一个概念"永久化，第二个 catalog 出现时聚合器要再改一次 |
| C 只改一处 | 把 `srd_advancement_feats` 改成 `list` 遍历所有 `advancement_feat_catalog` | 最小；但 origin 那 7 条仍不在池里 |

推荐 A。三条理由：

1. `bundle` 的唯一性约束让"一个 kind 一个池"免费成立，不需要任何代码保证；
2. 第三方只需放文件，不动代码——这正是 source-aware 的定义；
3. A 与 FD1 互补：拆分时每条要判一次 `automation_level`，正好是 FD1 的"完整度自评"落地时机。

A 的风险是 `source_ref` 与 locale 的搬迁，属机械工作，且有 13 条的可穷举清单。

### 2.2 我判断为显然、列出以便否决

- **读取点一律改为"按 kind 列举"**，不允许任何 `bundle.get("<catalog_kind>", "<literal id>")` 残留；
  加一条架构守卫（`tests/architecture`）禁止 `get("advancement_feat_catalog"` 字面量。
- **不要新增 `bundle.get_or_default`** 之类 API。默认值在这里等于"静默只读 SRD"，正是要消灭的行为。

## 3. 契约

### 3.1 归一后的装配层接口

`src/rulesets/dnd2024/features/catalog.py`（新建，或并入现 `features/` 的装配模块）：

```
def feat_entities(bundle) -> dict[str, dict]        # id -> 原始实体，全部 kind == "feat"
def feats_by_category(bundle, category) -> list     # 按 category 过滤，不排序（顺序由消费方定）
```

`feat_entities` 的实现只允许 `bundle.list("feat")`，不读任何 catalog 实体。

### 3.2 目录文件的形状（A 方案）

每个专长文件：

```
{schema_version: 1, kind: "feat", id: "archery", category: "fighting_style",
 source_ref: "...", automation_level: "...", ...}
```

原 `srd_advancement_feats.json` 顶层的 `automation_level`（`deterministic`）不再适用于 13 条中的每一条——
13 条各自声明。**允许且预期出现 `guided`**（GWF / Grappler / 7 条恩惠当前无效果，见
`FEAT_DOMAIN_SURVEY_2026-11-26.md` §2），这比一条 `deterministic` 覆盖 13 条更诚实。

### 3.3 labels 的去处

`advancement_feat_labels`（`progression/advancement.py:179`）目前从 catalog 顶层读。
A 方案下改为读 locales（`locales/<lang>/feats/*.json`），与 origin 专长同一条路径。
这条同时消掉"两种目录各有各的命名来源"。

## 4. 实现落点（白名单）

1. 新建 `templates/rulesets/dnd2024_srd/content/feats/` 下 13 个文件（ASI、grappler、4 风格、7 恩惠）
2. 删 `templates/rulesets/dnd2024_srd/content/advancement_feat_catalogs/srd_advancement_feats.json`
   （或保留为仅含 labels 的空壳，二选一；推荐删，避免第二处命名来源）
3. `templates/rulesets/dnd2024_srd/locales/{en,zh-CN}/feats/` 补 13 条 labels
4. 新建 `src/rulesets/dnd2024/features/catalog.py`
5. 改四个读取点：`features/feat_models.py`、`features/feat_slots.py`、`features/resolver.py`、
   `progression/advancement.py`（2026-11-28 复核后的实际清单，见 §1.2）
6. 新建 `tests/architecture/test_feat_catalog_reads_by_kind.py`
7. 不改 `combat/`；不改 `content/feats/` 里已存在的 7 个文件的 id 与 category

## 5. 非目标与停止条件

**非目标**：`subclass_catalog` / `class_feature_catalog` 的同类解耦（形状相同，另开一片）；
任何专长的效果；FD1 的模型；FD2 的取得；`srd_` 前缀改名（那是命名问题，不是装配问题）。

**停止条件**：
- 任何读取点需要"知道某个 catalog 的 id"才能工作 → 停止，说明归一不彻底；
- 需要改 `bundle.py` 的实体加载逻辑或唯一性约束 → 停止（那是装配层公共契约，改动须独立评审）；
- locales 目录结构需要变化（而非新增文件）→ 停止，属本地化契约。

## 6. 验收矩阵

1. `bundle.list("feat")` 返回 20 条（7 + 13），id 集合精确匹配清单。
2. `src/` 中 `"advancement_feat_catalog"` 字面量出现次数为 0（含注释；架构守卫断言）。
3. `src/` 中 `"srd_advancement_feats"` 字面量出现次数为 0。
4. 删除 `advancement_feat_catalogs/` 目录后 bundle 仍能加载（证明无残留依赖）。
5. 在 bundle 里新增一个 `kind: "feat"`、`category: "general"` 的假文件（测试夹具），`feats_by_category("general")`
   自动包含它——不改任何代码。
6. 新增的假文件与既有 `alert` 同 id：`RulesetBundleError`，报错含 `feat:alert`。
7. 13 条中 `guided` 的条数与 `FEAT_DOMAIN_SURVEY` §2 的"空"清单一致；`GWF` 为 `deterministic`
   （FD7 已实现 clamp，不再"无效果"）。
8. labels：`archery` 在 en / zh-CN 都能取到，缺失时报错而非回退 id。
9. 升级路径回归：`_missing_advancements` 对 4 级角色仍报 `feat_ref` 缺项，`_feat_options("general")` 内容不变。
10. Subclass / class feature 的读取零回归（`advancement.py:1930` 未动）。

## 7. 验收命令

```
ruff check src/
/c/Python314/python.exe -m mypy
pytest tests/rulesets -n 6 --dist loadfile --basetemp=E:/pytest-tmp/<新名>
pytest tests/architecture -n 4 --dist loadfile --basetemp=E:/pytest-tmp/<新名>
```

## 8. 前置现状与开工顺序（2026-11-28 复核）

- **FD1（统一模型）已在 main**：13 条拆出后可逐条 `parse_feat` 校验，`automation_level` 是必填。
- **FD2a（`requires` 结构化、`ability_increase` 替代 `ability_choice`）在 #902**：grappler 拆走时
  直接搬新形状，不要搬旧键。
- **FD2b（provenance， #903）与 FD10（Savage Attacker， #910）都不读 catalog**：前者读 `feat_refs`，
  后者读它的投影。与本片无交集，不需要协调。
- **#902 会修改 catalog 里 `great_weapon_fighting` 的 `parameters`**（加伤害骰下限）。若 #902 未合并
  就开工，拆出来的是旧形状，合并后要再 rebase 一次；稳妥做法是等 #902 合并，或像 #910 一样以
  #902 的 head 为基座叠上去。
- **验收 #1 的 20 条**要精确匹配：`feats/` 现有 7 条 + catalog 13 条，两者 id 无重叠（已核对）。

## 9. 执行记录（2026-11-29）

### 9.1 落点

| 层 | 文件 |
|---|---|
| 池 | 新建 `features/catalog.py`：`FEAT_CATEGORIES` / `ADVANCEMENT_CATEGORIES` / `FeatCatalogError` / `feat_entities` / `advancement_feat_entities` / `feats_by_category` |
| 内容 | `content/feats/` 从 7 条变 20 条（13 条从 catalog 拆出，逐条声明 `automation_level`） |
| 本地化 | `locales/{en,zh-CN}/feats/` 各补 13 条 `name`；删除两个 `advancement_feat_catalogs/` 目录 |
| 删除 | `content/advancement_feat_catalogs/srd_advancement_feats.json`；`progression_catalogs/srd_classes.json` 的 `advancement_feat_catalog_ref` |
| 读取点 | `features/feat_models.py`（`load_feat_definitions` 只遍历 `list("feat")`）、`features/feat_slots.py`、`features/resolver.py`、`progression/advancement.py`（池与 labels） |
| 守卫 | `tests/architecture/test_feat_catalog_reads_by_kind.py`：`src/` 中不再出现带引号的旧 kind / 实体 id |
| 测试 | `tests/rulesets/test_dnd2024_feat_catalog.py`：7 条 |

### 9.2 偏差

| 计划 | 实际 |
|---|---|
| 七处读取点 | 四处。FD1/FD2 的重构已经把 `derivation` / `validation` / `models:401` 收拢到 `load_feat_definitions`；同时**多出** `feat_slots.py`（写任务书时还不存在） |
| "catalog 的键就是成长池的权威" | 键没了。改为 **category 封闭词表**：`catalog.feat_entities` 对未知 category 直接抛 `FeatCatalogError`。这比原来更严格——origin 写错的专长过去会静默消失，现在加载即失败 |
| labels 从 catalog 顶层读 | 改从每个 feat 实体的 locale `name` 读；缺失仍抛 `ProgressionCatalogError`（"缺失即报错"的语义保住） |
| `bundle_with` 覆盖 `advancement_feat_catalog` | 该方法只覆盖 `get`，而池现在走 `list`。新增 `feat_list=` 覆盖，三个既有用例随之改写 |
| 只改代码与 locales | 内容层还有一处引用：`srd_classes.json` 的 `advancement_feat_catalog_ref`。没有代码消费它，但 bundle 的引用校验会失败，必须一并删除 |

### 9.3 独立审核（2026-11-29）

独立审查者给出 0 阻塞、3 应修、7 可选。逐条核实后：

| # | 发现 | 处理 |
|---|---|---|
| 1 | `load_feat_definitions` 的 docstring 仍在描述已删除的 catalog 分支 | 改写为"每条 feat 一个实体，池是 `list("feat")`" |
| 2 | `known = set(categories.values()) or vocabulary()` 只在**全空池**时回退；池非空但缺某一类时，合法的槽会被误杀（复现：只装 4 条 fighting_style 的夹具） | 改为 `known = advancement_feat_vocabulary()`，槽的 category 与池内容无关 |
| 3 | `FeatCatalogError` 不属于任何既有错误契约：`advancement` 抛它的地方外层只捕 `ProgressionCatalogError`，`models` 只捕 `ClassFeatureError` | 两处入口各包一层，转成各自的错误类型 |
| 可选 | 守卫只匹配双引号 | 单双引号都纳入 |
| 可选 | 封闭词表把"新目录要改代码"平移成"新 category 要改代码" | 属有意取舍，记录于此：第三方新专长域（如 Dark Gift）需要先加 category，这是 fail-closed 的代价 |
| 可选 | `feat_slots.__all__` 漏名、`pyproject` 非字母序、测试名仍写 catalog row、GAP-58 指向已删文件、§6.7 与实现冲突 | 均已改 |
