# DiceFrame v4.1.0-beta.1

4.1.0-beta.1 是 4.1.0 的公开测试版：带来 DiceFrame Worlds（世界志）活世界小镇、裁决申诉与角色发言风格，以及一整套 D&D 2024 战斗/法术内容与长局 token 优化。既有 TRPG 存档与内容契约保持兼容；旧地图未声明站牌时仍使用经典圆点视图。

自 v4.0.1 起共 **32 个 PR** 落地（其中 12 个是修复、测试、文档与收尾），完整范围如下。

## 中文

### 世界志（Worlds，/town）· #1067
- 独立 HD-2D 活世界小镇运行时：独立 SQLite WAL 存档、权威内核、NPC 灵魂层、6 套剧本（日常 / 悬疑 / 狼人杀 / 大逃杀 / 议会公投 / 唯一秘宝）、导演闭环与全自动节拍；只读桥接 AI 服务商、世界书与角色卡。
- 活世界对话：灵魂层（特质、日程、目标、记忆、传闻、随身物品、关系）统一注入自主对话、面对面聊 NPC 与私密沙盒；AI 居民可提出约见、张贴公告、核实传闻、切换目标等结构化提案，由内核校验落盘并在实况流展示真实后果。
- 入口：顶栏与移动底栏提供「世界志」；窄屏只在底栏展示，避免挤压品牌与页头。

### 跑团体验 · #1067 / #1040 / #1068
- **裁决申诉**：GM 问答收紧为「裁决申诉」（open / ruling_stands / rule_path / clarified），每人每回合最多 2 次，多人团自动向全队公示；申诉只解释与给规则途径，不改动已结算状态。
- **角色发言风格**：新增 `roleplay_profile`（风格、口头禅、社交倾向、示例台词），快捷角色卡与完整人物志均可编辑，AI 托管时注入；旧角色卡与存档兼容。
- **AI 席位**：新增 inquisitive / dramatic 风格、`speech_mode` 与 `custom_note`，旧存档兼容。
- **逐页功能速览与首次配置清单**：默认收起，按页面记住展开状态。

### D&D 2024 内容批次
- 荒野遭遇与预算：#1038（施法预览与 AOE 落点）、#1042（锥/线声明与转向顶点）、#1043（遭遇预算表）、#1044（生物引用与开场报价）、#1045（过门与公开代价）、#1046（情境抽取与服务端编排）、#1047（道路触发与 GM 确认）。
- 法术与状态：#1049（L2–L8 一次性范围伤害）、#1053（持续效果状态化，可改 AC / 延后结算）、#1057（L4/L6/L7 豁免-伤害与半值规则）、#1066（法术授予动作，vampiric_touch）。
- 战斗与骰子：#1050（从 footprint 顶点张开锥/线）、#1058（困难地形按实际路径计价，只有步行付费）、#1059（所有骰子熵收敛到单一入口）、#1065（玩家的手驱动自己的骰子）。
- 规则内容与运行时修复：#1051（规则快照只读投影复用，去掉深拷贝风暴）、#1052（文案懒加载串行化）。

### LLM 与长局优化 · #1060 / #1063 / #1064
- 100 轮上下文与提示词缓存：有界历史、历史 NPC 折叠、Anthropic 缓存断点、审阅包按 JSON 边界截断、多步分析精简快照。
- 截断重试与非流式调用补齐计费（#1063 经 #1072 补入 main），并补充 Anthropic 缓存架构说明（#1064 经 #1072 补入）。

### 界面与内容
- 地图：#1055 通用交通站牌、正交路由与声明式分区/图例；未声明站牌的旧地图在所有视图保持经典圆点（兼容优先）。
- 角色库与行动面板：#1069 头像式卡片、常显相机按钮、升级描边、列表行布局、排序控件盒、统一工具条与按钮规格。
- 主题与扩展中心：#1069「更多主题」入口跳转市场并按主题筛选。
- 其他修复：#1034（荣誉陈列柜重复链接）、#1035（Kokoro 仓库来源与本地 ZIP 安装）、#1037（#1024 漏测补回）、#1039（同一响应内首现 NPC 身份稳定）、#1041（冒险导入测试时钟隔离）、#1054（草稿恢复后的规则详情与无属性规则）、#1061（体积棘轮 baseline）。

## 升级说明
- 4.1.0-beta.1 为预发布版本；`src/version.py` 与 tag 必须一致。
- 世界志使用独立数据目录与 SQLite 存档，不影响既有 TRPG 存档。
- 地图站牌需要地图声明 `layout_style: station` 或 `bands/route_groups`；未声明的旧地图继续使用经典圆点视图。

## English

4.1.0-beta.1 is the public beta of 4.1.0. **32 PRs landed since v4.0.1** (12 of them fixes, tests, docs or cleanup), bringing DiceFrame Worlds, ruling appeals and roleplay styles, the full D&D 2024 content batch, and long-session token work. Existing TRPG saves and content contracts remain compatible; maps without station declarations keep the classic dot view.

### Highlights
- **Worlds (/town, #1067)**: an independent HD-2D living-town runtime with its own SQLite WAL saves, authoritative kernel, NPC soul layer, six scenarios, a director loop and automatic beats; read-only bridges to AI providers, lorebooks and character cards. Residents can file structured proposals that the kernel validates.
- **Table experience (#1067, #1040, #1068)**: bounded ruling appeals (two per player per round, announced to the party, settled state untouched); a shared `roleplay_profile` for quick cards and the full character sheet; AI-seat styles incl. inquisitive/dramatic, `speech_mode` and `custom_note`; collapsed per-page guides.
- **D&D 2024 (#1038–#1047, #1049–#1050, #1053, #1057–#1059, #1065–#1066)**: wilderness encounters with budgets and creature references, AOE staging and cone/line placement, L2–L8 spells, persistent effects, save-or-damage spells, spell-granted actions, difficult terrain priced by path, one entropy entry point, and the player's hand driving the player's dice.
- **LLM (#1060, #1063, #1064)**: bounded 100-round history, folded NPC rosters, Anthropic prompt caching, JSON-boundary reviewer packets, and complete billing for truncated/retried calls.
- **UI (#1055, #1069)**: declarative transit signboards (opt-in; old maps keep dots), portrait-hero character cards, uniform composer tools, a sort control box, a theme-market entry.
- **Fixes**: honors cabinet link, Kokoro sources/local ZIP install, story debut speaker identity, ruleset snapshot copies, lazy localization race, draft-restored rule schema, and the size-ratchet baseline.
