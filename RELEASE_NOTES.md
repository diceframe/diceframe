# DiceFrame v4.1.0

4.1.0 把跑团体验、D&D 2024 内容与阅读体验一起推进一步。

## 中文

### 跑团体验
- **裁决申诉**（#1040 / #1068）：对 GM 的判法有异议时，可以发起一次申诉，每人每回合最多两次；GM 必须给出维持原判、规则依据或澄清，全队可见。已经结算的结果不会被悄悄改掉。
- **角色说话方式**（#1067）：在角色卡和完整人物志里填写说话风格、口头禅、社交倾向和示例台词，AI 托管时会照着演。
- **AI 席位性格**（#1068）：托管角色可以选择「好奇」「戏剧化」等性格，也能补充自定义备注。
- **阅读模式**（#1078）：点顶部「阅读」，两侧面板收起，故事居中成书页宽度；鼠标移到顶部工具栏时恢复操作；打开人物、队伍或 GM 面板会自动退出阅读模式。
- **新内容入场**（#1075）：队友行动、GM 叙事和检定结果出现时轻轻上浮淡入；进入进行中的团、翻看旧记录时不会整屏跳动，系统开启「减少动态效果」时保持静止。
- **侧栏更清爽**（#1079）：「角色状态」标题去掉了多余的骰子装饰。

### 新手引导与操作
- **页面帮助**（#1080）：每页标题旁多了一个 **?**。点开是本页能做的事，也可以直接搜索全站功能——不再用一整块「功能速览」把内容往下挤。
- **发送提示**（#1077）：行动和战斗交流的输入框会提示 ⌘/Ctrl+Enter 发送；手机上不显示。
- **游戏内对话框**（#1076）：所有浏览器原生确认框、命名框都换成游戏内样式。回车确认、Esc 取消；用中文输入法选词时按回车不会误提交。

### D&D 2024 内容
- **荒野遭遇**：遇敌预算、生物引用、过门代价、道路触发与 GM 确认，以及带 AOE 落点预览的施法。
- **法术**：L2–L8 的范围伤害、可改变 AC 或延后结算的持续效果、L4/L6/L7 的豁免半伤规则，以及会授予动作的法术。
- **战斗细节**：锥形/线形从角色占位顶点张开并支持转向；困难地形按实际走过去的路线计费，只有步行才付费。
- **骰子更公平**（#1059 / #1065 / #1070）：你的动作只用自己的手掷自己的骰；敌人的豁免、队友的豁免记录在「该掷它的人」名下，AI 托管和没有人类 GM 的 NPC 由系统掷。别人的骰不受你的手势熵影响。
- **流畅度**：规则面板不再反复深拷贝整份快照，文案加载不再互相抢跑。

### 性能与长局（#1060 / #1063 / #1064）
- 长团跑得更稳：历史长度有上限、旧 NPC 自动折叠、支持 Anthropic 提示缓存、审阅内容按 JSON 边界截断。
- 截断重试与非流式调用都会完整计费，费用不会再悄悄漏记。

### 界面与内容
- **地图**（#1055）：新的交通站牌与分区/图例，需要地图声明后才启用；旧地图在所有视图保持经典圆点。
- **角色库**（#1069）：头像式卡片、常显换头像按钮、升级按钮描边、列表布局和统一排序控件。
- **主题**（#1069）：扩展中心新增「更多主题」，直接跳到主题市场并按主题筛选。
- **其他修复**：荣誉陈列柜重复链接（#1034）、Kokoro 离线语音的来源与本地 ZIP 安装（#1035）、同一段回复里 NPC 首次登场身份稳定（#1039）、草稿恢复后的规则详情（#1054）。

### 世界志（#1067）
- **一座会自己运转的小镇**：居民有自己的作息、目标、记忆和关系，会主动搭话、约你见面、张贴公告、互相打听传闻；你的行动会真实改变小镇，下次回来还在。
- **六种剧本**：日常、悬疑、狼人杀、大逃杀、议会公投、唯一秘宝，各有自己的导演节奏和结局。
- **和跑团互不干扰**：小镇使用独立存档，不影响你现有的 TRPG 存档；入口在顶栏和移动底栏。

### 升级说明
- 世界志使用独立数据目录，旧存档无需迁移。
- 地图站牌需要地图声明 `layout_style: station` 或分区/路线声明；没声明就继续用经典圆点。
- 没有破坏性改动；新增的骰子归属记录只是方便复盘，旧记录照常读取。

## English

4.1.0 moves the table experience, D&D 2024 content and the reading experience forward together.

### Table experience
- **Ruling appeals** (#1040 / #1068): when you disagree with the GM's call, raise one appeal — up to two per player per round. The GM must stand by the ruling, cite the rule, or clarify it, and the whole party sees it. Settled outcomes are never quietly rewritten.
- **Speaking styles** (#1067): set a speaking style, catchphrases, social tendencies and sample lines on the quick card or full character sheet; AI takeover follows them.
- **AI seat personalities** (#1068): AI-run characters can be inquisitive or dramatic and carry a custom note.
- **Reading mode** (#1078): one tap on "Reading" hides both side panels and centers the story at book width; the HUD returns on hover; opening the character, party or GM panel leaves the mode.
- **Arrival motion** (#1075): new player actions, GM narration and check results rise and fade in once. Entering a game in progress or expanding older history stays still, and reduced-motion users see no animation.
- **Cleaner sidebar** (#1079): the "Character status" heading loses its decorative die.

### Onboarding and controls
- **Page help** (#1080): a small **?** beside every page title opens what this page can do, plus a search across the whole workspace — no more full-width guide block pushing content down.
- **Send hint** (#1077): the action and combat composers show ⌘/Ctrl+Enter on desktop; touch devices keep the plain hint.
- **In-game dialogs** (#1076): every native confirm and rename prompt is now a themed dialog with Enter to accept and Esc to cancel. Pressing Enter while a Chinese IME is composing no longer submits by accident.

### D&D 2024 content
- **Wilderness encounters**: encounter budgets, creature references, gate costs, road triggers with GM confirmation, and spellcasting with AOE placement previews.
- **Spells**: L2–L8 area damage, persistent effects that alter AC or defer resolution, L4/L6/L7 save-for-half rules, and spells that grant actions.
- **Combat detail**: cones and lines open from the actor's footprint and can be turned; difficult terrain is priced by the path actually walked, and only walking pays.
- **Fairer dice** (#1059 / #1065 / #1070): your action rolls your own dice with your own hand. Enemy and ally saves are recorded under the person who should have rolled them; AI-run seats and NPCs with no human GM are rolled by the server. Someone else's dice no longer depend on your gesture entropy.
- **Smoother rules**: rules panels stop deep-copying whole snapshots, and copy loading no longer races.

### Performance and long sessions (#1060 / #1063 / #1064)
- Long campaigns stay stable: bounded history, folded NPC rosters, Anthropic prompt caching, and reviewer content truncated at JSON boundaries.
- Truncated retries and non-streaming calls are billed in full, so costs no longer go missing.

### Interface and content
- **Maps** (#1055): new transit signboards with zones and legends, opt-in via map declarations; older maps keep the classic dot view everywhere.
- **Character library** (#1069): portrait-hero cards, an always-visible portrait button, outlined level-up, list layout and a uniform sort control.
- **Themes** (#1069): the extensions center gains "More themes", jumping to the theme market filtered by theme.
- **Other fixes**: duplicate honors-cabinet links (#1034), Kokoro offline voice sources and local ZIP install (#1035), stable identity for an NPC's first appearance in one response (#1039), and rule details after draft recovery (#1054).

### Worlds (#1067)
- **A town that runs on its own**: residents keep schedules, goals, memories and relationships. They start conversations, ask to meet, post notices and trade rumors, and your actions really change the town — it is still there when you come back.
- **Six scenarios**: slice of life, mystery, werewolf, battle royale, council vote and the one treasure, each with its own director rhythm and ending.
- **Separate from your campaigns**: Worlds uses its own saves and never touches your existing TRPG saves; the entry sits in the top bar and mobile bottom navigation.

### Upgrading
- Worlds uses an independent data directory; existing saves need no migration.
- Transit signboards require `layout_style: station` or zone/route declarations; maps without them keep the classic dot view.
- No breaking changes; the new dice-ownership records are audit labels for review, and older records read as before.
