# DiceFrame v5.0.6

5.0.6 修复了多人游玩的实时同步、剧情回滚、AI 建卡语言和新版界面的几处问题，并补充了 D&D 2024 的休息、施法与装备规则。

## 中文

### 多人游玩与界面

- 修复普通席位偶尔收不到新行动和骰子结果的问题。连接遗漏实时更新时，页面会从房间状态补齐。
- 回滚回合时同步恢复剧情摘要、记忆和相关状态，使其与回滚后的进度一致。
- 改进新版界面中重叠弹窗、角色卡最近使用排序和更新提示。

### 语言修复

- 修复在角色页使用 AI 建卡时，人物描述和背景故事偶尔生成成其他语言的问题。生成会跟随当前界面语言，未指定语言的独立建卡请求会参考浏览器语言。
- AI 生成、助手回复和内容包导出按各自选择的语言处理。日语、德语和俄语缺少单条界面翻译时，该条文案回退到英文。

### D&D 2024

- 队伍可以投票决定休息。每个角色按自己的用时结算，精灵可以通过 4 小时出神完成长休，并免疫魔法睡眠。
- 新增龙裔吐息和半身人幸运的战斗结算。活化死尸、创造不死生物和遗体防腐可选择战场上的遗骸。
- 更新魔法法杖、护腕、靴子和特殊武器的装备效果，增加 54 件可用于查阅的魔法物品。

### 内容包与升级

- 内容包创作者可以为自定义实体声明结构，并在导入和校验时检查字段与引用。
- 升级前请停止运行中的实例并备份完整的 `data/` 目录。稳定版 Docker 镜像提供 `5.0.6` 和 `latest` 两个标签。

## English

### Multiplayer and interface

- Fixed a live sync issue that could leave a regular player seat missing actions and dice rolls. The play page catches up from room state when it misses a live update.
- Rolling back a round now restores the story recap, memory, and related state to match the restored progress.
- Improved overlapping dialogs, recently used character sorting, and update prompts in the new interface.

### Language fixes

- Fixed AI character creation on the Characters page sometimes producing descriptions and backstories in a different language. It follows the current interface language. Standalone requests without an explicit language use the browser language preference.
- AI generation, assistant replies, and content pack exports use the language selected for each task. Individual missing Japanese, German, and Russian interface strings fall back to English.

### D&D 2024

- Parties can vote on rests. Each character finishes on their own schedule. Elves can finish a Long Rest after four hours of Trance and are immune to magical sleep.
- Added combat resolution for Dragonborn Breath Weapon and Halfling Luck. Animate Dead, Create Undead, and Gentle Repose can target remains on the battlefield.
- Updated the equipment effects of magic staves, bracers, boots, and special weapons, and added 54 reference magic items.

### Content packs and upgrading

- Content pack authors can declare schemas for custom entities. Imports and validation check their fields and references.
- Stop the running instance and back up the entire `data/` folder before upgrading. Stable Docker images are available under the `5.0.6` and `latest` tags.

## Downloads

- **Windows 安装包 / Installer** · `DiceFrame-v5.0.6-windows-setup.exe`（按当前用户安装 / Installs for the current user）
- **Windows 便携版 / Portable** · `DiceFrame-v5.0.6-windows-portable.zip`（解压运行 / Extract and run）
- **托管 Docker 更新包 / Managed Docker update** · `DiceFrame-v5.0.6-docker-update-linux-amd64.zip`（用于应用内更新 Docker 部署 / For in-app updates of Docker deployments）
- **源码包 / Source package** · `DiceFrame-v5.0.6-windows.zip`（从源码运行或自行构建 / Run from source or build locally）
- **校验和 / Checksums** · `SHA256SUMS`（核对下载的文件 / Verify the downloaded files）
