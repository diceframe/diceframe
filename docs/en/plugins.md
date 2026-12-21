# Plugins and chat adapters

English | [简体中文](../zh/plugins.md) · [Documentation](../README.md)

The built-in QQ/NapCat plugin receives its DiceFrame Bot API Token automatically; open **System → Plugins → Installed**, click **Configure** on `QQ / NapCat` (which also includes an inline **Documentation** tab with full setup steps and `@Bot` command reference), and fill only the NapCat WebSocket host, port, and access token. External bridges such as MaiBot copy the service URL and token from **System → Settings → Online & Integrations → Bot API**.

The Bot follows the bound game's language for help and primary operation messages, with native Chinese and English commands available.

Players can ask the GM an out-of-character question with `@Bot ask kp <question>` or `@Bot ask: <question>`. Answers use only the public story, current rules, and information known to the claimed character; they do not submit an action, advance the story, trigger a check, or consume the turn's action. Plain `ask the guard ...` remains an in-character action. Chinese games use `@Bot 询问 <问题>`.

## Plugin store and privacy

**System → Plugins** groups Installed plugins, Market, Content Pack Browser, Themes & Skins, Plugin Tools, and declarative UI Extensions into one page (data-only content packs and adventure modules live under **Content → Content Packs**). Open **System → Plugins → Market** to browse and install community plugins published by their authors through GitHub Releases. Installing or updating always requires confirmation, with an additional risk warning when a plugin requests external-process access or expanded permissions. Locally or privately shared plugins can also be installed from `.dfplugin` files via **Install Local Package**.

Since 4.0.0 the Market also accepts v3 full-style themes. After installing and enabling a theme plugin, select it under **System → Plugins → Themes & Skins** or **System → Settings → Appearance & Language**. The `theme.style` permission is high-trust and shown separately; theme updates only notify and never replace the active theme automatically. See the [user guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/guide.md#themes-and-appearance).

DiceFrame Hub provides review information, version status, download/rating stats, and details for the Market. Installed plugins and local games continue to work if Hub is temporarily unavailable. Anonymous usage statistics are disabled by default and can be managed under **System → Settings → Security & Privacy → DiceFrame Hub & Privacy**.

To develop or publish a plugin, see the [plugin development guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/plugin-development.md) and [plugin registry and review rules](https://github.com/diceframe/diceframe-content/blob/main/docs/en/plugin-registry.md).
