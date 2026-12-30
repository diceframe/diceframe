# 插件与群聊适配器

[English](../en/plugins.md) | 简体中文 · [文档目录](../README.md)

## OneBot（QQ · NapCat · SnowCatQQ 雪猫 · SnowLuma · Lagrange）

推荐的群聊方式是内置 `OneBot` 插件（插件 ID 仍为 `qq-napcat`，完全兼容既有配置），底层使用通用 OneBot v11 / v12 双协议驱动，支持 **NapCat**、**SnowCatQQ（雪猫）**、**SnowLuma**、**Lagrange**，支持**正向 WebSocket** 与**反向 WebSocket**，并默认通过 **SSE 实时推送 + 轮询兜底**同步网页端进度。

基本流程：

1. 进入 **系统 → 插件 → 已安装**，打开 `OneBot` 插件的「配置」弹窗（弹窗内可直接切换「配置 / 说明文档」对照填写）。
2. 在「OneBot 连接」分组中确认协议版本（默认「自动识别」，同时兼容 v11 与 v12）、连接方式（正向 WS 或反向 WS）、主机地址、端口与访问令牌（`access_token`）；若正向 WS 协议端带有自定义路径（例如 `ws://127.0.0.1:3001/onebot/v12`），可直接填入「完整 WebSocket 地址」。
3. 启用插件并保存（修改连接参数后点击「重启插件」生效）。
4. 在游玩页打开「邀请 / 联机」复制一次性 Bot 绑定命令。
5. 到群里发送 `@Bot 绑定 <game_key> <凭证>`，把网页游戏和群聊关联起来并建立实时 SSE 订阅。

DiceFrame Bot API Token 由宿主自动生成并注入，内置插件无需填写。外部 MaiBot Bridge 等适配器可在 **系统 → 设置 → 联机与集成 → Bot API 接入** 复制服务地址和 Token。

Bot 图片卡片需要系统提供中文字体：Windows 与 Docker 镜像（已内置 `fonts-noto-cjk`）开箱可用；直接在 Linux 主机上运行 `python web_server.py` 时请自行安装 CJK 字体（如 Debian/Ubuntu 的 `fonts-noto-cjk`），否则卡片渲染会失败并自动降级为纯文本消息。OneBot v12 下图片会优先通过 `upload_file` 上传再发送，协议端不支持时自动降级内联 `base64://`。

Bot 会跟随绑定对局的语言显示帮助和主要操作提示；中文与英文对局都可直接使用对应语言的命令。

群聊里常用命令：

- `@bot 帮助`：查看当前群可用指令。
- `@bot 绑定 <game_key> <凭证>`：GM 将网页游戏绑定到群聊。
- `@bot 邀请`：发送网页加入链接和新玩家教程卡。
- `@bot 新建角色` / `@bot 车卡`：在群里发送建卡入口。
- `@bot AI车卡`：AI 辅助生成角色草稿，私聊确认后发到群里公示。
- `@bot 加入 角色名`：认领已有角色（未认领或 AI 托管席位会自动交回真人控制）。
- `@bot .r 1d20+2 感知` / `@bot 掷骰 2d6`：自由掷骰并同步记录到当前对局；不带表达式直接发 `@bot 掷骰` 时，若有待你完成的检定会直接响应首项，否则说明自动检定流程。
- `@bot 待掷骰` / `@bot 投检定 [序号]`：查看或完成 GM 发起的手动检定；网页端 GM 发起检定时也会通过 SSE 实时推送到群聊。
- `@bot 说 <台词>` / `@bot 场外 <内容>`：发表角色内台词（IC）或场外讨论（OOC），不消耗本轮行动，并与网页端双向实时同步。
- `@bot 询问 <问题>`：向 KP 进行桌外询问；只使用公开剧情、规则和该角色已知信息，不提交行动、不推进剧情、不触发检定，也不消耗本轮行动。英文对局使用 `@bot ask kp <question>` 或 `@bot ask: <question>`；普通 `ask the guard ...` 仍是角色行动。
- `@bot 前情`：查看前情提要和最近回合。
- `@bot 地图`：查看当前场景和地点连接。
- `@bot 状态` / `@bot 加点` / `@bot 加 <属性> <数值>`：查看角色摘要或分配升级属性点。
- `@bot 感知`：私聊查看角色专属感知。
- `@bot 支付` / `@bot 确认支付 [序号]` / `@bot 拒绝支付 [序号]`：查看并处理待确认经济提案。
- `@bot 幸运` / `@bot 不用幸运`：检定失败且可消耗幸运时改为成功或保留失败。
- `@bot 推进` / `@bot 下一轮`：GM 或授权账号强制推进当前回合。
- `@bot 托管 <角色名>` / `@bot 取消托管 <角色名>`：GM 将角色交给服务器 AI 托管或交回真人。
- `@bot gm <指令>` / `@bot 回滚`：GM 执行数值修正、复活、私密叙事指令，或回滚上一轮。
- `@bot 暂离` / `@bot 回来`：临时下线不阻塞回合。
- `@bot <自然语言行动>`：提交角色行动。

## 插件与隐私

**系统 → 插件**把已安装插件、插件市场、内容包浏览、主题与皮肤、插件工具和声明式 UI 扩展放在同一组页签中（纯数据冒险模组与素材内容包的主入口在 **内容 → 内容包**）。进入 **系统 → 插件 → 市场** 可以浏览和安装社区插件。插件由作者通过 GitHub Release 发布；安装和更新都需要用户确认，插件申请运行外部进程或扩大权限时会额外提示风险。本地或私下分享的插件也可以在顶栏点击「安装本地插件包」通过 `.dfplugin` 文件安装。

在 **内容 → 内容包** 中可查看已安装包的更新提示，打开详情核对来源，再确认更新。含 `mechanics` 的包安装后默认停用。启用时请核对来源和 `mechanics.execute` 权限，确认后宿主才会运行沙箱代码。缺少 `wasmtime` 时无法启用这类包，普通静态包不受影响。

4.0.0 起市场支持 v3 全样式主题。安装并启用主题插件后，可在 **系统 → 插件 → 主题与皮肤** 或 **系统 → 设置 → 外观与语言** 选择；`theme.style` 是高信任权限，市场会单独标注，主题更新只提示、不自动替换。详见[用户手册](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/guide.md#主题与外观)。

DiceFrame Hub 为插件市场提供审核信息、版本状态、下载/评分统计和详情。Hub 暂时不可用时，已安装插件和本地游戏不受影响。匿名使用统计默认关闭，可以在 **系统 → 设置 → 安全与隐私** 中的「DiceFrame Hub 与隐私」管理。

如果当前版本提供「第三方商店」，可在 **内容 → 内容包 → 第三方商店** 添加目录。请查看[开店与订阅指南](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/community-store.md)。

如果你想开发或发布插件，请阅读[插件开发指南](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/plugin-development.md)和[插件索引与审核规则](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/plugin-registry.md)。
