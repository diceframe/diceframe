# Documentation map

Start here when developing or using DiceFrame. The source in the checked-out revision and its architecture documents describe current behavior. All player-facing guides under `docs/{zh,en}/` are strictly 1:1 bilingual and verified by `tests/test_docs_hygiene.py`.

## Current contracts (developers & creators)

- Architecture: [English](ARCHITECTURE_EN.md) · [简体中文](ARCHITECTURE_CN.md)
- [Engineering rules](ENGINEERING_RULES.md): ownership, authority, data, extensions and contract testing
- [Frontend V3 collaboration spec](FRONTEND_V3_COLLABORATION_SPEC.md) · [Design system](../frontend-v3/DESIGN_SYSTEM.md)
- [Accepted architecture decisions (ADRs)](adr/README.md): why durable boundaries were chosen
- Plugin & store contracts: [Extending (EN)](plugins/EXTENDING_EN.md) · [扩展指南 (简体中文)](plugins/EXTENDING_CN.md) · [Mechanics ABI (EN)](plugins/MECHANICS_ABI_EN.md) · [机制沙箱 ABI (简体中文)](plugins/MECHANICS_ABI_CN.md) · [Views contract (EN)](plugins/VIEWS_CONTRACT_EN.md) · [声明式视图契约 (简体中文)](plugins/VIEWS_CONTRACT_CN.md) · [Community store v1](plugins/COMMUNITY_STORE_V1.md) · [Store interactions v1](plugins/STORE_INTERACTIONS_V1.md)
- Content & adventure contracts: [Adventure bundle (EN)](adventures/ADVENTURE_BUNDLE_EN.md) · [冒险包格式 (简体中文)](adventures/ADVENTURE_BUNDLE_CN.md) · [Lorebook adapter](LOREBOOK_ADAPTER_GUIDE.md) · [Content synchronization](content-sync/CONTRACT.md) · [Scene images contract (简体中文)](content-sync/SCENE_IMAGES_CONTRACT_CN.md) · Reference fixture: [starter-adventure](../plugins/examples/starter-adventure/README.md)
- Ruleset runtime: [Contract ledger](rulesets/CONTRACT_LEDGER.md) · [Remote event bridge](RULESET_REMOTE_EVENT_BRIDGE.md) · [D&D 2024 automation coverage](rulesets/dnd2024/AUTOMATION_COVERAGE.md)

## User guides (version-bound in this repository)

| Topic | English | 简体中文 |
| --- | --- | --- |
| Installation and privacy | [Install](en/install.md) | [安装](zh/install.md) |
| AI and interface settings | [Guide](en/ai-settings.md) | [指南](zh/ai-settings.md) |
| Content, lorebooks, modules and play | [Guide](en/content-and-play.md) | [指南](zh/content-and-play.md) |
| Character dialogue mode | [Guide](en/character-dialogue.md) | [指南](zh/character-dialogue.md) |
| Rules and dice | [Guide](en/rules-and-dice.md) | [指南](zh/rules-and-dice.md) |
| Story plans, skill development and finales | [Guide](en/run-story-and-finale.md) | [指南](zh/run-story-and-finale.md) |
| Resource recovery and intermissions | [Guide](en/resource-recovery.md) | [指南](zh/resource-recovery.md) |
| Plugins and chat adapters | [Plugins](en/plugins.md) | [插件与群聊](zh/plugins.md) |
| Player Direct Connect (experimental) | [Guide](en/direct-connect.md) | [指南](zh/direct-connect.md) |
| Updates and recovery | [Guide](en/updates.md) | [指南](zh/updates.md) |
| Translation maintenance | [Policy](en/translations.md) | [政策](zh/translations.md) |

## Public manuals & ecosystem guides (`diceframe-content` / website)

| Topic | English | 简体中文 |
| --- | --- | --- |
| User guide | [User guide](https://diceframe.com/en/docs/guide) | [用户手册](https://diceframe.com/docs/guide) |
| Optional voice features (built-in Kokoro / ASR) | [Voice](https://diceframe.com/en/docs/voice) | [语音](https://diceframe.com/docs/voice) |
| Docker deployment | [Docker deployment](https://diceframe.com/en/docs/docker) | [Docker 部署](https://diceframe.com/docs/docker) |
| Standalone WebUI | [Standalone WebUI](https://diceframe.com/en/docs/standalone) | [独立部署 WebUI](https://diceframe.com/docs/standalone) |
| Plugin development | [Plugin development](https://diceframe.com/en/docs/plugin-dev) | [插件开发](https://diceframe.com/docs/plugin-dev) |
| Content Pack V2 format, localization and migration | [Content Pack V2](https://diceframe.com/en/docs/content-pack-v2) | [Content Pack V2](https://diceframe.com/docs/content-pack-v2) |
| Plugin index and review | [Plugin registry](https://diceframe.com/en/docs/plugin-registry) | [插件索引与审核](https://diceframe.com/docs/plugin-registry) |
| Community stores | [Open a community store](https://diceframe.com/en/docs/community-store) | [社区集市架设指南](https://diceframe.com/docs/community-store) |
| Bot Bridge core | [Bot Bridge Core](https://diceframe.com/en/docs/bot-bridge) | [Bot Bridge 核心](https://diceframe.com/docs/bot-bridge) |
| Publishing voice presets (advanced) | [Voice presets](https://diceframe.com/en/docs/voice-pack-publishing) | [发布音色预设](https://diceframe.com/docs/voice-pack-publishing) |

## Contributing / 交流与反馈

Bug reports and feature requests belong in [GitHub Issues](https://github.com/diceframe/diceframe/issues). Code and documentation contributions should use a Pull Request after reading [CONTRIBUTING.md](../CONTRIBUTING.md).

GitHub maintains the [Contributors](https://github.com/diceframe/diceframe/graphs/contributors) page from commit history. It may include CI, release, and coding-assistant bot accounts; those records are kept accurate and are not intended to be a manually curated list of human developers.

问题反馈和改进建议请优先通过 [GitHub Issues](https://github.com/diceframe/diceframe/issues) 提交，代码贡献欢迎发起 PR。提交前请阅读 [贡献指南](../CONTRIBUTING.md)。

QQ 交流群：1060613588

贡献规则和本地验证方式见 [CONTRIBUTING.md](../CONTRIBUTING.md)。

## Project structure / 项目结构

```text
.
├── web_server.py          # WebUI 服务入口
├── scripts/               # 维护检查和开发调试脚本
├── frontend-v3/           # Vue 3 + TypeScript 默认前端源码（V3）
├── static-v3/             # 默认前端构建输出目录（/）
├── frontend-v2/           # 旧版前端冻结源码（/legacy/ 临时兼容）
├── static-v2/             # 旧版前端构建输出目录（/legacy/）
├── src/
│   ├── engine/            # 游戏状态、骰子、战斗、剧情追踪
│   ├── commands/          # 回合处理、标签解析、状态应用
│   ├── generation/        # 世界、规则、角色生成
│   ├── lorebook/          # 世界书存储与匹配
│   ├── memory/            # 长期记忆、摘要、embedding
│   ├── rules/             # JSON 规则系统
│   ├── webui/             # HTTP API、routes、services
│   └── bots/              # 聊天桥接共享底座：bridge_core/ 与 onebot/
├── plugins/               # 内置/示例插件（用户安装的插件在 data/plugin-packages/）
├── prompts/               # GM 系统提示词
├── templates/             # 内置规则和世界模板
└── docs/                  # 版本绑定双语指南（docs/{zh,en}/）与开发者契约；公开手册见 diceframe-content
```

## License

This project is licensed under the [GNU Affero General Public License v3.0](../LICENSE).

本项目采用 [GNU Affero General Public License v3.0](../LICENSE) 授权。

## Documentation ownership and hygiene rules

This repository owns version-bound configuration, feature behavior and extension contracts. The public [documentation repository](https://github.com/diceframe/diceframe-content/tree/main/docs) owns everyday user manuals, deployment and plugin ecosystem guides. The website ([diceframe.com](https://diceframe.com/docs/guide)) renders both repositories live without duplicating markdown.

1. **Whitelist layout**: all user guides in this repository live strictly under `docs/{zh,en}/<kebab-case>.md` in 1:1 bilingual pairs and must be registered in this map and `src/webui/assistant_knowledge.py`. Do not create new `docs/user/` directories or root-level `*_CN.md` user guides.
2. **Merge instead of fragmenting**: add small features and troubleshooting notes to the owning topic guide (e.g. `content-and-play.md`, `ai-settings.md`) instead of creating tiny standalone files.
3. **Cross-repo merge order**: when adding cross-repo documentation links, merge `diceframe-content` first, register the route in `diceframe-site/src/docs/documents.ts` second, and link from `diceframe` last.
4. **Canonical links only**: link to `https://diceframe.com/docs/<id>` (or `/en/docs/<id>`), never legacy `?doc=` query strings.
5. **Internal notes stay out**: [internal/README.md](internal/README.md) defines the quarantine boundary for maintainer scratch work. Never link internal drafts from user guides, the website, `diceframe-content`, or new source comments.
