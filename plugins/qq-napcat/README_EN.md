# QQ / NapCat Plugin

[中文](README_CN.md) | English

This is the QQ/NapCat chat adapter plugin for DiceFrame, connecting group chats to DiceFrame through a NapCat WebSocket server. Published independently and installable from the Extension Hub; its runtime code (`src/bots/qq/`) ships with this repository and depends on DiceFrame's Bot Bridge core (`bridge_core`). Card rendering reuses the main program's `bridge_core` renderer (requires DiceFrame v2.0.0+).

## Quick Setup (4 Steps)

### Step 1: Enable NapCat WebSocket Server

In NapCat, open **Network Settings → Network Configuration → WebSocket Server**, create and enable a server entry:

- **Host**: `127.0.0.1` when running on the same machine as DiceFrame (or the reachable host IP for Docker / remote setups).
- **Port**: `3001` by default (must match DiceFrame settings).
- **Access Token (`access_token`)**: set a secret token and enter the exact same value in DiceFrame.

### Step 2: Configure & Start in DiceFrame

1. Open **Extension Hub → Installed**, then click **Configure** on `QQ / NapCat`.
2. Fill the 3 core fields under **NapCat Connection**:
   - **Host Address** (e.g. `127.0.0.1`)
   - **Port** (e.g. `3001`)
   - **Access Token** (matching NapCat's `access_token`)
3. Toggle **Enable Adapter**, click **Save**, and click **Restart** after changing tokens or connection ports so the adapter connects immediately.

> The built-in `QQ / NapCat` plugin does **not** require a DiceFrame Bot API Token—the host generates and injects it automatically. Only external bridges (such as MaiBot Bridge) need to copy the service URL and token from **Settings → Bot API**.

### Step 3: Bind a Game to Your Group

1. Create or open a game in DiceFrame.
2. Open the game's **Invite / Multiplayer** dialog and copy the one-time Bot bind command (`bind <game_key> <one-time-code>`).
3. Send it in the target QQ group mentioning the Bot (e.g. `@Bot bind abc123 xyz789`). The one-time code expires immediately once bound.

### Step 4: Claim a Character & Play

- Players claim an existing Web character with `@Bot join CharacterName`, or create one via `@Bot create character` / `@Bot AI character`.
- Submit in-character actions anytime with `@Bot <natural-language action>`.

---

## Common Commands

The Bot follows the bound game's language for help, status, recap, map, payments, character creation, and errors.

| Command | Purpose | Who Can Use |
| --- | --- | --- |
| `@Bot help` | Show available commands | Everyone |
| `@Bot bind <game_key> <code >` | Bind the Web game to this group (code expires on use) | GM |
| `@Bot invite` | Send Web join link + one-image new-player guide | Everyone |
| `@Bot invite @player` / `@Bot invite me` | Keep public link and also attempt DM delivery | Everyone |
| `@Bot create character` | Send character creation guidance & Web entry link | Everyone |
| `@Bot AI character` | Start DM-guided AI character draft (when enabled) | Everyone |
| `@Bot join CharacterName` | Claim an existing Web character | Players |
| `@Bot ask kp <question>` / `@Bot ask: <q>` | Out-of-character table-talk question (no turn consumed) | Claimed seat |
| `@Bot recap` | View public recap and recent turns | Everyone |
| `@Bot map` | View current scene and known location connections | Everyone |
| `@Bot status` | View HP, gold, and inventory summary | Claimed seat |
| `@Bot sense` | Receive recent private character perceptions via DM | Claimed seat |
| `@Bot pay` | Receive pending payment confirmations via DM | Claimed seat |
| `@Bot confirm pay` / `@Bot reject pay` | Accept or reject a pending payment | Claimed seat |
| `@Bot luck` / `@Bot no luck` | Spend Luck for a regular success or keep failure | Claimed seat |
| `@Bot advance` | Force the current round forward | GM / Authorized IDs |
| `@Bot away` / `@Bot back` | Pause/resume participation without blocking the round | Players / GM |
| `@Bot <action>` | Submit a natural-language in-character action | Claimed seat |

---

## Behavior & Configuration Notes

- **Round Progression**: The round advances automatically once every active player submits an action, or when the GM / an authorized account (configured under **GM Permissions → Authorized Advance Users**) runs `@Bot advance`.
- **Chat-Scope Filtering**: Both **Group List** and **Private Chat List** support **Whitelist** and **Blacklist** modes and take effect as soon as IDs are entered (one per line). An empty list imposes no restriction. **Blocked Users** are ignored globally, and **Block Official QQ Bots** is enabled by default.
- **Image-Card Cache**: Temporary card PNGs are stored in `data/bot/cards`, automatically pruned by age/count, and can be cleared immediately via **Clear Card Cache** under **Extension Hub → Installed** without touching saves or character portraits.
- **Bot Extensions**: When a `bot-extension` plugin is installed and enabled, QQ messages pass through shared command, reply, and rendering extensions with automatic fallback to built-in handlers.
