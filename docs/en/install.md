# Installation and Privacy

English | [简体中文](../zh/install.md) · [Documentation](../README.md)

Pick an installation method below, then follow [First game](content-and-play.md#first-game). Before upgrading an existing setup, read [application updates](updates.md) and the [AI configuration contract](updates.md#ai-configuration-contract).

## Which option should I choose?

| Option | Best for | Highlights |
| --- | --- | --- |
| **Windows Installer / Portable** | Most Windows players (recommended) | Zero Python/Node setup, built-in desktop window, in-app one-click updates |
| **Android App** | Offline mobile play or connecting to a home host | Runs locally on-device, connects to remote hosts, supports Cross-Device Handoff |
| **Docker / NAS** | Always-on servers, Synology/NAS, Linux | Single-command deployment, persistent `data/` volume, managed in-app updates |
| **From Source** | Developers, debugging, custom code changes | Requires Python 3.10+ and Node.js 20.19+ / 22.12+ |

---

## Windows Installer & Portable (Recommended)

Download either package from [GitHub Releases](https://github.com/diceframe/diceframe/releases/latest):

- **Installer** (`DiceFrame-vX.Y.Z-windows-setup.exe`): installs for the current user under `%LOCALAPPDATA%\Programs\DiceFrame` with **no administrator rights**, creates Start menu and desktop shortcuts, and uninstalls via **Settings → Apps** (keeping saves and settings by default). On a fresh install it scans Desktop, Downloads, and Documents for an existing portable copy and can copy its `data/` folder without modifying the original.
- **Portable** (`DiceFrame-vX.Y.Z-windows-portable.zip`): extract anywhere and run `DiceFrame.exe`; all data stays in the adjacent `data/` directory.

> **First-run notice**: The Windows installer is not code-signed yet. If SmartScreen shows "Windows protected your PC", select **More info → Run anyway**. Installer and portable builds run the exact same application and both support in-app updates, rollback, and frontend UI bundle hot updates under **System → Settings → About & Maintenance**.

### First launch

1. Run `DiceFrame.exe`. DiceFrame opens in its own window via the system Microsoft Edge WebView2 runtime with automatic first-run login (closing the window stops DiceFrame; launcher logs go to `logs/launcher.log`).
2. Open **System → Settings → Model API** to pick a built-in preset or add an AI provider (name, API format, Base URL, API key, and model catalog).
3. Open **System → Settings → Model Routing** to assign the main model, independent check planner, fallbacks, embeddings, voice, and image generation.

<details>
<summary>Advanced: always open in your default browser</summary>

Without WebView2, the launcher automatically falls back to your default browser and keeps the console window. To always launch in your browser, run `DiceFrame.exe --browser`. Other players still join normally via invite links in a browser or the mobile app.

</details>

---

## Android App

Requires a 64-bit ARM (`arm64-v8a`) device running Android 8.0 or later:

1. Download and install the `.apk` from [Android Releases](https://github.com/diceframe/diceframe-android/releases/latest) under **Assets**.
2. **Offline local host**: run full campaigns directly on your phone with the built-in engine.
3. **Connect to a remote host**: keep DiceFrame running on your PC or NAS, open Control Center on the phone, and enter a reachable server address (saves remain on the server).
4. **Cross-Device Handoff**: when both devices support **System → Settings → Cross-Device Handoff**, transfer the latest save via offline package, direct LAN, or WebDAV—and transfer it back before resuming on desktop to avoid diverging progress.

Source code and Android-specific issues live in [diceframe/diceframe-android](https://github.com/diceframe/diceframe-android).

---

## Docker / NAS

Pull and start the official image:

```bash
docker pull ghcr.io/diceframe/diceframe:latest
docker run -d --name diceframe -p 9876:9876 -v ./data:/app/data ghcr.io/diceframe/diceframe:latest
```

Open `http://localhost:9876`; runtime data persists under `./data/`.

- **NAS users**: search `diceframe` in your container manager or pull `falconku/diceframe:latest` from [Docker Hub](https://hub.docker.com/r/falconku/diceframe).
- **Compose updates**: when deployed via `docker-compose.yml`, run `docker compose pull && docker compose up -d` inside that deployment directory (do not run Compose commands against a container created with `docker run`).
- **Preview tags**: `latest` tracks stable releases only; to test a preview release, pull its explicit tag from GitHub Releases (for example `ghcr.io/diceframe/diceframe:5.1.0-beta.1`).

See [Docker deployment](https://diceframe.com/en/docs/docker) for ports, volumes, reverse proxies, and NapCat networking, and [application updates](updates.md#direct-docker-upgrades-and-retained-data) for managed updates and rollback.

---

## From Source

Best for development, debugging, or modifying code. Requirements:

- **Python** 3.10+
- **Node.js** 20.19+ or 22.12+
- An OpenAI-compatible or Anthropic LLM endpoint (DeepSeek, SiliconFlow, OpenAI, Anthropic, Zhipu, Ollama, etc.)

### Quick start

```bash
git clone https://github.com/diceframe/diceframe.git
cd diceframe

# 1. Build the default V3 frontend into static-v3/
cd frontend-v3
npm ci && npm run build
cd ..

# 2. Create a virtual environment and install Python dependencies (recommended)
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 3. Start the server (default http://localhost:18000)
python web_server.py
```

- **Windows helper script**: `web_ui.bat` automatically prefers `.venv314` / `.venv`, checks dependencies, and builds missing frontend assets before launching.
- **Localhost first-run password**: opening `http://localhost:18000` locally (without proxy headers or `TRPG_ACCESS_TOKEN`) lets you set your own password directly on the login screen. Remote first access still uses `data/access_token.txt` or `TRPG_ACCESS_TOKEN`.
- **Browser auto-open & `.env`**: standalone desktops auto-open the default browser (pass `--no-browser` or set `TRPG_NO_BROWSER=1` to disable; Docker/SSH/headless Linux skip auto-open). `.env` in the repo root is loaded automatically, with process environment variables taking precedence.
- **TUN / Fake-IP proxy compatibility**: public HTTPS domains resolved to `198.18.0.0/15` (RFC 2544 Fake-IP under Clash/Mihomo TUN mode) are handled safely during remote checks.

---

## Optional Local Embeddings & Offline Voice

### Local embeddings

- **Windows x64 (installer/portable) & official Docker linux/amd64**: ship with local CPU embedding inference. Under **System → Settings → Model Routing**, pick **DiceFrame local model** and click **Download and enable** (custom mirror URLs supported; every file is SHA-256 verified and inference is tested before switching).
- **From source**: install into your virtual environment with `python -m pip install --only-binary=:all: -r requirements-embedding.txt` (checked on CPython 3.11–3.14 Windows x64, glibc 2.28+ Linux x64/ARM64, and macOS 14+ ARM64).

### Built-in offline voice (Kokoro · 103 speakers)

Weights (~180 MB) and the `sherpa-onnx` runtime are not bundled in installers or images; enable on demand:

1. Under **System → Settings → Model Routing** (or **Voice & Narration**), switch TTS to **Local Offline Multi-Voice (Kokoro · On-Demand)**.
2. Click **Download offline voice model** (supports custom mirror or GitHub Release base URLs with official SHA-256 verification).
3. If the card shows **Runtime needed**, click **Install offline runtime**. A pinned `sherpa-onnx` wheel is installed into the isolated `data/runtime/tts/` directory (persisted in Docker volumes without touching system Python), probed, and switched atomically.

See [Optional voice features](https://diceframe.com/en/docs/voice) for voice assignment, ASR input, and troubleshooting.

<details>
<summary>Offline ZIP install & runtime compatibility notes</summary>

- **Air-gapped ZIP import**: zip the official files (`model.int8.onnx`, `voices.bin`, `tokens.txt`, `lexicon-us-en.txt`, `lexicon-zh.txt`, and the full `espeak-ng-data/` directory at the archive root or in a single subfolder) and click **Install from local ZIP** on the local voice card. Every file's SHA-256 is verified before atomic replacement.
- **Supported runtimes**: one-click runtime install ships verified wheels for CPython 3.10–3.13 on Windows, macOS, and glibc Linux. Because the Windows portable embedded Python omits `pip`, the button explains the limitation; use Edge TTS or a source virtualenv with `pip install sherpa-onnx==1.13.8`.

</details>

---

## Standalone Web Frontend (Optional)

If you want to host the WebUI on a static HTTPS host such as Cloudflare Pages while keeping the backend on a home PC or NAS, follow the [Standalone WebUI deployment guide](https://diceframe.com/en/docs/standalone). Standard Windows, Docker, and source same-origin deployments need no extra setup.

---

## Data Directory and Privacy

All runtime data is stored under `data/` by default:

| Path | Contents |
| --- | --- |
| `data/config.json` | Standard configuration (model routing, UI & gameplay defaults) |
| `data/secrets.json` | API keys, tokens, and other sensitive credentials |
| `data/access_token.txt` | Initial access password (to reset, write a new password to `data/reset_access_password.txt` and restart) |
| `data/saves/` | Campaign saves and round logs |
| `data/templates/` | Custom rules and world templates (preserved across upgrades) |
| `data/plugin-packages/` | User-installed plugin source code (preserved across version switches) |
| `data/plugins/` | Plugin runtime data |
| `data/bot/cards/` | Chat-bot card image cache |

> **Privacy reminder**: Before backing up, migrating, or sharing troubleshooting logs, verify that no API keys, access tokens, private chat IDs, or personal saves are exposed.
