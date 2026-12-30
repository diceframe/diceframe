# 安装 DiceFrame

[English](../en/install.md) | 简体中文 · [文档目录](../README.md)

选择一种安装方式，然后开始[第一局](content-and-play.md#第一局怎么玩)。升级已有安装前，请阅读[应用更新](updates.md)及 [AI 配置契约变更](updates.md#ai-配置契约变更)。

## 移动端 App

在 Android 8.0 及以上的 64 位 ARM 设备（`arm64-v8a`）上，打开[安卓正式版发布页](https://github.com/diceframe/diceframe-android/releases/latest)，在 **Assets** 中下载并安装 `.apk` 文件。

在手机上独立开团，使用内置的本机引擎即可。要继续电脑上的对局，请保持电脑端 DiceFrame 运行，在手机控制中心选择「连接远程主机」，输入手机能访问的服务器地址。远程模式下，存档仍保存在服务器上。

如果希望关掉电脑后在手机上接着玩，请先确认两端都支持 **系统 → 设置 → 跨端接力同步**。选择离线接力包、局域网直连或 WebDAV 中转，把最新进度传到手机。换回电脑前先同步回去，避免两边分别推进同一存档。

安卓端源码和问题反馈见 [diceframe-android](https://github.com/diceframe/diceframe-android)。

## Windows 便携版

普通 Windows 用户建议直接下载便携版：

[前往 Releases 下载最新版](https://github.com/diceframe/diceframe/releases/latest)

下载最新的 `DiceFrame-vX.Y.Z-windows-portable.zip`，解压后运行 `DiceFrame.exe`。首次打开后，先进入 **系统 → 设置 → 模型接口**，在“AI 服务商”中选择内置预设或手动添加服务商名称、API 格式、Base URL、API Key 和可用模型，再进入 **系统 → 设置 → 模型配置** 为主模型、独立检定模型、备用模型、向量记忆、TTS、ASR 和生图选择实际使用的服务商与模型。向量记忆的开关、输入上限、自定义镜像源和连接测试也集中在该页的向量模型卡片中。

Windows 便携版可以在 **系统 → 设置 → 关于与维护** 的版本更新区检查并应用更新，也可在此检查/回滚前端界面资源包。

也可以下载安装版 `DiceFrame-vX.Y.Z-windows-setup.exe`：按当前用户安装到 `%LOCALAPPDATA%\Programs\DiceFrame`，不需要管理员权限，会创建开始菜单和桌面快捷方式，可以在“设置 → 应用”里卸载（卸载时默认保留存档和设置）。全新安装时，安装程序会在桌面、下载和文档里查找现有便携版，并可以把它的 `data` 复制过来；原来的便携版不会被改动。安装版与便携版是同一套程序，更新方式相同，以后直接运行新版安装程序覆盖安装也能升级。安装程序没有代码签名，首次运行时 Windows 可能提示“Windows 已保护你的电脑”，点“更多信息 → 仍要运行”即可。

`DiceFrame.exe` 会把 DiceFrame 开在自己的窗口里（使用系统自带的 Microsoft Edge WebView2；Windows 11 和绝大多数 Windows 10 已经装好）。窗口打开后控制台会自动关闭，启动器日志写入 `logs/launcher.log`；第一次启动会自动带上首次访问密码，不用手动输入。关闭这个窗口就会停止 DiceFrame。系统缺少 WebView2 时会退回到默认浏览器并保留控制台；想一直用浏览器，可以用 `DiceFrame.exe --browser` 启动。其他玩家照常用浏览器或移动端通过链接加入。

## Docker 运行

已安装 Docker 的用户可以直接拉取镜像：

```bash
docker pull ghcr.io/diceframe/diceframe:latest
docker run -d --name diceframe -p 9876:9876 -v ./data:/app/data ghcr.io/diceframe/diceframe:latest
```

打开：

```text
http://localhost:9876
```

Docker 会把运行数据挂载到当前目录的 `data/`。详细说明见 [DiceFrame 部署说明](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/deploy.md)。

托管应用更新与回滚方式见[应用更新](updates.md#docker-直接升级与数据保留)。

NAS 用户可以在 Docker 管理界面搜索 `diceframe` 拉取镜像，或在 [Docker Hub](https://hub.docker.com/r/falconku/diceframe) 查找。

`latest` 只跟随正式版。预览版也会发布 Docker 镜像，但不会覆盖 `latest`；需要体验时请从 GitHub Releases 复制完整预览版本号并显式拉取，例如：

```bash
docker pull ghcr.io/diceframe/diceframe:4.0.1-beta.1
# Docker Hub：docker pull falconku/diceframe:4.0.1-beta.1
```

如果原先使用 Compose 部署，更新命令必须在存放 `docker-compose.yml` 的部署目录执行：

```bash
cd /path/to/diceframe
docker compose pull
docker compose up -d
```

如果原先使用的是上面的 `docker run` 命令，则不能在任意目录改用 Compose 更新；请按部署说明拉取新镜像并用原端口、卷和环境变量重新创建容器。出现 `no configuration file provided: not found`，表示当前目录没有 Compose 配置文件。

## 从源码运行

源码运行适合开发、调试或自己改代码。需要：

- Python 3.10 或更高版本
- Node.js 20.19+，或 22.12+
- 一个兼容 OpenAI Chat Completions API 的模型服务

可以使用 DeepSeek、硅基流动、OpenAI、Anthropic、智谱、Ollama 等服务。只要它提供 OpenAI 兼容或 Anthropic 接口，就可以在 **系统 → 设置 → 模型接口** 里配置。

Windows x64 安装版、便携版和官方 Docker linux/amd64 的发布包内含本地向量推理组件。在 **系统 → 设置 → 模型配置** 的向量模型卡选择“DiceFrame 本地模型”，点击“下载并启用”；默认源不可达时可在卡片内填写「自定义模型镜像 / 下载地址（可选）」（支持自建镜像、HF 镜像或 GitHub Release 基址，所有文件强制校验官方 SHA-256）。系统会先验证模型推理，再切换配置。

本地 Kokoro 离线语音的权重（约 180 MB）和 sherpa-onnx 运行时不随安装包或镜像发布。在 **系统 → 设置 → 模型配置**（或 **系统 → 设置 → 语音与朗读**）把语音模型切到“本地离线多音色（Kokoro · 按需下载）”，先下载模型（同样支持自定义镜像源/GitHub Release 地址）；如果随后显示“待装运行时”，点“一键安装离线运行时”。Windows 安装版、便携版和托管 Docker 都可使用该按钮，Docker 托管版会装入容器运行时；源码运行也可以按卡片提示在对应 Python 环境中手动执行 `pip install sherpa-onnx`。详细步骤见[语音功能](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/voice.md)。如果网络无法直接下载，也可以把官方模型文件（`model.int8.onnx`、`voices.bin`、`tokens.txt`、`lexicon-us-en.txt`、`lexicon-zh.txt` 和整个 `espeak-ng-data/` 目录）打包成 ZIP，在本地语音卡里点“从本地 ZIP 安装”。文件可放在压缩包根目录或单一子目录下，服务端会先校验固定 SHA-256，再原子替换现有模型。

先克隆仓库，或解压源码发布包：

```bash
git clone https://github.com/diceframe/diceframe.git
cd diceframe
```

第一次从 GitHub 克隆后，需要先构建默认前端（`frontend-v3` 输出到 `static-v3/`）：

```bash
cd frontend-v3
npm ci
npm run build
cd ..

pip install -r requirements.txt
python web_server.py
```

建议先建虚拟环境再装依赖：Windows 用 `py -3 -m venv .venv`，再 `.venv\Scripts\activate`；Linux、macOS 用 `python3 -m venv .venv`，再 `source .venv/bin/activate`。`web_ui.bat` 会优先使用仓库根目录下的 `.venv314` 或 `.venv`，其次才是 `py` 启动器挑的解释器；没有虚拟环境时依赖会装进全局 Python，若该版本没有现成 wheel，第一次启动要等好几分钟。

源码运行如需本地向量，可在运行后端的虚拟环境中执行 `python -m pip install --only-binary=:all: -r requirements-embedding.txt`。使用 `web_ui.bat` 时，启动器会在受支持的虚拟环境里补齐这些组件。源码启动器目前识别 CPython 3.11–3.14 的 Windows x64、glibc 2.28+ 的 Linux x64/ARM64 和 macOS 14+ ARM64。

直接运行时会自动读取项目根目录的 `.env`；已经在 PowerShell、服务管理器或 Docker 中设置的环境变量优先级更高。

启动就绪后，控制台末尾会打印醒目的访问地址横幅，独立桌面环境会自动在默认浏览器打开（传入 `--no-browser` 或设置 `TRPG_NO_BROWSER=1` 可关闭自动打开；Docker/SSH/无头 Linux 不会自动打开）。默认地址是：

```text
http://localhost:18000
```

- **本机首次设密**：首次在本机通过 `http://localhost:18000`（或 `127.0.0.1`，不经反向代理）打开且未配置 `TRPG_ACCESS_TOKEN` 时，登录页会直接提示你设定自己的访问密码，设完即进入，无需在终端或文件中查找初始随机码。远程首次访问仍使用 `data/access_token.txt` 或预先设置的 `TRPG_ACCESS_TOKEN`。
- **代理 / TUN 兼容**：使用 Clash / Mihomo 等 TUN 虚拟网卡模式时，HTTPS 公网域名解析到的 `198.18.0.0/15`（RFC 2544 Fake-IP）地址已兼容，不会误报非公网地址拦截。

第一次进入 **系统 → 设置**，先在 **模型接口** 的“AI 服务商”中添加连接信息与模型目录，再到 **模型配置** 分配主模型、备用模型和各项 AI 能力；向量记忆的开关、输入上限和测试与向量模型配置放在一起。

Windows 下也可以双击 `web_ui.bat` 启动；它会检查依赖，并在缺少前端构建产物时自动构建。

## 离线语音运行时（可选）

本地 Kokoro 语音（`local-kokoro`）除了模型权重，还需要可选的 sherpa-onnx 运行时。在 **系统 → 设置 → 模型配置**（或 **语音与朗读**）的本地语音卡里点“一键安装离线运行时”即可：系统按平台固定版本安装到 `data/runtime/tts/`（Docker 下即 `/app/data/runtime/tts`，位于数据卷内，升级后保留），先探活再原子切换，失败时保留原有运行时。

- 只安装到上述独立目录，不会改动系统 Python、内置 Python 的 `site-packages` 或已有依赖。
- 需要网络访问 PyPI，并且当前 Python 有可用的 `pip`；Windows 便携版的内置 Python 不含 `pip`，此时按钮会给出说明，请改用 Edge 在线语音，或改用源码/虚拟环境部署后手动 `pip install sherpa-onnx==1.13.8`。
- 仅 CPython 3.10–3.13 的 Windows、macOS、glibc Linux 有经过验证的轮子；其它平台会直接拒绝自动安装，而不是编译源码。

## 独立部署 Web 前端

如果希望让浏览器前端固定使用 HTTPS、而后端继续运行在 NAS、家用电脑或服务器上，可以把 WebUI 单独构建并部署到 Cloudflare Pages 等静态托管：

```bash
cd frontend-v2
npm ci
npm run build:standalone
```

完整的 Cloudflare Pages 参数、后端 HTTPS、跨域白名单、安全建议与排错步骤见官网的[独立部署 WebUI 指南](https://diceframe.com/docs?doc=standalone)。Windows 便携版、Docker 和服务器自带 WebUI 继续使用默认同源模式，不需要单独配置。

新手玩法、多人流程、群聊命令和状态变动说明见 [DiceFrame 用户手册](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/guide.md)。

## 数据与隐私

运行数据默认放在：

```text
data/
```

这里会包含配置、访问口令、插件运行数据、存档、世界书数据库和记忆数据库。简单说，这里放的是“你的桌子”和“你的记录”。

常见数据位置：

- `data/config.json`：普通配置
- `data/secrets.json`：API key、token 等敏感配置
- `data/access_token.txt`：首次启动时生成的 WebUI 初始口令；忘记密码时可新建 `data/reset_access_password.txt` 写入新密码并重启
- `data/saves/`：游戏存档
- `data/templates/`：运行时规则和世界模板；用户自定义内容会保存在这里，升级时不会被内置模板覆盖
- `data/plugins/`：插件运行数据
- `data/plugin-packages/`：用户安装的插件源码（跨版本保留）
- `data/bot/cards/`：群聊图片卡片缓存

请妥善保管这些文件。备份、迁移服务器或发给别人排查问题时，先确认里面没有 API Key、访问口令、真实群号、私人聊天记录或不想公开的存档。
