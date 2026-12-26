# QQ / OneBot Plugin (NapCat · SnowCatQQ · SnowLuma · Lagrange)

[中文](README_CN.md) | English

This is DiceFrame's QQ group chat adapter plugin, built on a universal **OneBot v11 & OneBot v12** driver and **real-time SSE sync**. It supports **NapCat**, **SnowCatQQ**, **SnowLuma**, **Lagrange**, and standard OneBot v11/v12 runtimes over both **Forward WebSocket** and **Reverse WebSocket**.

## Quick Setup (4 Steps)

### Step 1: Configure Your OneBot Runtime

- **NapCat / Lagrange (OneBot v11, Forward WS)**: Enable a WebSocket Server (default host `127.0.0.1`, port `3001`, optional `access_token`).
- **SnowCatQQ / SnowLuma (OneBot v12 default, Forward or Reverse WS)**:
  - **Forward WS**: Enable the OneBot v12 (or v11) WebSocket Server. If your server uses a custom path (e.g. `ws://127.0.0.1:3001/onebot/v12`), enter it in **Full WebSocket URL (Optional)**.
  - **Reverse WS**: Switch **WebSocket Mode** in DiceFrame to **Reverse WebSocket** (default listens on `ws://127.0.0.1:3001/onebot/ws`, also accepting `/`, `/onebot/v11/ws`, and `/onebot/v12/ws`), and point your runtime's reverse WS client to that URL with the same `access_token`.
  - Keep **OneBot Protocol** on **Auto-detect (`auto`)** — the driver automatically adapts between OneBot v12 (`send_message` / `upload_file` / `mention`) and OneBot v11 (`send_group_msg` / `at`).

### Step 2: Configure & Start in DiceFrame

1. Open **Extension Hub → Installed** and click **Configure** on this plugin.
2. Fill in the connection settings under **OneBot Connection** (Sync Mode defaults to **Auto: Real-time SSE + Poll Fallback**).
3. Toggle **Enable Adapter**, click **Save**, and click **Restart** whenever connection settings change.

> The built-in plugin receives its DiceFrame Bot API token automatically from the host.

### Step 3: Bind a Game to Your Group

1. Open your game's **Invite / Multiplayer** dialog and copy the one-time Bot bind command (`bind <game_key> <one-time-code>`).
2. Send `@Bot bind <game_key> <one-time-code>` in the target QQ group.

### Step 4: Claim a Character & Play

- Claim a character with `@Bot join CharacterName` (automatically switches unclaimed/AI seats to human control), or draft one via `@Bot create character` / `@Bot AI character`.
- Submit actions anytime with `@Bot <natural-language action>`.

---

## Common Commands

| Command | Purpose | Who Can Use |
| --- | --- | --- |
| `@Bot help` | Show available commands | Everyone |
| `@Bot bind <game_key> <code>` | Bind the Web game to this group (one-time code) | GM |
| `@Bot invite` / `@Bot invite @player` | Send Web join link + quick-start card | Everyone |
| `@Bot create character` / `@Bot AI character` | Character creation guide / DM-guided AI draft | Everyone |
| `@Bot join CharacterName` | Claim an existing Web character | Players |
| `@Bot .r 1d20+2 Perception` / `@Bot roll 2d6` | Free dice roll (recorded on the table) | Claimed seat |
| `@Bot checks` / `@Bot rollcheck [n]` | List or resolve GM-requested manual roll checks | Everyone / Target player |
| `@Bot say <text>` / `@Bot ooc <text>` | In-character or out-of-character table speech (no action consumed, synced with WebUI) | Claimed seat |
| `@Bot ask kp <question>` / `@Bot ask: <q>` | Out-of-character GM Q&A (no turn consumed) | Claimed seat |
| `@Bot recap` / `@Bot map` | View public recap and scene locations | Everyone |
| `@Bot status` / `@Bot attributes` / `@Bot add STR 1` | View status or spend level-up attribute points | Claimed seat |
| `@Bot sense` | Receive private character perceptions via DM | Claimed seat |
| `@Bot pay` / `@Bot confirm pay [n]` / `@Bot reject pay [n]` | View and resolve pending economy proposals | Claimed seat |
| `@Bot luck` / `@Bot no luck` | Spend Luck or keep failure | Claimed seat |
| `@Bot away` / `@Bot back` | Pause/resume participation without blocking rounds | Players / GM |
| `@Bot advance` | Force the current round forward | GM / Authorized IDs |
| `@Bot host Name` / `@Bot unhost Name` | Hand a seat to AI hosting or back to its human player | GM / Authorized IDs |
| `@Bot gm <directive>` / `@Bot rollback` | Execute a GM resource/revive/narrative directive or roll back the last round | GM / Authorized IDs |
| `@Bot <action>` | Submit a natural-language in-character action | Claimed seat |
