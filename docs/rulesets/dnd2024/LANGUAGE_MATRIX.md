# 5E 2024 SRD 语言覆盖矩阵

本文件记录 `templates/rulesets/dnd2024_srd` 与 `templates/rules/dnd2024_srd.json` 面向玩家的展示文本在各语言下的现状，以及后续扩展的分档顺序（维护者决策项 X5）。

## 语言策略

- `manifest.supported_locales` 为 `["zh-CN", "en"]`：默认语言是 `zh-CN`，另一种受支持语言是 `en`；规则模板 `templates/rules/dnd2024_srd.json` 为中文核心（zh-CN 可通过自身 overlay 覆盖，目前该 overlay 只含自我声明的名称/描述，核心文件仍是权威来源）。
- `ja`、`de`、`ru` 没有 dnd2024_srd 的规则 overlay 与内容包 overlay。`RuleSystem.path_for` 与 `content_locale_candidates` 会把它们回落到 `en`（规则模板的 `active_locale` 为 `en`，内容包 `locale` 为 `en`），界面按「原文」处理，不承诺本地化。
- 装载顺序为 canonical core → default locale（`zh-CN`）→ requested locale。因为默认语言先应用，`locales/en` 必须显式覆盖 `zh-CN` 拥有的全部展示字段（同键集合、值为英文），否则英文界面会继承中文文本。

## 覆盖矩阵

图例：✅ 该语言下覆盖完整；— 该语言无独立文本，回落到 `en`；⚠ 部分覆盖（括号内为现状）。

| 内容家族 | 条目数 | zh-CN | en | ja | de | ru | 备注 |
| --- | ---: | :---: | :---: | :---: | :---: | :---: | --- |
| 规则模板（名称、描述、GM 附录、难度指引、属性名） | 1 套 | ✅ | ✅ | — | — | — | 本片补齐 en 的 `difficulty_instructions`（3 个难度键，值与 zh 键集相同） |
| 属性名 / 技能名 / 语言名 | 6 / 18 / 19 | ✅ | ✅ | — | — | — | 均为 overlay |
| 职业名 | 12 | ✅ | ✅ | — | — | — | |
| 子职名 | 12 | ✅ | ✅ | — | — | — | |
| 子职简介 | 12 | ✅ | ✅ | — | — | — | CWB3b 新增：`subclass_catalogs/srd_subclasses.json` 的 `summaries`（12/12，原创） |
| 物种名与摘要 | 9 | ✅ | ✅ | — | — | — | 每物种 `name` + `summary` |
| 物种特性名与文本 | 33 行 / 29 个唯一 id | ✅ | ✅ | — | — | — | CWB3b 新增：各物种 overlay 的 `labels`/`descriptions`（按物种整体覆盖；`darkvision_60`/`darkvision_120` 跨物种同文） |
| 背景名与摘要 | 4 | ✅ | ✅ | — | — | — | |
| 背景人设建议（人格/理想/羁绊/缺陷） | 4 背景 × 4 槽 | ✅ | ✅ | — | — | — | CWB3a 新增，DiceFrame 原创；每槽 3–4 条 |
| 专长名 | 21 | ✅ | ✅ | — | — | — | |
| 专长摘要 | 21 | ✅ | ✅ | — | — | — | CWB3b 补齐 13 条，21/21（原创） |
| 职业特性名 | 207 个唯一 id（overlay 272 键含辅助标签） | ✅ | ✅ | — | — | — | 本片补 18 个缺失 id 的中英文名 |
| 职业特性摘要 | 237 条（`owner:feature_id`） | ✅ | ✅ | — | — | — | 本片新增：zh 自写简明摘要，en 镜像英文行 |
| 法术名 | 339 | ✅ | ✅ | — | — | — | |
| 法术描述 | 339（103 条带升环段） | ✅ | ✅ | — | — | — | 本片新增：zh 为 SRD 5.2.1 的 DiceFrame 自译改编（CC-BY-4.0）；en 为英文合成镜像 |
| 物品名 | 183 | ✅ | ✅ | — | — | — | CWB3b 补齐 33 个缺 overlay 的工具物品名（26 个复用 `tools` overlay，7 个新建：骰子/易容工具/龙棋/领航工具/纸牌/毒药工具/三龙牌）；通用附魔层保留 `{base} +N` 占位名 |
| 物品描述 | 183 | ✅ | ✅ | — | — | — | CWB3b 新增：`items/<id>.json` 的 `description`（183/183，原创 1–2 句；附魔层不依赖 `{base}`；含 main 上 IT-10 新增的 6 件永久属性手册/宝典） |
| 工具名 | 32 | ✅ | ✅ | — | — | — | `locales/*/tools/<id>.json` |
| 装备包名 | 33 | ✅ | ✅ | — | — | — | `locales/*/equipment_packages/<id>.json` |
| 快速角色预设（名称、摘要、推荐理由） | 6（现状 6） | ✅ | ✅ | — | — | — | 预设重做/预览/首幕承诺不在本片，待专门讨论 |
| 装备文本目录正文（冒险装备 / 工具） | 86 / 36 条（现状 0） | ⚠ 0 | ⚠ 0 | — | — | — | 无 workbench 消费方，目前仅英文 canonical；正文读取与翻译未立项 |

## 工作量分档顺序（X5，扩展与否由维护者定）

- **T1 已完成双语**：规则模板、法术描述、职业特性摘要、背景人设建议、专长名与摘要（21）、子职名与简介（12）、物种名/摘要/特性文本（33 行）、物品名与描述（183）、以及全部基础名称（属性/技能/语言/职业/物种/背景/法术/工具/装备包/子职）。
- **T2 高曝光选型面**：CWB3b 已完成（专长摘要、子职简介、物种特性文本、物品名与描述）；快速角色预设的重做与扩展另行讨论。
- **T3 长文补充**：装备文本目录正文（冒险装备 86 条 + 工具 36 条）仍无 workbench 消费方，未立项。
- **T4 规则模板附录与其它**：怪物图鉴条目、更多规则附录、非英语社区语言（ja/de/ru）的独立 overlay。

## 维护约定

- 新增展示文本一律放 `locales/{zh-CN,en}/` 的对应 overlay，键集合两种语言完全一致；en 值不得含 CJK（`[\u4e00-\u9fff]`）。
- 映射类字段（`descriptions`、`summaries`、`labels`、`guided_choice`、`persona_suggestions`）必须整体覆盖，不能只给增量。
- 回归由 `tests/rulesets/test_dnd2024_language_matrix.py` 守住：5 个 locale 的规则机制快照相等、ja/de/ru 回落 en、en 展示字段无 CJK 泄漏、内容覆盖计数（法术 339 / 特性 237 / 专长 21 / 子职 12 / 物种特性 33 / 物品 183）与预设现状；CWB3b 的读取者/投影由 `tests/rulesets/test_dnd2024_content_descriptions.py` 覆盖。
