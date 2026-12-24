# DiceFrame v5.0.6

5.0.6 是 5.0 的正式版，累计包含自上一个正式版 4.1.0 以来的全部改动：全新的 DiceFrame 界面、跑团与车卡体验、创作工坊、模组导入器，以及 D&D 2024 的规则与内容。旧存档、角色卡、插件和内容包继续兼容，旧版界面也保留为临时回退入口。

## 中文

### 全新界面与交互
- 改进新版界面的重叠弹窗、角色卡最近使用排序和更新提示。
- 整个界面重做：总览、游玩、角色、世界与资料、内容库、创作工坊、扩展中心、插件和设置都换了新样子，新增日间/夜间双主题、命令面板和更统一的页面布局（#1123 / #1192 / #1205 / #1215 / #1226）。
- 从旧版本升级后第一次打开，会看到一次新界面介绍；新安装不会弹出。想回旧版时，可在「系统 → 设置 → 关于与维护」临时切回旧版界面（`/legacy/`）（#1199 / #1215）。
- 只改界面的更新可以单独下载并直接生效，不用重装或重启；也可以导入本地界面包。若界面被自己或 AI 改过，会先自动备份，随时能一键还原（#1122 / #1123）。
- 公告、更新日志和插件说明恢复完整排版；更新日志会按界面语言只显示中文或英文。发现新版本时侧边栏会出现红点，弹窗里就能看更新内容并下载（#1218）。
- 安装包更轻：重复的美术文件只保留一份，图片换成更省空间的格式，安装版、便携版和界面更新包都明显变小（#1216）。
- 首次启动新增语言选择页，支持简体中文、English、日本語、Deutsch、Русский；确认后才进入登录或首次设密，之后可随时更改（#1266）。
- 系统公告改为宽窗口，新增侧边标题目录与滚动高亮；手机端显示横向目录（#1269）。
- 内容包入口改名「内容包集市」并更新页面简介，移除插件页里过时的内容包管理提示；修复界面更新包发布脚本参数（#1262）。
- 技能、装备、背包与关键物品支持折叠/展开，切换角色时自动重置展开状态（#1260）。
- 游玩、创建、创作工坊与世界资料页面加入可重看的遮罩式导览，《30 秒玩法入门》入口保留并指向当前页面导览与 DF Agent；GAL 示例冒险限制到对应规则（#1252 / #1253）。
- 设置中新增 DF Agent 悬浮球位置重置；登录页场景图支持预加载、交叉淡入与自动轮播（#1241 / #1249）。
- 新增 Seedream 背景预设，登录页、主界面与场景背景可选用更多 1920×1080 背景（#1250）。

- 支持点击游玩中的回合/剧情图片放大预览（#1289）；升级提示与页面帮助文案更简洁，并指向当前页面导览（#1287）。
- 创建冒险向导可配置 AI 托管席位，并可直接完成 QQ / 机器人绑定；GM 工作台也可查看绑定状态与指令（#1291 / #1292 / #1296）。
- 角色人设编辑升级为所有规则通用的七项人设面板，建卡、角色卡编辑与入桌回填保持一致（#1300）。
- 前端界面资源包改为按版本管理：应用升级后旧界面包自动回退，只清理官方旧包，自定义修改与备份包会保留；内置界面也带有真实版本号（#1301）。

- 修复新版界面细节：数字输入框的临时输入不再被改写，开关标签可点击，条目移动与角色卡抽屉交互更顺，补齐保存提示的日/德/俄译文，修复预设角色建卡丢失控制方式，修复筛选下拉框宽度布局（#1373 / #1374 / #1376 / #1390）。
- 切换界面语言后，规则列表、世界模板与冒险列表会按新语言重新加载（#1375）。
- 本地构建会写入内置界面版本号；切回内置界面时，不再把本地已有的界面包当成新版本重复下载（#1388 / #1391）。

### 新手引导与首次启动
- 第一次在本机启动时，可以直接在浏览器里设置访问密码，不用再翻控制台找随机码；控制台底部会显示可点击的访问地址，在桌面系统单独运行时还会自动打开默认浏览器（#1199 / #1214）。
- 给不熟悉 AI 接口的玩家准备了 DeepSeek 获取 API Key 的四步图文指引；选择服务商时会自动填好默认模型，填错 Key 或余额不足也有排查提示（#1220）。
- 给不熟悉跑团的玩家准备了「世界 + 规则 + 世界资料 + 冒险模组」四件套说明、每个玩法的大白话介绍和筛选，以及《30 秒玩法入门》与术语表（#1220）。
- 属性名词点开有白话解释，检定结果会说明是怎么算出来的（#1220）。
- 本地向量模型和 Kokoro 语音可以自定义下载地址，也能使用 GitHub 镜像（#1199）。
- 开着 Clash / Mihomo / Sing-box 这类代理的 TUN Fake-IP 模式时，也能正常检查和下载更新（#1214）。

### 游玩与联机
- 修复普通席位偶尔收不到新行动和骰子结果的问题：连接遗漏实时更新时，页面会从房间状态自动补齐。
- 修复待兑换配对码达到上限时，兑换会误删仍有效的旧配对码的问题。
- 回滚回合时同步恢复剧情摘要、记忆和相关状态，使其与回滚后的进度一致。
- 游玩页新增「完整人物志」：GM 和受邀玩家点开就能看角色属性、豁免、技能、资源、状态、装备、法术、休整与进阶、背景故事，属性名可以一键切换中英文（#1205）。
- 重新整理邀请、入桌、暂离重返和换设备接管；房主可以把角色卡设为共享，受邀玩家入桌时直接选（#1205）。
- 新增「桌边闲聊」：玩家之间可以随时聊天，不占行动，全桌实时可见（#1090 / #1093 / #1226）。
- 修复了受邀玩家遇到的一系列问题：`/map` 可以直接打开，GM 专属按钮只对 GM 显示，行动气泡不会重复出现，战斗和规则状态变化会自动刷新，切页时先显示已有内容、不再闪一下（#1226）。
- 修复总览页存档操作菜单被裁切的问题（#1086）。
- 角色面板与工作台新增支付记录，按玩家可见范围展示付款、购买与退款（#1240）。
- 经济提案、幸运、推撞与手动掷骰按所属角色权限校验，修复玩家越权或错误提示不准确的问题（#1236）。
- 剧情回顾正确显示后端返回的结构化文本，嵌套 API 错误信息更易读（#1258）。
- 属性名词说明优先读取规则自带描述，DIY 规则可填写属性说明；GM 指令提示移入输入框，帮助链接改名「使用帮助」，并补齐主机指令说明与恢复/检定协商分页（#1242 / #1257 / #1259）。
- 新增 AI 席位策略面板，可在 GM 工作台为角色配置模型、风格与表达方式（#1238）。
- 修复邀请/入桌/换设备与高等级角色卡重建细节，1 级重建不再被高等级选择槽阻塞（#1255）。
- 修复自定义场景背景、主题亮度、HP 复活、骰子节奏与 SAN/幸运标签显示（#1235）；修复更新就绪状态过期提示、GM 指令入口与裁决申诉恢复（#1234）；修复世界资料卡加载、内容包最新排序与地图/联机加载状态（#1239）。

- 全屏战斗底部操作栏改为动态安全区：魔宠攻击、怪物施法等较高的面板打开时，角色卡与棋盘会自动让位，不再被遮挡（#1307）。
- 修复独立检定模型方案无效时只记录 unresolvable_check 的问题：日志与房主错误详情会指出具体检定下标、字段和原因，并提示行动已保留、如何重试；重试时每条行动只结算一次（#1308 / #1311）。
- 独立检定模型连接测试只使用聊天模型（#1288）。

### 创建角色、车卡与创作工坊
- 修复在角色页使用 AI 建卡时，人物描述和背景故事偶尔生成成其他语言的问题。生成会跟随当前界面语言，未指定语言的独立建卡请求会参考浏览器语言。
- 「创建你的冒险者」D&D 2024 车卡器重做：构建、升级、休整和法术选择在同一流程完成，背景故事会正确保存到角色卡（#1205 / #1166 / #1212）。
- 创作工坊翻新：按用途分组的导航、总览仪表盘和发布前检查清单；可以随时给项目添加章节、世界、NPC、物品、法术、规则、工具等模块，也能导入本地资料册和角色卡；另有可视化场景流程画布、规则模拟器、资产画廊、工具运行器和 AI 共创面板（支持先看计划再修改、一键撤销 AI 改动）（#1200）。
- 新建冒险的流程与世界模板不再互相串选，草稿会自动保存（#1199 / #1212）。
- 角色工作台升级编辑完善：支持编辑升级要求、一次选择目标等级进行链式升级、修复待补专长/属性提升/法术；建卡起始等级 >1 会先创建 1 级角色再自动链式升级；预设建卡统一走工作台创建提交（#1254 / #1261 / #1271）。
- 角色背景故事写入权威档案 `ruleset_character.profile.backstory`，建卡、角色卡编辑与入桌回填不再与背景名互相覆盖（#1263）。
- 权威角色卡编辑弹窗支持随时修改七项 canonical 人设（代词、外貌、性格、背景故事、理想、羁绊、缺陷），清空槽位即删除且不触碰私密备注；旧角色卡保留原有背景故事编辑（#1272）。
- 角色工作台质量收口：按角色与版本记录每页已读状态并兼容迁移旧已读标记，升级后新内容页徽标会重新提示；书签、详情抽屉与要求说明补齐键盘操作与折叠；人物志展示现行角色扮演设定并本地化表达风格标签（#1275）。
- 随机属性掷骰会收敛到规则点数预算内，避免超预算（#1243）；默认 NPC 头像替换硬编码剪影（#1244）。
- 新增 `df-import` 模组导入器：支持 PDF → `plan.json` → 校验/构建/装配/战斗烟测 → 打包，并提供 WebUI 导入向导与导入助手包；后台任务会限制并发、清理过期产物并输出零剧透报告（#1229）。

### D&D 2024 战斗、棋盘与遭遇
- 新增龙裔吐息和半身人幸运的战斗结算。
- 战斗棋盘完整支持战争迷雾、视线、光照和墙体遮挡，能走到的格子和法术区域都会标出来；墙会挡住移动、视线和后方区域，灯光会真实照亮格子，黑暗视觉等感官也会生效（#1098 / #1099 / #1101 / #1102 / #1107 / #1142 / #1143 / #1144 / #1224）。
- 施法范围和区域会在棋盘上预览；远程攻击紧挨敌人时会有劣势，投掷武器和近战攻击按各自距离判定；斜向移动、夹击等桌面规则可作为选项开启（#1087 / #1094 / #1145 / #1146 / #1147 / #1152）。
- 荒野遭遇会生成战术地图；旅途中加入旅程时钟、扎营与长休、道路事件表和随机场景，道路事件会给出选择和线索，GM 可以撤销或替换随机场景（#1089 / #1100 / #1106 / #1117 / #1127 / #1128 / #1130 / #1132 / #1133 / #1138 / #1140）。
- 新增规则中立的手动回合追踪器、玩家移动当前绑定 token 与 AI 场景布局提案（#1248）。
- AI 临时遭遇会准备并激活完整战术场景与网格战斗，必要时自动生成 2D 底图；未配置生图 API 时跳过生图并回退内置底图（#1251）。
- 战术棋盘工具栏新增「更换底图」上传/重置入口，支持 AI 布阵与场景底图选择（#1248）。

### D&D 2024 规则、法术与魔法物品

#### 法术、职业与规则
- 队伍可以投票决定休息。每个角色按自己的用时结算，精灵可以通过 4 小时出神完成长休，并免疫魔法睡眠。
- 活化死尸、创造不死生物和遗体防腐可以选择战场上的遗骸。
- 新增法术与特性：召唤法术与「寻获魔宠」「寻获坐骑」「召唤巨龙」（#1223）；变身术（#1195）；任意门与同伴传送（#1178 / #1179 / #1201）；行动自如（#1177）；加速术、减速术（#1176）；飞行与速度规则（#1172）；魔能爆随等级增加光束（#1158）；魔法飞弹逐镖结算（#1159）；光耀斩击、神恩、大步奔行、脚底抹油等（#1091 / #1096）；邪术师契约武器、魔契恩泽、魔能斩、夺命客、心眼等（#1118 / #1120 / #1126 / #1131 / #1141 / #1161 / #1165）；魔契之书与暗影之书（#1162）；化兽为友（#1163）；疫病虫群、雪雨暴、死云术、纠缠术、蛛网术、黑触手、灵体卫士等区域法术（#1164）；怪物定身术（#1134）；英雄气概（#1154）。
- 规则细节更完整：仪式施法规则、按日/永久的效果持续时间、法术材料文本（#1197）；先攻突袭、优势来源与被动察觉（#1198）；持续伤害法术在对应角色回合开始时结算（#1085）；躲藏后造成伤害会结束隐形（#1153）；魅惑会在施法方造成伤害时结束（#1155）；魅惑类人支持升环（#1160）；同名物品按独立个体记录，多瓶药水不会混在一起（#1135）；1 级邪术师契约恩泽的选择在刷新后保留（#1111）。
- 非战斗时的行动按时间、资源和目标范围结算；药水等物品可以对队友使用，临时生命值与限时抗性也会正确生效（#1136 / #1137 / #1151）。
- 内容包怪物与 NPC statblock 对齐战斗 MM 契约：`actions`、`traits`、`reactions`、`speeds`、抗性、感官、豁免、CR/XP 等字段会进入真实战斗；旧格式 attack/speed 缺失字段保持兼容（#1264）。
- 新增物种 `trait_rules` 声明与校验底座，并校准龙裔、人类的特性自动化等级（#1268）。
- 新增召唤模板形态与巨虫术，召唤施法在战斗面板同步支持（#1237）；补全 I0-C 可自动结算魔法物品（#1232）。
- 背景属性加值与起源专长解耦，切换背景专长会清理旧选择（#1246）；修复棱彩法术多伤害类型提案与导入文本规范化（#1245）；资源标签补齐人性、义体占用、热度、内力本地化（#1247）。

- 新增怪物施法：支持 statblock 的 Spellcasting 动作、敌人施法结算与专注、敌方回合自动施法；战斗面板新增「怪物施法」页签（#1302 / #1303 / #1304）。
- 新增 Heal 与 Power Word Heal；后者可回满生命、移除多种状态，并由目标选择是否用自己的反应起身（#1305）。
- Pact of the Chain 魔宠可在宿主放弃一次攻击时用自己的反应攻击，寻获魔宠支持选择魔宠形态与生物类型（#1285）。
- 怪物被动能力规则（ability_rules）进入 statblock 与召唤物（#1297）。
- 完成 D&D 2024 物种被动、主动与触发特性：包括 Goliath 巨人血脉六个选项、共享物种资源池、旧角色存档兼容与本地化名称（#1281 / #1282 / #1306）。
- 内容目录支持 statblock 变体、遭遇覆写与 core:srd 来源；核心 SRD 怪物扩充到 181 条，并新增内容契约诊断与一致性样例（#1284 / #1294 / #1295）。

- 补全血统法术授予与高等精灵长休替换戏法（#1313）；英雄激励的触发窗口与长休转移，修复重投伤害时重复重骰（#1330）。
- 魔法物品限时自身效果（如巨人力量药水）在施加与到期后立即重算 AC 等派生属性，支持主动结束效果（#1317 / #1329）。
- 怪物能力规则补齐受击/受伤触发、被动掷骰规则、生命归零/死亡/回合开始规则；`pack_tactics`、魔法抗性与 Flyby 改为默认声明驱动（#1318 / #1319 / #1323）。
- 敌方施法投影与玩家侧「怪物施法」战斗面板、自动施法补齐（#1385）。
- 召唤指令按所属角色校验，新增构装体法术模式与「唤起死尸」多实例召唤（24 小时指令约束）（#1314 / #1315）。
- 内容包 kind 契约导出为顶层结构（#1352）；规则运行时契约台账与独立一致性套件（#1320）；`df-import` 可编写能力规则、目录变体与遭遇覆写（#1329）。

#### 魔法物品与文案
- 更新魔法法杖、护腕、靴子和特殊武器的装备效果，增加 54 件可用于查阅的魔法物品。
- 佩戴类魔法物品不用手动触发，穿上/戴上就会生效（#1121）；魔杖等物品可以消耗自身充能施放法术（#1149）；物品法术列表、充能边界、充能恢复与耗尽销毁按规则处理（#1157 / #1161）；通用附魔（护甲/武器 +1/+2/+3、抗性护甲等）可直接生效（#1175）；手册与宝典的永久属性提升会记录在角色卡上（#1185）；需要同调的物品会检查职业、施法者等要求，并在短休绑定或解绑时校验（#1207）。
- 新增 32 件可自动结算的 SRD 魔法物品（#1168）和 97 件引导型 SRD 魔法物品（#1227，原贡献 #1219）；同时补齐了法术、职业特性、专长、子职、物种特性和物品的中英文说明（#1182 / #1193 / #1227）。
- 战斗记录、战斗中的角色对话和 GM 旁白补齐（#1213）；战斗结束会生成收尾旁白并提示完成遭遇（#1180）；AI 托管的角色昏迷时不会再声明行动，战斗选择和探索施法更可靠（#1181 / #1183 / #1184）；战斗记录界面统一到新版（#1221）。
- 主持人工具：场景事实、永久效果与仅 GM 可见的长期效果，场景检定建议（#1208 / #1209 / #1210）。
- 修复：AI 生成遭遇战的挑战等级与默认 2D 网格、存档与角色卡 ZIP 往返、席位链接轮换、荣誉殿堂置顶、中文文件名下载、批量分享（#1203 / #1212）。

- 新增 14 件可自动结算魔法物品：鹰之眼等感知优势装备、限时抗性与无敌药水、可主动结束的隐身戒指、六种巨人力量药水等（#1293 / #1298 / #1299）。

### 其他改进与修复
- 内容包创作者可以为自定义实体声明结构，并在导入和校验时检查字段与引用。
- AI 生成、助手回复和内容包导出按各自选择的语言处理。日语、德语和俄语缺少单条界面翻译时，该条文案回退到英文。
- 更精致的人物卡片与角色卷宗、默认头像和统一的页面布局；设置页交互重做（#1192 / #1205 / #1226）。
- 公告与更新内容显示、插件说明页 `[object Object]`、移动端交互、弹窗遮挡、设置页重复刷新和新版界面细节等修复（#1199 / #1200 / #1202 / #1212 / #1218 / #1226）。
- 回复生成中断时会更稳地重试与兜底，减少「本轮处理失败」（#1216）。
- 更新下载的证书校验更严格（#1084）。
- 下载/安装进度在切换页面时持续显示（#1233）；恢复 DF Agent 渐进显示并清理无效的主题设置项（#1239）。
- 修复 AI 席位编辑器过期版本刷新、剧情回顾与插件说明中的 `[object Object]`、文档与说明细节（#1238 / #1258）。
- README 主图与游玩示例 GIF 更新为 V3 实际界面（#1256 / #1270）。

- 下载与镜像源统一到 `src/net` 管理并放宽超时，支持多镜像按顺序自动切换，Hub 通道保持独立（#1381）。
- 退役全部 V2 测试与 V2 CI，接入 V3 浏览器冒烟测试；后端 dnd2024 测试拆为 3 个分片、超时延长到 90 分钟并缓存用例耗时，合并门禁在被取消时跳过，CI 明显提速（#1309 / #1310 / #1378 / #1380 / #1382 / #1384 / #1386）。
- 规则界面边界守卫扩展，规则外壳组件导入解耦（#1377）。
- 插件与内容包契约：新增 ADR-0019 内容机制沙箱与作者扩展 ABI 设计，并落地统一贡献声明（`declared_contributions`，`mechanics` 结构校验、`mechanics.execute` 权限与 sandbox 信任档，暂不执行作者代码）（#1379 / #1383）。

### 升级说明
- 本版本是 5.0 正式版：Docker 镜像同步发布 `5.0.6` 与 `latest` 标签；Windows 安装版、便携版、源码包与 Docker 更新包照常提供。更新日志按累计方式发布，包含自 4.1.0 正式版以来的全部改动。
- 升级前建议先停服并备份完整的 `data/` 文件夹；升级不会删除存档与配置。
- 老用户升级后默认进入新版界面；如需临时回退，入口在「系统 → 设置 → 关于与维护」的界面版本区域（`/legacy/`）。
- 旧版直接填写 AI 地址或密钥的配置不会自动转换，请在设置中添加服务商并分配用途。
- 已有 V2 主题、插件、内容包与存档保持兼容；旧版前端仅作为临时回退保留。

## English

5.0.6 is the stable 5.0 release and cumulatively includes every change since the last stable release, 4.1.0: the brand-new DiceFrame interface, play and character-building upgrades, Creator Studio, the module importer, and D&D 2024 rules and content. Existing saves, character cards, plugins and content packs remain compatible, and the old interface stays available as a temporary fallback.

### Brand-new interface and interaction
- Improved overlapping dialogs, recently used character sorting, and update prompts in the new interface.
- The whole interface has been rebuilt: Overview, Play, Characters, Worlds & Lore, Content Library, Creator Studio, Extension Center, Plugins and Settings all have a new look, with light and dark themes, a command palette and a more consistent page layout (#1123 / #1192 / #1205 / #1215 / #1226).
- When upgrading from an older version, the first launch shows a one-time introduction to the new interface; fresh installs don't see it. If you need the old one, you can temporarily switch back to the previous interface under System → Settings → About & Maintenance (`/legacy/`) (#1199 / #1215).
- Interface-only updates can now be applied on their own without reinstalling or restarting the app, or imported from a local package. If you or an AI assistant have modified the interface, it is backed up first and can be restored with one click (#1122 / #1123).
- Announcements, changelogs and plugin READMEs have full formatting again, and changelogs show only the Chinese or English part matching your UI language. New versions show a red dot in the sidebar, and the update dialog lets you read the notes and download directly (#1218).
- Smaller downloads: duplicated art files are stored once and images use a more compact format, so the installer, portable package and interface update package are noticeably smaller (#1216).
- Added a first-launch language selection screen for Simplified Chinese, English, Japanese, German and Russian; it appears before sign-in or first-run password setup and can be changed later (#1266).
- Widened the announcements dialog and added a side table of contents with scroll highlighting and horizontal mobile navigation (#1269).
- Renamed the content pack entry to "Content Pack Market", updated its description, removed the stale content-pack notice from the Plugins page and fixed the UI bundle release workflow argument (#1262).
- Collapsible skill, equipment, inventory and key-item lists, with expansion state reset when switching characters (#1260).
- Added reusable spotlight guided tours for Play, Create, Creator Studio and the world lorebook page; kept the 30-second guide entry and linked it to the current-page tour and DF Agent; restricted GAL sample adventures to their rule (#1252 / #1253).
- Added a reset control for the DF Agent floating launcher in Settings; login scene art now preloads, crossfades and auto-rotates (#1241 / #1249).
- Added Seedream background presets with more 1920×1080 choices for the login screen, main interface and scene backdrops (#1250).

- Click round/story images in play to open a lightbox (#1289); simplified upgrade notice and page-help copy pointing to the current page tour (#1287).
- Configure AI-hosted seats in the create-adventure wizard and bind QQ/bot directly; the GM workbench also exposes binding status and commands (#1291 / #1292 / #1296).
- Universal seven-slot persona editor for all rulesets across creation, card editing and join backfill (#1300).
- UI bundles are versioned from frontend-v3/package.json; app upgrades reset stale official bundles while preserving custom edits and backups, and the built-in UI carries a real version (#1301).

- New-interface fixes: temporary text in numeric fields is no longer rewritten, switch labels are clickable, entry moving and card drawers behave better, Japanese/German/Russian save messages were added, preset characters keep their control mode, and inline filter dropdown widths are fixed (#1373 / #1374 / #1376 / #1390).
- After switching the UI language, rule lists, world templates and adventures reload in the new language (#1375).
- Local builds now stamp the built-in UI version; switching back to builtin no longer treats an already-installed local UI bundle as a new download (#1388 / #1391).

### Onboarding and first run
- On the first launch of a new local install, you can set the access password directly in the browser instead of digging through console logs; the console prints a clickable address at the bottom, and standalone desktop runs open the default browser automatically (#1199 / #1214).
- A four-step DeepSeek guide walks players new to AI APIs through getting an API key; picking a provider pre-fills its default model, and wrong keys or insufficient balance get troubleshooting tips (#1220).
- Players new to tabletop RPGs get a plain-language guide to World + Rules + Lorebook + Adventure, descriptions and filters for each playstyle, a 30-second quick-start guide and a glossary (#1220).
- Ability names have plain-language explanations, and dice results explain how they were calculated (#1220).
- Local embedding and Kokoro TTS models can use custom download addresses or a GitHub mirror (#1199).
- Update checks and downloads work behind Clash / Mihomo / Sing-box TUN Fake-IP proxies (#1214).

### Play and multiplayer
- Fixed a live sync issue that could leave a regular player seat missing actions and dice rolls. The play page catches up from room state when it misses a live update.
- Fixed a pairing-code issue where redeeming a code at the pending limit could remove an older code that was still valid.
- Rolling back a round now restores the story recap, memory, and related state to match the restored progress.
- New "Full Character Dossier" in the game: both the GM and invited players can open it to see abilities, saves, skills, resources, conditions, gear, spells, rest and advancement, and backstory, with a one-click English/local label toggle (#1205).
- Invite, joining, rejoining and switching devices have been cleaned up; the host can share character cards for invited players to pick when joining (#1205).
- New Table Talk lets players chat at any time without spending actions, visible to the whole table in real time (#1090 / #1093 / #1226).
- Fixed a series of issues for invited players: `/map` opens directly, GM-only buttons stay GM-only, action bubbles no longer duplicate, combat and rule changes refresh automatically, and page changes show existing content first instead of flashing (#1226).
- Fixed the clipped save-actions menu on Overview (#1086).
- Added viewer-scoped payment history to the character panel and workbench for payments, purchases and refunds (#1240).
- Gated economy proposals, luck, push and manual-roll actions by the owning character's permissions and fixed misleading permission messages (#1236).
- Fixed story recap rendering for the backend's structured response and improved nested API error messages (#1258).
- Attribute help now prefers the rule-provided description and DIY rules can edit attribute descriptions; moved the GM command hint into the placeholder and renamed the help link to "Usage Help", plus clearer host-command help and split recovery/check-mode workbench tabs (#1242 / #1257 / #1259).
- Added the AI seat policy panel for configuring model, style and expression mode from the GM workbench (#1238).
- Fixed invite/join/device-switch details and level-1 rebuilds no longer get blocked by higher-level choice slots (#1255).
- Fixed custom scene backdrops, theme brightness, HP revival, dice pacing and SAN/Luck labels (#1235); stale update-ready state, host command entry and ruling appeal restoration (#1234); world lore loading, newest content-pack sorting and map/peer loading state (#1239).

- Fullscreen combat dock now reserves a measured safe area so tall panes (familiar attack, monster spellcasting) never cover the roster or grid (#1307).
- Invalid dedicated check-model plans now expose safe per-check index/field/reason details in logs and the GM error response, explain that actions were kept and how to retry, and settle each action once on retry (#1308 / #1311).
- Dedicated check-model provider tests use chat models only (#1288).

### Character building, creation and Creator Studio
- Fixed AI character creation on the Characters page sometimes producing descriptions and backstories in a different language. It follows the current interface language; standalone requests without an explicit language use the browser language preference.
- Rebuilt the D&D 2024 "Create Your Adventurer" builder: building, leveling up, resting and spell selection all happen in one flow, and backstory is saved to the character sheet correctly (#1205 / #1166 / #1212).
- Creator Studio has a new grouped navigation, overview dashboard and pre-publish checklist; you can add chapters, worlds, NPCs, items, spells, rules and tools to any project, and import local lorebooks and character cards; it also includes a visual scene flow canvas, rule simulator, asset gallery, toolkit runner and AI co-creator with plan-first edits and one-click undo (#1200).
- The Create Adventure flow no longer mixes up world templates with adventure picks, and drafts are saved automatically (#1199 / #1212).
- Expanded the character workbench: editable advancement requirements, chained multi-level advancement to a chosen target level, repair for pending feat/ability/spell choices, starting level > 1 creates a level-1 card and chains advancement automatically, and preset characters commit through the workbench creation path (#1254 / #1261 / #1271).
- Authored backstory is stored in the canonical `ruleset_character.profile.backstory` and is no longer overwritten by the background name during creation, card editing or join backfill (#1263).
- Authoritative character card editing now lets you edit the seven canonical persona slots at any time (pronouns, appearance, personality, backstory, ideals, bonds and flaws); clearing a slot deletes it without touching private notes, while legacy cards keep the original background editor (#1272).
- Character workbench quality closeout: per-page seen/new badges are tracked per character and revision with backwards-compatible migration of old seen markers, bookmarks, detail drawer and requirement details have fuller keyboard support and collapsible descriptions, and the dossier shows current roleplay profile fields with localized speech-style labels (#1275).
- Random attribute rolls stay within the rule's point budget (#1243); replaced hardcoded NPC silhouettes with default portrait images (#1244).
- Added the `df-import` module importer: PDF → `plan.json` → validation/build/assembly/combat smoke → packaging, with a WebUI wizard and author skill package; background jobs are bounded, prune old artifacts and emit a zero-spoiler report (#1229).

### D&D 2024 combat, battle board and encounters
- Added combat resolution for Dragonborn Breath Weapon and Halfling Luck.
- The battle board now supports Fog of War, line of sight, lighting and wall blocking, marks reachable cells and spell areas, and has walls that block movement, sight and the area behind them; lamps light cells, and senses such as Darkvision work (#1098 / #1099 / #1101 / #1102 / #1107 / #1142 / #1143 / #1144 / #1224).
- Spell ranges and areas preview on the board; ranged attacks made next to enemies have Disadvantage, thrown and melee weapons use their proper ranges, and table rules such as diagonal movement and flanking can be enabled as options (#1087 / #1094 / #1145 / #1146 / #1147 / #1152).
- Wilderness encounters generate a tactical map; journeys now include a journey clock, camping and long rests, road event tables and random scenes, with choices and clues to react to; the GM can revoke or replace random scenes (#1089 / #1100 / #1106 / #1117 / #1127 / #1128 / #1130 / #1132 / #1133 / #1138 / #1140).
- Added a rule-neutral manual turn tracker, player movement of their own bound token and AI scene layout proposals (#1248).
- AI temporary encounters prepare and activate a full tactical scene and grid combat, generating a 2D backdrop when possible and skipping image generation with a built-in fallback when no image API is configured (#1251).
- Added a direct "Replace backdrop" upload/reset entry to the tactical board toolbar alongside AI encounter setup (#1248).

### D&D 2024 rules, spells and magic items

#### Spells, classes and rules
- Parties can vote on rests. Each character finishes on their own schedule. Elves can finish a Long Rest after four hours of Trance and are immune to magical sleep.
- Animate Dead, Create Undead, and Gentle Repose can target remains on the battlefield.
- New spells and features: summon spells with Find Familiar, Find Steed and Summon Dragon (#1223); Polymorph (#1195); Dimension Door with companions (#1178 / #1179 / #1201); Freedom of Movement (#1177); Haste and Slow (#1176); flying and speed rules (#1172); Eldritch Blast beams scaling with level (#1158); per-dart Magic Missile (#1159); Shining Smite, Divine Favor, Longstrider and Expeditious Retreat (#1091 / #1096); Warlock Pact Weapon, Eldritch Smite, Lifedrinker and Gaze of Two Minds (#1118 / #1120 / #1126 / #1131 / #1141 / #1161 / #1165); Pact of the Tome with Book of Shadows (#1162); Animal Friendship (#1163); zone spells such as Insect Plague, Sleet Storm, Cloudkill, Entangle, Web, Black Tentacles and Spirit Guardians (#1164); Hold Monster (#1134); Heroism (#1154).
- More complete rules: ritual casting, day/permanent durations and spell material text (#1197); Surprise, Advantage sources and passive Perception (#1198); persistent spell damage triggers at the start of the right creature's turn (#1085); dealing damage ends Hide's Invisibility (#1153); charms end when the caster's side deals damage (#1155); upcasting Charm Person (#1160); identical items are tracked individually, so multiple potions don't merge (#1135); a level-1 Warlock invocation choice survives reload (#1111).
- Out-of-combat actions now resolve by time, resources and target range; potions and items can target allies, and temporary Hit Points and timed resistances work correctly (#1136 / #1137 / #1151).
- Aligned content-pack monster and NPC statblocks with the combat MM contract so `actions`, `traits`, `reactions`, `speeds`, resistances, senses, saves, CR/XP and more reach real combat; legacy attack/speed defaults remain accepted (#1264).
- Added the species `trait_rules` declaration and validation foundation and calibrated automation levels for dragonborn and human traits (#1268).
- Added summon template forms and Giant Insect with combat-panel support (#1237); completed I0-C automatically resolved magic items (#1232).
- Decoupled background ability bonuses from origin feats and clear stale feat choices when switching background feats (#1246); fixed prismatic multi-damage proposals and normalized imported prose (#1245); localized Humanity, Cyberware Load, Heat and Qi resource labels (#1247).

- Monster spellcasting: statblock Spellcasting actions, enemy casting settlement and concentration, deterministic auto-cast, and a Monster Spellcasting combat dock tab (#1302 / #1303 / #1304).
- Added Heal and Power Word Heal; the latter restores full HP, removes listed conditions and offers the target an optional Reaction to stand up (#1305).
- Pact of the Chain familiars can attack with their Reaction when their owner forgoes an attack, with form and creature-type selection for Find Familiar (#1285).
- Monster passive ability_rules now flow into statblocks and summons (#1297).
- Completed D&D 2024 species passive, active and triggered traits, including Goliath Giant Ancestry options, a shared species resource pool, legacy save reconciliation and localized option names (#1281 / #1282 / #1306).
- Content catalogs support statblock variants, encounter overrides and core:srd sources; core SRD monsters expanded to 181 entries, with content contract diagnostics and conformance fixtures (#1284 / #1294 / #1295).

- Lineage spell grants and the High Elf long-rest cantrip swap are wired in (#1313); Heroic Inspiration windows and long-rest transfer are complete, and damage rerolls are no longer rolled twice (#1330).
- Timed self effects on magic items (such as Potions of Giant Strength) immediately recompute AC and derived stats when applied or expired, and can be ended early (#1317 / #1329).
- Monster ability rules now cover on-hit/on-damaged triggers, passive roll modifiers, and on-reduced-to-0/on-death/on-turn-start rules; `pack_tactics`, Magic Resistance and Flyby are driven by default declarations (#1318 / #1319 / #1323).
- Enemy spellcasting projection, the player-facing Monster Spellcasting combat panel and auto-cast are completed (#1385).
- Summon commands are gated on their owner, with a new construct spell mode and multi-instance Animate Dead summons under a 24-hour command leash (#1314 / #1315).
- Content-pack kind contracts export top-level shapes (#1352); added the runtime contract ledger and standalone conformance suite (#1320); `df-import` can author ability rules, catalog variants and encounter overrides (#1329).

#### Magic items and text
- Updated the equipment effects of magic staves, bracers, boots, and special weapons, and added 54 reference magic items.
- Worn magic items work automatically without being activated (#1121); wands and similar items spend their own charges to cast spells (#1149); item spell lists, charge limits, recharging and destruction on the last charge follow the rules (#1157 / #1161); generic enchantments (+1/+2/+3 armor and weapons, resistance armor and more) work directly (#1175); permanent ability increases from manuals and tomes are recorded on the sheet (#1185); attunement checks class and spellcaster requirements and is validated when binding or unbinding on a short rest (#1207).
- Added 32 automatically resolved SRD magic items (#1168) and 97 guided SRD magic items (#1227, originally #1219), plus Chinese/English text for spells, class features, feats, subclasses, species traits and items (#1182 / #1193 / #1227).
- Combat log, in-combat character dialogue and GM narration are in place (#1213); combat ends with a closing narration and an encounter-completion prompt (#1180); AI-run characters no longer declare actions while unconscious, and combat choices and exploration casting are more reliable (#1181 / #1183 / #1184); the combat log now lives only in the new interface (#1221).
- GM tools: scene facts, permanent effects and GM-only long-term effects, plus scene check suggestions (#1208 / #1209 / #1210).
- Fixes: AI-generated encounter challenge ratings and the default 2D grid, save and character-card ZIP round-trips, seat-link rotation, pinned honors, Chinese file-name downloads and batch sharing (#1203 / #1212).

- Added 14 automatically resolved magic items: worn Perception advantage items, timed resistance and invulnerability potions, a deactivatable Ring of Invisibility, six giant strength potions and more (#1293 / #1298 / #1299).

### Other improvements and fixes
- Content pack authors can declare schemas for custom entities; imports and validation check their fields and references.
- AI generation, assistant replies, and content pack exports use the language selected for each task. Individual missing Japanese, German, and Russian interface strings fall back to English.
- Nicer character cards and dossiers, default avatars and a consistent layout; rebuilt Settings interactions (#1192 / #1205 / #1226).
- Fixes for announcement and changelog display, `[object Object]` on plugin READMEs, mobile interactions, overlapping dialogs, duplicate Settings refreshes and many new-interface details (#1199 / #1200 / #1202 / #1212 / #1218 / #1226).
- Interrupted replies retry and fall back more reliably, reducing "round failed" messages (#1216).
- Certificate checks for update downloads are stricter (#1084).
- Download and install progress now remains visible across page navigation (#1233); restored progressive DF Agent display and removed dead theme settings (#1239).
- Fixed stale AI seat editor reloads, `[object Object]` in story recaps and plugin docs, and documentation/visual details (#1238 / #1258).
- Updated README hero images and the play-round GIF to current V3 screenshots (#1256 / #1270).

- Download and mirror handling is unified under `src/net` with relaxed timeouts, ordered multi-mirror failover, and the Hub kept as an independent channel (#1381).
- Retired all V2 tests and V2 CI and wired V3 browser smoke tests; the backend dnd2024 suite now runs in 3 shards with a 90-minute timeout and stored test durations, aggregate gates skip cancelled runs, and CI is noticeably faster (#1309 / #1310 / #1378 / #1380 / #1382 / #1384 / #1386).
- Extended the ruleset UI boundary guard and decoupled ruleset shell component imports (#1377).
- Plugin and content-pack contract: added ADR-0019 (content mechanics sandbox and author ABI) and the L1 unified contribution declaration (`declared_contributions`, structural `mechanics` validation, `mechanics.execute` permission and sandbox trust tier; no author code is executed yet) (#1379 / #1383).

### Upgrade notes
- This is the stable 5.0 release: Docker images publish both the `5.0.6` and `latest` tags; the Windows installer, portable package, source package and Docker update package are still published. Release notes are cumulative and include every change since the stable 4.1.0 release.
- Before upgrading, stop the server and back up the full `data/` folder. Upgrading does not delete saves or settings.
- After upgrading, existing users enter the new interface by default; to switch back temporarily, use the interface version area under System → Settings → About & Maintenance (`/legacy/`).
- Legacy inline AI endpoint/key settings are not migrated automatically; add a provider and assign capabilities in Settings.
- Existing V2 themes, plugins, content packs and saves remain compatible; the old frontend is kept only as a temporary fallback.

## Downloads

- **Windows 安装包 / installer**（按当前用户安装，不需要管理员权限） · `DiceFrame-v5.0.6-windows-setup.exe`
- **Windows 便携版 / portable**（解压后运行 `DiceFrame.exe`，也可覆盖旧目录升级） · `DiceFrame-v5.0.6-windows-portable.zip`
- **托管 Docker 更新包 / managed Docker update**（在 Docker 部署中执行版本内更新） · `DiceFrame-v5.0.6-docker-update-linux-amd64.zip`
- **源码包 / source package**（从源码运行或自行构建） · `DiceFrame-v5.0.6-windows.zip`
- **校验和 / checksums** · `SHA256SUMS`
