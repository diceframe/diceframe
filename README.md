<p align="center">
  <img src="docs/assets/diceframe-logo.svg" width="96" height="96" alt="DiceFrame Logo">
</p>
<h1 align="center">DiceFrame</h1>
<p align="center">English | <a href="README_zh-CN.md">简体中文</a></p>
<p align="center"><a href="https://github.com/diceframe/diceframe/stargazers"><img src="https://img.shields.io/github/stars/diceframe/diceframe?style=flat-square&logo=github&label=Stars" alt="GitHub Stars"></a> <a href="https://github.com/diceframe/diceframe/releases"><img src="https://img.shields.io/github/v/release/diceframe/diceframe?style=flat-square&logo=github&label=Release" alt="GitHub Release"></a> <a href="https://github.com/diceframe/diceframe-android/releases"><img src="https://img.shields.io/github/v/release/diceframe/diceframe-android?style=flat-square&logo=android&label=Android" alt="Android Release"></a> <a href="https://github.com/diceframe/diceframe/blob/main/LICENSE"><img src="https://img.shields.io/github/license/diceframe/diceframe?style=flat-square&logo=github&label=License" alt="License"></a></p>

![DiceFrame Web UI preview](docs/assets/diceframe-readme-hero.jpg)

DiceFrame is a self-hostable **AI tabletop RPG engine** supporting **D&D / CoC / custom rules** with a **multiplayer Web UI**.

![A play round in light mode: type an action and receive the GM reply](docs/assets/diceframe-play-round.gif)
*A play round in the new light-mode interface.*

## Features

- Play solo or with friends in a browser, with invitations and shared game state.
- Describe actions naturally; rules handle automatic dice checks and character state.
- Build worlds, lorebooks and adventures, or import scripts, PDFs and supported modules.
- Reuse character cards and create worlds, rules and characters with AI assistance.
- Keep long campaigns with summaries, optional memory recall and text-to-speech.
- Add plugins and chat bots; use the owner-only DF Agent for reviewed operations.

## Quick start

<details>
<summary>Windows portable</summary>

Download the installer `DiceFrame-vX.Y.Z-windows-setup.exe` (no administrator rights needed) or the portable `DiceFrame-vX.Y.Z-windows-portable.zip` (extract it and run `DiceFrame.exe`) from [Releases](https://github.com/diceframe/diceframe/releases/latest).
Add a provider under **System → Settings → Model API**, then assign the main model under **Model Routing**. [Installation details](docs/en/install.md#windows-portable) · [First game](docs/en/content-and-play.md#first-game)

</details>
<details>
<summary>Android app</summary>

Run DiceFrame offline on your phone or connect to a self-hosted server.
Download the latest stable or preview APK from [Android Releases](https://github.com/diceframe/diceframe-android/releases). Source code, native features and issue tracking live in [diceframe/diceframe-android](https://github.com/diceframe/diceframe-android).

</details>
<details>
<summary>Docker</summary>

From a [cloned repository](https://github.com/diceframe/diceframe) or extracted source release containing `docker-compose.yml`:

```bash
cp .env.example .env
# edit .env as needed
docker compose pull
docker compose up -d
```

Open <http://localhost:9876>, then configure your provider and model in Settings. Data stays in `data/`. [Docker details and updates](docs/en/install.md#docker)

</details>
<details>
<summary>From source</summary>

Requires Python 3.10+, Node.js 20.19+ or 22.12+, and an OpenAI-compatible Chat Completions endpoint.

```bash
git clone https://github.com/diceframe/diceframe.git
cd diceframe/frontend-v3
npm ci && npm run build
cd ..
pip install -r requirements.txt
python web_server.py
```

Open <http://localhost:18000>, then configure your provider and model in Settings. [Source and standalone frontend details](docs/en/install.md#from-source)

</details>

## Documentation

Browse the full online documentation at [diceframe.com/en/docs/guide](https://diceframe.com/en/docs/guide) ([简体中文](https://diceframe.com/docs/guide)), or jump directly to a topic:

| Topic | English | 中文 |
|-------|---------|------|
| User guide | [User guide](https://diceframe.com/en/docs/guide) | [用户手册](https://diceframe.com/docs/guide) |
| Installation & privacy | [Installation](docs/en/install.md) | [安装指南](docs/zh/install.md) |
| Content, lorebooks & play | [Content and play](docs/en/content-and-play.md) | [内容、角色与游玩](docs/zh/content-and-play.md) |
| AI & interface settings | [AI and interface settings](docs/en/ai-settings.md) | [AI 与界面设置](docs/zh/ai-settings.md) |
| Optional voice (built-in Kokoro / ASR) | [Voice features](https://diceframe.com/en/docs/voice) | [语音功能](https://diceframe.com/docs/voice) |
| Rules and dice | [Rules and dice](docs/en/rules-and-dice.md) | [规则与骰子](docs/zh/rules-and-dice.md) |
| Story plans & finales | [Story plans and finales](docs/en/run-story-and-finale.md) | [剧情计划与结团](docs/zh/run-story-and-finale.md) |
| Docker deployment | [Docker deployment](https://diceframe.com/en/docs/docker) | [Docker 部署](https://diceframe.com/docs/docker) |
| Standalone WebUI | [Standalone WebUI](https://diceframe.com/en/docs/standalone) | [独立部署 WebUI](https://diceframe.com/docs/standalone) |
| Application updates | [Application updates](docs/en/updates.md) | [应用更新](docs/zh/updates.md) |
| Plugins, stores & chat bots | [Plugin development](https://diceframe.com/en/docs/plugin-dev) · [Registry](https://diceframe.com/en/docs/plugin-registry) · [Community store](https://diceframe.com/en/docs/community-store) | [插件开发](https://diceframe.com/docs/plugin-dev) · [索引与审核](https://diceframe.com/docs/plugin-registry) · [社区商店](https://diceframe.com/docs/community-store) |
| Player Direct Connect (experimental) | [Player Direct Connect](docs/en/direct-connect.md) | [玩家直连](docs/zh/direct-connect.md) |
| Translation policy | [Translation policy](docs/en/translations.md) | [翻译维护](docs/zh/translations.md) |

## Acknowledgments

- Thanks to every contributor, and to the players whose feedback shaped DiceFrame.
- Core maintainers and sponsors are honored in the **Special Tribute** section of the [Honors Wall](https://diceframe.com/en/honors).
- DiceFrame Worlds (`/town`) stands on open-source libraries and genre pioneers — full attribution and the clean-room statement live in [Worlds Credits](docs/town/CREDITS.md).
- DiceFrame is [AGPL-3.0](LICENSE); bundled third-party plugin assets keep their own LICENSE / NOTICE files.

[Documentation](docs/README.md) · [Website](https://diceframe.com) · [Issues](https://github.com/diceframe/diceframe/issues) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0](LICENSE)
