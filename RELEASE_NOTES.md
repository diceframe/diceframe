# DiceFrame v4.1.0-beta.1

4.1.0-beta.1 是 4.1.0 的公开测试版：带来 DiceFrame Worlds（世界志）活世界小镇、裁决申诉与角色发言风格，以及一整套 D&D 2024 战斗/法术内容与长局 token 优化。既有 TRPG 存档与内容契约保持兼容；旧地图未声明站牌时仍使用经典圆点视图。

## 中文

### 世界志（Worlds，/town）
- 独立 HD-2D 活世界小镇运行时：独立 SQLite WAL 存档、权威内核、NPC 灵魂层、6 套剧本（日常 / 悬疑 / 狼人杀 / 大逃杀 / 议会公投 / 唯一秘宝）、导演闭环与全自动节拍；只读桥接 AI 服务商、世界书与角色卡。
- 活世界对话：灵魂层（特质、日程、目标、记忆、传闻、随身物品、关系）统一注入自主对话、面对面聊 NPC 与私密沙盒；AI 居民可提出约见、张贴公告、核实传闻、切换目标等结构化世界提案，由内核校验落盘并在实况流展示真实后果。
- 入口：顶栏与移动底栏提供「世界志」；窄屏只在底栏展示，避免挤压品牌与页头。

### 跑团体验
- **裁决申诉**：GM 问答收紧为「裁决申诉」（open / ruling_stands / rule_path / clarified），每人每回合最多 2 次，多人团自动向全队公示；申诉只解释与给规则途径，不改动已结算状态。
- **角色发言风格**：新增 `roleplay_profile`（风格、口头禅、社交倾向、示例台词），快捷角色卡与完整人物志均可编辑，AI 托管时注入；旧角色卡与存档兼容。
- **AI 席位**：新增 inquisitive / dramatic 风格、`speech_mode` 与 `custom_note`，旧存档保持兼容。

### D&D 2024
- 荒野遭遇：预算表、生物引用、开场预览与公开过门；AOE 施放预览、落点与几何放置；锥/线声明与转向顶点。
- 法术内容：L2–L8 一次性范围伤害、L4/L6/L7 豁免-伤害、持续效果状态化、法术授予动作（vampiric_touch）；困难地形按实际路径计价；所有骰子熵收敛到单一入口，玩家的手驱动自己的骰子。

### LLM 与性能
- 100 轮长局上下文与提示词缓存优化：有界历史、历史 NPC 折叠、Anthropic 缓存断点、审阅包按 JSON 边界截断；截断重试与非流式调用补齐计费。

### 界面与内容
- 角色库头像式卡片、常显相机按钮、统一行动面板工具条、排序控件盒、扩展中心「更多主题」入口；地图站牌改为声明式，旧地图保持经典圆点。
- 本页功能速览默认收起。
- 修复：规则详情草稿恢复、无属性规则、本地化懒加载竞态、规则快照深拷贝、荣誉陈列柜重复链接、故事首现 NPC 身份、Kokoro 本地 ZIP 安装来源等。

## 升级说明
- 4.1.0-beta.1 为预发布版本；`src/version.py` 与 tag 必须一致。
- 世界志使用独立数据目录与 SQLite 存档，不影响既有 TRPG 存档。
- 地图站牌需要地图声明 `layout_style: station` 或 `bands/route_groups`；未声明的旧地图继续使用经典圆点视图。

## English

4.1.0-beta.1 is the public beta of 4.1.0: DiceFrame Worlds (a living HD-2D town), ruling appeals and roleplay speaking styles, plus a full D&D 2024 combat/spell content batch and long-session token work. Existing TRPG saves and content contracts remain compatible; maps without station declarations keep the classic dot view.

### Highlights
- **Worlds (/town)**: an independent HD-2D living-town runtime with its own SQLite WAL saves, authoritative kernel, NPC soul layer, six scenarios (slice-of-life, mystery, werewolf, battle royale, council vote, relic hunt), a director loop and automatic beats. It bridges AI providers, lorebooks and character cards read-only.
- **Living dialogue**: soul-layer facts feed autonomous chats, face-to-face NPC talk and isolated sandbox chats; residents can file structured proposals (meetups, bulletins, rumor checks, goal changes) that the kernel validates.
- **Ruling appeals**: GM Q&A is now a bounded appeal (open / ruling_stands / rule_path / clarified), at most two per player per round, announced to the party in multiplayer; settled state is never changed by talk.
- **Roleplay style**: a bounded `roleplay_profile` (speech styles, catchphrase, social tendency, sample lines) shared by quick card editing and the full character sheet, injected for AI-hosted seats.
- **D&D 2024**: wilderness encounters with budgets, creature references and previews; AOE staging and cone/line placement; spell content from L2 to L8, save-or-damage spells, persistent effects, spell-granted actions, difficult terrain priced by path, one entropy entry point for every die, and the player's hand driving the player's dice.
- **LLM**: bounded 100-round history, folded NPC rosters, Anthropic prompt caching, JSON-boundary reviewer packets, and complete billing for truncated/retried calls.
- **UI**: portrait-hero character cards with an always-visible avatar button, uniform composer tools, a sort control box, a theme-market entry, opt-in map signboards (old maps keep dots), and collapsed page guides.
