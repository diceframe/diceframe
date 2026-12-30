# Plugins and chat adapters

English | [简体中文](../zh/plugins.md) · [Documentation](../README.md)

The built-in `OneBot` plugin (plugin ID `qq-napcat`, fully backward compatible with existing NapCat configs) supports both **OneBot v11** (NapCat, Lagrange) and **OneBot v12** (SnowCatQQ, SnowLuma) over **Forward WebSocket** and **Reverse WebSocket**, with real-time **SSE sync** and automatic polling fallback. Open **System → Plugins → Installed**, click **Configure** (which includes an inline **Documentation** tab with full setup steps and `@Bot` command reference), and configure your OneBot connection settings. DiceFrame injects its internal Bot API token automatically; external bridges such as MaiBot copy the service URL and token from **System → Settings → Online & Integrations → Bot API**.

The Bot follows the bound game's language for help and primary operation messages, with native Chinese and English commands available.

Common chat commands include character claims (`@Bot join <name>`, automatically handing unclaimed/AI seats back to human control), free dice rolls (`@Bot .r 1d20+2 Perception` / `@Bot roll 2d6`), GM-requested manual checks (`@Bot checks` / `@Bot rollcheck [n]`, pushed live via SSE), table speech without consuming an action (`@Bot say <text>` / `@Bot ooc <text>`, synced with WebUI), level-up attribute points (`@Bot attributes` / `@Bot add <attr> <n>`), Luck decisions (`@Bot luck` / `@Bot no luck`), economy proposals (`@Bot pay` / `@Bot confirm pay [n]` / `@Bot reject pay [n]`), and GM controls (`@Bot advance`, `@Bot host <name>` / `@Bot unhost <name>`, `@Bot gm <directive>`, `@Bot rollback`).

Players can also ask the GM an out-of-character question with `@Bot ask kp <question>` or `@Bot ask: <question>`. Answers use only the public story, current rules, and information known to the claimed character; they do not submit an action, advance the story, trigger a check, or consume the turn's action. Plain `ask the guard ...` remains an in-character action. Chinese games use `@Bot 询问 <问题>`.

## Plugin store and privacy

**System → Plugins** groups Installed plugins, Market, Content Pack Browser, Themes & Skins, Plugin Tools, and declarative UI Extensions into one page (data-only content packs and adventure modules live under **Content → Content Packs**). Open **System → Plugins → Market** to browse and install community plugins published by their authors through GitHub Releases. Installing or updating always requires confirmation, with an additional risk warning when a plugin requests external-process access or expanded permissions. Locally or privately shared plugins can also be installed from `.dfplugin` files via **Install Local Package**.

Under **Content → Content Packs**, check installed packs for updates and review the source in the details before confirming. Packs with `mechanics` start disabled. Review the source and the `mechanics.execute` permission before confirming that the host may run sandboxed code. These packs require `wasmtime` to enable. Static packs work without it.

Since 4.0.0 the Market also accepts v3 full-style themes. After installing and enabling a theme plugin, select it under **System → Plugins → Themes & Skins** or **System → Settings → Appearance & Language**. The `theme.style` permission is high-trust and shown separately; theme updates only notify and never replace the active theme automatically. See the [user guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/guide.md#themes-and-appearance).

DiceFrame Hub provides review information, version status, download/rating stats, and details for the Market. Installed plugins and local games continue to work if Hub is temporarily unavailable. Anonymous usage statistics are disabled by default and can be managed under **System → Settings → Security & Privacy → DiceFrame Hub & Privacy**.

On builds that support **Community stores**, add a catalog under **Content → Content Packs → Community stores**. See the [publishing and subscription guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/community-store.md).

To develop or publish a plugin, see the [plugin development guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/plugin-development.md) and [plugin registry and review rules](https://github.com/diceframe/diceframe-content/blob/main/docs/en/plugin-registry.md).
