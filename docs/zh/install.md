# 安装与多端入口

[English](../en/install.md) | 简体中文 · [文档目录](../README.md)

选择适合你的方式启动 DiceFrame，然后跟着[第一局怎么玩](content-and-play.md#第一局怎么玩)开始跑团。升级已有安装前，请先查看[应用更新](updates.md)及[AI 配置契约变更](updates.md#ai-配置契约变更)。

## 怎么选安装方式？

| 方式 | 适用人群 | 特点 |
| --- | --- | --- |
| **Windows 安装版 / 便携版** | 大多数 Windows 玩家（推荐） | 开箱即用，自带桌面窗口与应用内一键更新，无需装 Python/Node |
| **Android 客户端** | 手机离线单人开团 / 连接家里的服务端 | 支持本机独立运行、远程连接主机与跨端接力同步 |
| **Docker / NAS** | 长期在线服务器、群晖/飞牛/绿联 NAS、Linux | 一条命令部署，数据持久化在 `data/`，支持应用内托管更新 |
| **从源码运行** | 开发者、调试或自定义修改代码 | 需要 Python 3.10+ 与 Node.js 20.19+ / 22.12+ |

---

## Windows 安装版与便携版（推荐）

前往 [GitHub Releases](https://github.com/diceframe/diceframe/releases/latest) 下载任一版本：

- **安装版**（`DiceFrame-vX.Y.Z-windows-setup.exe`）：按当前用户安装到 `%LOCALAPPDATA%\Programs\DiceFrame`，**无需管理员权限**，自动创建桌面与开始菜单快捷方式；可在「设置 → 应用」卸载（默认保留存档与设置）。全新安装时会自动扫描桌面/下载/文档中的旧便携版，并可一键复制其 `data/`（不修改原便携版）。
- **便携版**（`DiceFrame-vX.Y.Z-windows-portable.zip`）：解压后直接双击 `DiceFrame.exe` 运行，全部数据位于同目录 `data/`。

> **首次运行提示**：安装包目前未做商业代码签名，首次打开若出现“Windows 已保护你的电脑”，点击 **更多信息 → 仍要运行** 即可。安装版与便携版底层完全一致，均可在 **系统 → 设置 → 关于与维护** 内一键检查升级、回滚或热更新前端界面。

### 首次启动与配置

1. 双击 `DiceFrame.exe` 启动。程序会自动以系统自带的 Edge WebView2 独立窗口打开并免密登录（关闭窗口即停止服务，启动器日志写入 `logs/launcher.log`）。
2. 进入 **系统 → 设置 → 模型接口**，选择内置预设或手动添加 AI 服务商（名称、API 格式、Base URL、API Key 与模型列表）。
3. 进入 **系统 → 设置 → 模型配置**，为主模型、独立检定模型、备用模型、向量记忆、语音和生图分配对应服务商与模型。

<details>
<summary>高级选项：始终用系统浏览器打开</summary>

系统缺少 WebView2 时会自动退回默认浏览器并保留控制台；如果你习惯始终在浏览器里使用，可通过命令行运行 `DiceFrame.exe --browser`。其他联机玩家仍照常通过浏览器或移动端打开邀请链接加入。

</details>

---

## Android 客户端

适用于 Android 8.0 及以上的 64 位 ARM 设备（`arm64-v8a`）：

1. 打开 [Android 正式版发布页](https://github.com/diceframe/diceframe-android/releases/latest)，在 **Assets** 中下载并安装 `.apk`。
2. **本机离线开团**：直接使用内置引擎独立运行，无需电脑开机。
3. **连接远程主机**：保持电脑/NAS 端 DiceFrame 运行，在手机控制中心选择「连接远程主机」并填入可访问的地址（存档留在服务端）。
4. **跨端接力同步**：确认两端均支持 **系统 → 设置 → 跨端接力同步**，可通过离线接力包、局域网直连或 WebDAV 将进度同步到手机；回到电脑前记得同步回去，避免双端分叉。

源码与移动端问题反馈见 [diceframe/diceframe-android](https://github.com/diceframe/diceframe-android)。

---

## Docker / NAS 部署

已安装 Docker 的环境可直接拉取并启动官方镜像：

```bash
docker pull ghcr.io/diceframe/diceframe:latest
docker run -d --name diceframe -p 9876:9876 -v ./data:/app/data ghcr.io/diceframe/diceframe:latest
```

启动后访问 `http://localhost:9876`，所有运行数据持久化挂载在当前目录的 `data/`。

- **NAS 面板用户**：可在 Docker 管理界面搜索 `diceframe` 或在 [Docker Hub](https://hub.docker.com/r/falconku/diceframe) 拉取 `falconku/diceframe:latest`。
- **Compose 更新**：若最初通过 `docker-compose.yml` 部署，请在存放该文件的目录执行 `docker compose pull && docker compose up -d`（切勿在无配置文件目录或原 `docker run` 容器上混用 Compose 命令）。
- **预览版镜像**：`latest` 只跟随正式版；如需体验预览版，请从 Releases 复制完整版本标签显式拉取（如 `ghcr.io/diceframe/diceframe:5.1.0-beta.1`）。

完整的端口、环境变量、反代与 NapCat 组网说明见 [Docker 部署教程](https://diceframe.com/docs/docker)，应用内托管升级与回滚见 [应用更新](updates.md#docker-直接升级与数据保留)。

---

## 从源码运行

适合开发、调试或自行修改代码。基础依赖：

- **Python** 3.10+
- **Node.js** 20.19+ 或 22.12+
- 兼容 OpenAI Chat Completions 或 Anthropic 接口的模型服务（如 DeepSeek、硅基流动、OpenAI、Anthropic、智谱、Ollama 等）

### 快速启动步骤

```bash
git clone https://github.com/diceframe/diceframe.git
cd diceframe

# 1. 构建默认 V3 前端（输出至 static-v3/）
cd frontend-v3
npm ci && npm run build
cd ..

# 2. 创建虚拟环境并安装 Python 依赖（强烈推荐）
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 3. 启动服务（默认地址 http://localhost:18000）
python web_server.py
```

- **Windows 快捷脚本**：双击根目录 `web_ui.bat` 会自动优先使用 `.venv314` / `.venv`、检查依赖并在缺少构建产物时自动构建前端。
- **本机首次设密**：在本机直接访问 `http://localhost:18000`（未设置 `TRPG_ACCESS_TOKEN` 且不经反代）时，登录页会引导你直接设定自己的访问密码；远程首次访问仍使用 `data/access_token.txt` 或环境变量 `TRPG_ACCESS_TOKEN`。
- **自动打开与环境变量**：独立桌面启动就绪后会自动打开浏览器（传 `--no-browser` 或 `TRPG_NO_BROWSER=1` 可关闭；Docker/SSH/无头 Linux 自动跳过）。程序自动读取根目录 `.env`，系统环境变量优先级更高。
- **代理 / TUN 兼容**：使用 Clash / Mihomo 等 TUN 模式时，已兼容 `198.18.0.0/15`（RFC 2544 Fake-IP）解析结果，不会误报非公网地址拦截。

---

## 本地离线向量与离线语音（可选）

### 本地向量记忆（Embedding）

- **Windows x64（安装版/便携版）与官方 Docker linux/amd64**：已内置本地向量推理引擎。在 **系统 → 设置 → 模型配置** 的向量卡中选择 **DiceFrame 本地模型** → 点击 **下载并启用** 即可（支持自定义镜像地址，强制校验官方 SHA-256，并在验证推理通过后再切换）。
- **源码运行**：在后端虚拟环境中执行 `python -m pip install --only-binary=:all: -r requirements-embedding.txt`（支持 CPython 3.11–3.14 Windows x64、glibc 2.28+ Linux x64/ARM64、macOS 14+ ARM64）。

### 内置离线语音（Kokoro · 103 说话人）

权重（约 180 MB）与 `sherpa-onnx` 运行时不随安装包预装，按需一键启用：

1. 在 **系统 → 设置 → 模型配置**（或 **语音与朗读**）将语音模型切为 **本地离线多音色（Kokoro · 按需下载）**。
2. 点击 **下载离线语音模型**（支持自定义镜像源或 GitHub Release 基址，逐文件校验官方 SHA-256）。
3. 若卡片显示“待装运行时”，点击 **一键安装离线运行时**，系统会将固定版本的 `sherpa-onnx` 装入独立的 `data/runtime/tts/` 目录（Docker 持久化在数据卷内，不改动系统 Python），探活通过后原子生效。

详细音色分配、ASR 语音输入与排障见 [语音与朗读指南](https://diceframe.com/docs/voice)。

<details>
<summary>离线环境：从本地 ZIP 安装 Kokoro 与运行环境说明</summary>

- **纯离线导入**：将官方文件（`model.int8.onnx`、`voices.bin`、`tokens.txt`、`lexicon-us-en.txt`、`lexicon-zh.txt` 以及完整的 `espeak-ng-data/` 目录）打成 ZIP（位于根目录或单一子目录下均可），在本地语音卡点击 **从本地 ZIP 安装**，服务端校验 SHA-256 后原子替换。
- **运行环境说明**：自动安装仅支持 CPython 3.10–3.13 的 Windows、macOS 与 glibc Linux；若 Windows 便携版的内置 Python 不含 `pip`，按钮会明确提示，此时可改用 Edge 在线语音或源码虚拟环境运行 `pip install sherpa-onnx==1.13.8`。

</details>

---

## 独立部署 Web 前端（可选）

如果希望将前端托管到 Cloudflare Pages 等静态 HTTPS 站点、后端留在家里/NAS 运行，请参考 [独立部署 WebUI 指南](https://diceframe.com/docs/standalone)。普通 Windows、Docker 与源码同源部署无需此步骤。

---

## 数据目录与隐私

所有运行数据默认保存在 `data/` 目录中（即“你的桌子与全部记录”）：

| 路径 | 说明 |
| --- | --- |
| `data/config.json` | 常规配置（模型路由、界面与游玩默认设置） |
| `data/secrets.json` | API Key、Token 等敏感凭据 |
| `data/access_token.txt` | 首次启动初始口令（忘密可新建 `data/reset_access_password.txt` 写入新密码后重启） |
| `data/saves/` | 游戏存档与对局记录 |
| `data/templates/` | 用户自定义规则与世界模板（升级时不会被内置模板覆盖） |
| `data/plugin-packages/` | 用户安装的插件源码（跨版本保留） |
| `data/plugins/` | 插件运行数据 |
| `data/bot/cards/` | 群聊图片卡片缓存 |

> **安全提醒**：备份、迁移或向外发送排查资料前，请先确认未包含 API Key、访问口令、真实群号、私人聊天记录或不愿公开的存档。
