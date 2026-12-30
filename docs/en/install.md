# Install DiceFrame

English | [简体中文](../zh/install.md) · [Documentation](../README.md)

Choose an installation below, then follow [First game](content-and-play.md#first-game). Before upgrading, read [application updates](updates.md), including the [AI configuration contract](updates.md#ai-configuration-contract).

## Mobile App

On a 64-bit ARM device (`arm64-v8a`) running Android 8.0 or later, open the [stable Android release](https://github.com/diceframe/diceframe-android/releases/latest). Download the `.apk` file under **Assets** and install it.

Use the built-in engine to host a game on your phone. To continue a game on your computer, keep DiceFrame running there, open the app’s Control Center and connect to the remote host using an address your phone can reach. Remote games stay on the server.

To keep playing after turning off your computer, check that both devices support **System → Settings → Cross-Device Handoff**. Transfer the latest save to your phone using an offline package, a direct LAN connection or WebDAV. Transfer it back before resuming on the computer to avoid conflicting changes.

For source code and Android-specific issues, see [diceframe-android](https://github.com/diceframe/diceframe-android).

## Windows Portable

Download the latest `DiceFrame-vX.Y.Z-windows-portable.zip` from [Releases](https://github.com/diceframe/diceframe/releases/latest), extract it, and run `DiceFrame.exe`. Open **System → Settings → Model API**, pick a built-in preset or add an AI provider with its name, API format, Base URL, API key, and model catalog, then open **System → Settings → Model Routing** to assign the main model, check planner, fallbacks, embedding, TTS, ASR, and image-generation roles.

Windows x64 installer and portable releases, and official linux/amd64 Docker releases, include CPU inference for local embeddings. In the embedding card under **System → Settings → Model Routing**, select **DiceFrame local model** and click **Download and enable** (a **Custom model mirror / download URL** field is available when the default host is unreachable; every file is still verified against official SHA-256 hashes). DiceFrame tests inference before switching to the model.

Local Kokoro speech weights (about 180 MB) and the sherpa-onnx runtime are not bundled in installers or images. Under **System → Settings → Model Routing** (or **System → Settings → Voice & Narration**), switch the TTS role to Local Offline Multi-Voice (Kokoro · On-Demand) and download the model first (custom mirror / GitHub Release base URLs are supported). If Runtime needed appears afterwards, select Install offline runtime. The button works in Windows installer, portable, and managed Docker builds, where the runtime is installed into the container runtime; source installs can instead run `pip install sherpa-onnx` in the matching Python environment as shown in the card. See [Optional voice features](https://github.com/diceframe/diceframe-content/blob/main/docs/en/voice.md) for the full steps. If the model cannot be downloaded directly, zip the official files (`model.int8.onnx`, `voices.bin`, `tokens.txt`, `lexicon-us-en.txt`, `lexicon-zh.txt`, and the whole `espeak-ng-data/` directory) and select **Install from local ZIP** on the local voice card. Files may sit at the archive root or under a single folder; the server verifies the pinned SHA-256 for every file before replacing the existing model atomically.

Windows portable builds can check for and apply updates (as well as frontend UI bundle hot updates) from **System → Settings → About & Maintenance**.

You can also download the installer, `DiceFrame-vX.Y.Z-windows-setup.exe`. It installs for the current user into `%LOCALAPPDATA%\Programs\DiceFrame` without administrator rights, creates Start menu and desktop shortcuts, and can be removed from **Settings → Apps** (saves and settings are kept by default). On a fresh install it looks for an existing portable copy on the desktop and in Downloads and Documents, and can copy that copy's `data` folder; the portable copy is left untouched. The installed and portable versions are the same program and update the same way; running a newer setup over the installation upgrades it too. The installer is not code-signed, so Windows may show "Windows protected your PC" the first time; choose **More info → Run anyway**.

`DiceFrame.exe` opens DiceFrame in its own window using the Microsoft Edge WebView2 runtime that ships with Windows 11 and nearly all Windows 10 installations. Once the window is open the console closes and launcher messages go to `logs/launcher.log`; on first launch the initial access password is filled in for you. Closing the window stops DiceFrame. Without WebView2 the launcher falls back to your default browser and keeps the console; run `DiceFrame.exe --browser` to always use the browser. Other players still join through links in a browser or the mobile app.

## From Source

Requirements:

- Python 3.10+
- Node.js 20.19+ or 22.12+
- An OpenAI-compatible Chat Completions API endpoint

Clone the repository first, or extract a source release:

```bash
git clone https://github.com/diceframe/diceframe.git
```

From source (builds the default V3 frontend into `static-v3/`):

```bash
cd diceframe

cd frontend-v3
npm ci
npm run build
cd ..

pip install -r requirements.txt
python web_server.py
```

Use a virtualenv for these dependencies: `py -3 -m venv .venv` then `.venv\Scripts\activate` on Windows, or `python3 -m venv .venv` then `source .venv/bin/activate` elsewhere. `web_ui.bat` prefers `.venv314` or `.venv` in the repository root and otherwise falls back to the interpreter the `py` launcher picks. Without a virtualenv the dependencies go into the global Python, and if that version has no matching wheels the first start can take several minutes.

For local embeddings in a source install, run `python -m pip install --only-binary=:all: -r requirements-embedding.txt` in the server's virtual environment. `web_ui.bat` can install these components in a supported virtual environment. The source launcher currently checks CPython 3.11–3.14 on Windows x64, Linux x64/ARM64 with glibc 2.28+, and macOS 14+ ARM64.

Once ready, `web_server.py` prints a prominent ready-URL banner at the bottom of the terminal and automatically opens your default browser on standalone desktops (pass `--no-browser` or set `TRPG_NO_BROWSER=1` to disable; Docker, SSH, CI, and headless Linux skip auto-open). The default address is:

```text
http://localhost:18000
```

- **First-run password setup on localhost**: When opening a fresh instance via `http://localhost:18000` (or `127.0.0.1` without proxy forwarding headers) and no `TRPG_ACCESS_TOKEN` is set, the login screen guides you to set your own access password immediately instead of looking up a random token. Remote first access still uses `data/access_token.txt` or `TRPG_ACCESS_TOKEN`.
- **TUN / Fake-IP proxy compatibility**: Public HTTPS domains resolved to `198.18.0.0/15` (RFC 2544 Fake-IP under Clash/Mihomo TUN mode) are handled safely during remote update and mirror checks.

On first launch, add the endpoint and model catalog under **System → Settings → Model API → AI Providers**, then assign the main model, check planner, fallbacks, and optional AI roles under **Model Routing**.

On Windows, `web_ui.bat` can start the Web UI. It checks Python runtime dependencies and automatically builds missing frontend assets before starting `web_server.py`.

## Offline TTS runtime (optional)

Local Kokoro speech (`local-kokoro`) needs the optional sherpa-onnx runtime in addition to the model weights. Use **Install offline runtime** on the local voice card in **System → Settings → Model Routing** (or **Voice & Narration**): a pinned version is installed into `data/runtime/tts/` (`/app/data/runtime/tts` in Docker, inside the data volume, kept across updates), probed, and then switched in atomically. A failed attempt leaves the previous runtime untouched.

- Only that dedicated directory is written; system Python, the bundled Python's `site-packages`, and existing dependencies are never modified.
- PyPI must be reachable and the running Python needs a usable `pip`. The Windows portable package ships an embedded Python without `pip`, so the button explains the limitation; use Edge TTS, or a source/virtualenv deployment with `pip install sherpa-onnx==1.13.8`.
- Verified wheels exist for CPython 3.10–3.13 on Windows, macOS and glibc Linux. Other platforms refuse automatic installation instead of building from source.

## Standalone Web Frontend

If the browser frontend should always use HTTPS while the backend keeps running on a NAS, home machine, or server, build the WebUI separately and deploy it to Cloudflare Pages or another static host:

```bash
cd frontend-v2
npm ci
npm run build:standalone
```

See the [standalone WebUI deployment guide](https://diceframe.com/en/docs?doc=standalone) for Cloudflare Pages settings, backend HTTPS, the CORS allowlist, security guidance, and troubleshooting. Packaged Windows builds, Docker, and the server-served WebUI keep using the default same-origin mode and need no standalone configuration.

## Docker

Run these commands from a cloned repository or extracted source release directory that contains `docker-compose.yml`:

```bash
cp .env.example .env
# edit .env as needed
docker compose pull
docker compose up -d
```

Open:

```text
http://localhost:9876
```

Runtime data is stored in `data/`.

For managed application updates, data retention and rollback, see [application updates](updates.md#direct-docker-upgrades-and-retained-data).

The `latest` image always tracks stable releases. Preview images are published under their explicit version tags and never replace `latest`. To try one, copy the full preview version from GitHub Releases, for example:

```bash
docker pull ghcr.io/diceframe/diceframe:4.0.1-beta.1
# Docker Hub: docker pull falconku/diceframe:4.0.1-beta.1
```

See the [Docker deployment guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/deploy.md) for ports, volumes, secrets, and NapCat networking.

To update a Compose deployment:

```bash
cd /path/to/diceframe
docker compose pull
docker compose up -d
```

If the container was originally started with `docker run`, do not switch to Compose from an arbitrary directory. Recreate it with the original ports, volumes, and environment variables as described in the deployment guide. `no configuration file provided: not found` means the current directory has no Compose file.

## Data And Privacy

Runtime data is stored in:

```text
data/
```

This may include API keys, access tokens, saves, plugin data, logs, and private campaign content. Treat it as your own table notebook: back it up if you need it, and check it before sharing it with anyone.

Custom worlds and rules are stored under `data/templates/`, so copying the complete `data/` directory also carries them to a new installation. User-installed plugin source code is stored under `data/plugin-packages/` and is preserved across application version switches.
