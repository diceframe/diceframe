# Content, characters and play

English | [简体中文](../zh/content-and-play.md)

This guide covers the content and play workflows in the current application. See [application updates](updates.md) before upgrading an existing installation.

## Overview

It brings the Web UI, character sheets, lorebooks, dice checks, state changes, campaign logs, and optional chat-bot play into one shared game state. Players describe what they want to do in natural language; DiceFrame passes those actions to a GM model, handles dice and state tags, then syncs the result back to the browser.

![DiceFrame Web UI preview](../assets/diceframe-readme-hero.jpg)

### What It Does

- A default V3 Web UI with a collapsible 3-group left sidebar (**Play**: Overview, Play; **Content**: Character Management, Lorebook, Library, Content Packs, Rules & Gameplay, Creator Studio; **System**: Memory Vault, Dialogue Archive, Plugins, Settings) plus a top bar for `Ctrl/Cmd+K` command palette, quick table switching, World Chronicles, announcements, QR pairing, language switcher, and appearance drawer. The world gallery, adventure workbench and script import open from the Library; the frozen legacy V2 interface remains temporarily accessible at `/legacy/`.
- English and Simplified Chinese core UI and documentation; Japanese, German and Russian community translations with English fallback.
- Solo and multiplayer play, with invite links, one-click browser rejoin, Table Talk bubbles, waiting states, away players, GM force-advance, SSE updates, and experimental WebRTC player direct connect through one-time link codes.
- Layered resolution for D&D 5e-inspired Lite, the 5E 2024 SRD advanced ruleset (unified professional builder, Full Character Dossier, and default 2D Grid Combat with Fog of War), custom d20, CoC 7e Lite and Advanced Investigation, and no-dice narrative rules, including advantage/disadvantage sources, passive checks, surprise initiative, CoC bonus/penalty dice, stage-1 structured tool-call state mutations, and HP, gold, items, XP, death, revival, and scene changes.
- A compact content library for worlds, lorebooks and adventures; per-game book selection, source tracking and owner-private recovery history.
- Adventure creation and local script/PDF/Foundry/Fantasy Grounds imports with validation; optional AI organization with progress, cancellation and token consent.
- Reusable character cards, game-specific characters, the character center (profile, build, rest and spells), AI-hosted seats, the local card vault and player passports, check policies and linked CoC Push; D&D 2024 spells and triggered Divine Smite within the declared automation boundary.
- An owner-only DF Agent for documentation, drafts and reviewed, confirmed application operations.
- Long-session summaries, with optional embedding-based memory recall.
- AI-assisted world, rule, character, and lorebook generation.
- Text-to-speech with a zero-setup system fallback; since 4.0.0 the built-in offline Kokoro can be downloaded on demand in Model Routing, and since 4.0.1 its sherpa-onnx runtime installs in one click, keeping text on the machine. Online or local OpenAI-compatible endpoints, GPT-SoVITS and Edge voices remain available; existing service voice IDs and personal reference WAVs work directly, and Market voice presets are optional.
- Application updates with side-by-side portable installs, health checks, rollback, and install-specific guidance.
- Docker support for Linux deployment, with runtime data mounted under `data/`.

## First Game

1. Open the Web UI (standalone desktop starts open your default browser automatically, and fresh localhost opens prompt you to set your own password directly).
2. Add an AI provider and assign the main model under **System → Settings → Model API** and **Model Routing**.
3. Click **Create Adventure** at the top of the sidebar (or in **Overview**). The create page follows a **three-step wizard** with a live summary rail:
   - **Step 1 (World, rules & lore)**: pick a template, custom/AI-drafted world, adventure module, or seed restore; choose rules and lorebook bindings (with optional per-session exclusions from world defaults).
   - **Step 2 (Party & seats)**: pick solo or multiplayer, build seats from scratch or from the shared library / local vault, import cards, or add AI-controlled / unclaimed seats (authoritative rulesets launch the unified professional builder).
   - **Step 3 (Preferences & launch)**: set game language, difficulty, narrative perspective, story mode, GM tone, advancement mode, and header scene image, then start **Play**.
4. Submit actions in natural language. If an action triggers a check, the system adjudicates via structured tool calling and rolls once automatically; GM narration then streams from the fixed result.

More player-facing help is in the [DiceFrame user guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/guide.md).

## Find the right workspace

| Sidebar group | Pages | What opens there |
| --- | --- | --- |
| Play | **Overview**, **Play** | Resume recent saves, launch **Create Adventure**, and run the immersive full-screen tabletop with Full Character Dossier, Party, Scene, and Host Workbench. |
| Content | **Character Management**, **Lorebook**, **Library**, **Content Packs**, **Rules & Gameplay**, **Creator Studio** | Shared character library (with multiplayer sharing and batch ZIP export/import), world lorebooks, content library, data-only content packs, rules browser, and visual Creator Studio. |
| System | **Memory Vault**, **Dialogue Archive**, **Plugins**, **Settings** | Long-term memory, game/dialogue/processing logs, runtime extension plugins & market, and global settings (4 groups / 10 sections). |

The top bar also provides `Ctrl/Cmd+K` command search, quick table switching, **World Chronicles**, announcements, QR pairing, language switcher, and the appearance drawer. In **Content → Library**, use the toolbar for the world gallery, adventure workbench, script import and source management. Player invitation pages expose only the player's permitted controls.

## Worlds, lorebooks, rules and adventures

| Content | Purpose |
|---|---|
| World | The setting and identity of a game, its background, default rules and associated lorebooks |
| Lorebook | Detailed NPC, place, item, faction and background knowledge retrieved for the GM as needed |
| Rules | The authoritative check, character and combat capabilities; translated names do not change them |
| Adventure | A versioned story graph with scenes, objectives, branches and optional encounters |
| Content pack | An installable source containing adventures and reusable resources |

A short world description is a setting summary, not its complete knowledge base. Lorebooks supply the detail. Installing a pack does not inject all its resources into every model request.

Use **Content library** to browse worlds, adventures and lorebooks. World cards offer starting a game and managing its lorebooks. The world gallery also offers preview and **Clone world**; cloning creates an editable personal world.

Lorebook cards keep the book's own title and identify its associated worlds. A primary book initialized with its world's title displays “Primary lorebook” to distinguish it from the world; this is a display label, not a rename of saved data. Independent books are marked separately.

In **World notes**, lorebook choices follow the current world/game scope and selected content language. A direct link can add its exact independent book, without adding the whole catalogue. Choosing another world, including through the language filter, clears the previous book and entry targets without changing the active game's saved state.

**System → Settings → Appearance & Language** shares the top-bar language selection and stores it on this device. **System → Settings → Gameplay & Assistant** independently sets the maximum output tokens per DF Agent model request (default 8192). The Agent uses the main model; generation tools keep their own budgets. This setting is not a total task token or spending limit. See [AI and interface settings](ai-settings.md) for context limits, sampling and the independent check model.

During game creation, choose a template, custom world or AI-generated draft. The compact view keeps the common choices visible; expandable settings retain language, seed, additional background and game-specific lorebook selection. Choosing books for this game changes only its bindings. Editing a shared source book can affect other games that reference it; use a personal copy when you need independent content.

Standard free play uses normal GM narration. Adventure mode follows the selected adventure and its supported rules. Compatibility is checked by the server; a D&D 2014 module is not silently converted to D&D 2024.

After switching to module mode, choose a package before checking its required rules and world. With no package selected, the page asks you to choose one. Source, rule and world corrections appear only for a selected package with a compatibility issue.

## Install or create an adventure

1. Open **Content → Content packs**, or source management from the library. Choose online content or a local `.dfplugin` file.
2. Preview installation effects and resolve blocking errors. Confirm installation and check the resulting status or error message.
3. Open a pack's details, choose an adventure and select **Use this adventure**.
4. Review the world, rules, lorebooks and characters, then start the game.

Open the **adventure workbench** from **Content → Content library** to create an original adventure, generate an AI draft, import a native package, import a script/external module, or organize existing text. Saved games pin the adventure's identity, version and digest. Updates, disable and uninstall are blocked when they would break those bindings; inspect the affected saves instead of deleting package files.

Follow the [authoring and packaging tutorial](https://diceframe.com/en/docs/guide#make-your-first-adventure) to make and start your first local adventure. When you are ready to share, download the adventure as a `.dfadventure.zip` or bundle it with supporting resources in an installable `.dfplugin`.

## Import a content pack from a module PDF (AI assistant + import wizard)

If you have a D&D 2024 module PDF with a text layer and want a ready-to-play content pack, open **Content → Content packs → Import from module PDF** (the same entry is available from the adventure page in the library):

1. Check the scope: a single chapter or starting chapter with a text layer; scanned or image-only PDFs need OCR first. Personal local use only; do not redistribute converted copyrighted content.
2. Download the **import kit** and copy the **task brief**, then hand both plus the PDF to your AI assistant. The assistant only needs to deliver one `plan.json`. The assistant you choose reads the PDF on your machine; DiceFrame does not upload the source or call a model.
3. Upload `plan.json` on the wizard page. DiceFrame validates it in the background and builds a content pack (adventure graph, world template, GM Book, monsters and encounters); the page shows only a zero-spoiler summary. If validation fails, copy the issues back to your assistant, let it revise, and upload again.
4. After it passes, preview the install impact, confirm installation and enable the pack when prompted. When creating a game, pick this pack's world template (keep the default if it is preselected).

This route differs from **Import script / external module**: that route only produces a GM text draft and does not generate a world template, catalogs or combat mechanics. The wizard produces a complete content pack, and the two routes never replace each other. Import does not execute module scripts or silently turn external numbers into engine mechanics; unmodeled abilities remain prose.

## Import a script, PDF or external module

The import page accepts UTF-8 Markdown/TXT, Foundry Adventure export JSON, unencrypted Fantasy Grounds XML/`.mod`, and PDFs with a text layer. It reads local data into a draft. It does not execute module scripts, install an entire Foundry system, read arbitrary LevelDB collections or fetch external attachments. Scanned PDFs need OCR before import.

1. Choose the file and parse it. Inspect extracted chapters, scenes, GM notes, resources and references.
2. Correct the draft and its visibility. Imported content starts GM-only; make material public deliberately.
3. Resolve errors. An unresolved NPC, location or encounter reference blocks publication unless you explicitly keep it as prose.
4. Validate again after editing. Review the publication checklist and confirmation; the page explains why **Publish as adventure** is unavailable.
5. Publish the validated draft, then use that adventure to create a game.

Numbers in external prose remain reference material. Import does not turn monster statistics, spells, rewards or house rules into executable mechanics.

**AI organize draft** is optional. It uses the configured main model, sends the draft text to that provider and consumes tokens. Confirm the usage notice before starting. The progress bar reports completed processing steps, not a guaranteed duration. Canceling or closing the import dialog stops pending work, but completed calls may still be billed. Review the generated result and explicitly adopt it; failed, canceled or unadopted results do not replace your edited draft. Validate and confirm publication afterward.

## Adventure branches and secrets

The GM sees the full adventure; players receive only its public projection. Native exclusive choices can collect player proposals and require GM confirmation before committing one branch. The server checks the current run and state, preventing stale proposals from advancing another run.

The text marker `@choice label -> scene_id` defines a graph connection. Several unconditional connections can open together; this marker alone does not declare a native exclusive-choice group. Configure the structured choice in the adventure editor when that behavior is needed.

## Character cards, invitations and AI seats

**Content → Character Management** organizes **Shared Character Library**, **Current Game**, and **Local Card Vault**:

- **Multiplayer sharing & batch management**: host-created cards default to private; toggle sharing per card or use **Batch Select** to bulk-share/unshare cards for multiplayer joins (plugin cards are shared automatically). Batch export writes single cards as `.json` and multiple cards as a lossless `.zip` bundle (preserving portable portraits, authoritative build data, and UTF-8 filenames); import accepts `.json`, Tavern/SillyTavern `.png` cards, and DiceFrame `.zip` bundles.
- **Unified builder & Full Character Dossier**: rules with authoritative sheets (such as D&D 2024) reuse the same professional builder across Create, Character Management, and Join, with actionable issue hints linking straight to incomplete steps. During play, open **Full Character Dossier** (**Overview & Stats / Build & Equipment including attunement requirements / Spellbook / Rest & Level Up / Persona & Background**); narrative persona fields edit freely while rests, leveling, and attunement settle authoritatively on the server. Applying a card to a character that has already acted requires GM authority.
- **Local card vault & player passport**: cards can also be saved to the **local card vault**, which lives only in the current browser and can be exported or brought to a seat without uploading. A **player passport** (`dfp_...`) claims your own character when you change devices or rejoin on the same server; it is not vault sync and cannot move cards between servers.

On the Play page, use **Invite friends** from the Party panel or Host Workbench to share the invitation URL (converting a solo save to multiplayer upon confirmation if needed). Players open it directly or paste it into **Join friends** on the homepage; returning on the same browser shows a **one-click rejoin** card at the top of the Join page, and new joiners can pick from the combined **Shared Library + Local Vault** selector. Invitations and seat credentials follow the server's access policy; a bare legacy player ID is not a credential. If an old link no longer authenticates, the GM should issue a new invitation.

The GM can open **⋯ Member actions** on the right of each member card for control links, editing, away/return, AI control and removal. Available actions follow the member's current state. Kick appears after a divider in a danger color and requires confirmation; the host and current actor cannot be kicked. The workbench player list retains status and rest notices, while member management uses this menu.

The menu's **Control link** resumes an existing character; **Invite friends** beneath the list is for new players. Reissuing an existing seat link requires confirmation; reopening a valid link in the same GM session reuses it without disconnecting its player. Players do not see these management controls.

AI-hosted seats and companions use the same server action and rules boundaries as human players. Their policy belongs to the game and survives saving/loading; narration cannot independently grant private information or bypass resource costs.

## Checks and combat

When your character has skills, **Action skill** appears inside the input frame,
above the action button on its right. Its choices open upward without resizing the conversation area.
Leave it automatic or choose a skill from the server's
character sheet. An explicit choice takes priority over the planner's guess;
modifiers still follow the selected rules. Skill descriptions cannot grant
arbitrary bonuses. A failed draft retains its choice on this browser for the
same game, run, actor and round. A skill choice applies to one submission: acceptance
resets it to automatic, so the next action does not reuse it. Refreshing a confirmed
post-commit failure also resets it; an unconfirmed draft retains its choice for review
or retry. The section folds after
selection to keep the conversation visible on phones.

New games default to automatic dice reveal. In Play, open **Host Workbench → Deep Workbench → Rules** to choose automatic or shared click-to-reveal.
Explicit choices survive reload and restart; upgrading preserves an existing
game's recorded choice. Revealing changes presentation, never the server's roll.

**System → Settings → Gameplay & Assistant** stores new-game defaults for dice reveal,
Push, quick action suggestions, Luck decision timeout, narrative perspective/presentation/style, and supported
advancement policies. Creation copies these defaults; explicit creation choices win.
Changing defaults never edits existing or imported saves. Reset, restart and seed
recreation retain the source table's preferences. Following the world keeps its style.

Each player can hide or show fixed and generated action suggestions near the action composer. The browser remembers this device's choice per game and
character across reloads, rounds and new runs. It does not affect other players or stop
suggestion generation. Free-form action input and skill selection remain available.

**Host Workbench → Deep Workbench → Settings** sets the table's initial quick-action suggestion visibility; **System → Settings → Gameplay & Assistant** sets the new-game
default. Both start enabled, including old saves without the field. A player's explicit
choice takes priority over later GM changes. If the running backend has not loaded the
new field, the default switch requests a server restart instead of submitting an
unsupported field; personal hide/show controls remain available.

**Host Workbench → Deep Workbench → Rules → Allow Push** starts enabled for rulesets that
support it. Disabling prevents new Push choices and closes unfinished ones using the
original result, retaining an explanation. Completed rerolls remain unchanged, and
reenabling never reopens old choices. Luck remains independent. Finishing the last
blocking choice attempts to resume the existing round flow; a later generation failure
does not undo saved settings, and the UI reports that continuation needs attention.

Server owners can **save this game's preferences as defaults** or **apply current defaults**
under **Host Workbench → Deep Workbench → Settings**. Only preferences are copied, never
passwords, characters, reward ledgers or immediate actions. Unsupported rule preferences
do not overwrite other rules' defaults when saving a table profile. Generation in flight
blocks changes; a pending judgment allows disabling Push but not changing story presentation.

The right side inside the input frame is one compact column: the optional skill
selector above the action button. Text and voice input occupy the left side.
Skill options open upwards without increasing the composer's height. Characters
without skills only show the action button.

Available check modes depend on the selected rules and GM policy. CoC Push is a linked follow-up to an eligible failed check, not an unrestricted reroll. Required GM consent and its consequences remain attached to that check.

In D&D 2024 authoritative combat, available spells depend on the character's prepared/granted spells, resources and current trigger. A level 2+ Paladin gains **Divine Smite** through Paladin's Smite. It becomes available after a qualifying melee hit while the bonus action and a spell slot or free use remain available. It is not an always-available attack button. Long Rest restores the class's free use. This follows the supported 2024 rules, not the 2014 version of Smite.

The Lite rules and custom rules expose only the actions their runtime declares. Missing spell mechanics are not inferred from a class name. See [rules and dice](rules-and-dice.md) and the [automation coverage](../rulesets/dnd2024/AUTOMATION_COVERAGE.md) for the implemented boundary.

Leaving combat does not resurrect a character. In D&D, healing an unconscious
living character outside combat updates canonical HP, clears unconscious/stable
state and resets death saves. A truly dead character requires explicit revival;
ordinary healing and Long Rest do not revive them. Rejected narrative healing
does not display a successful HP change; the GM receives a resurrection notice.
During authoritative combat, narrative HP tags cannot duplicate settlement.
Combat, rest, saving and reloading read the same ruleset health state.

## Tactical scenes and battle maps

Open this game's tactical scenes from **Scene → Tactical boards** on the Play page (authoritative combat rulesets such as D&D 2024 enable **2D Grid Combat** by default during encounter prep and support configuring Surprise initiative). Zoom, pan and reset the view, and toggle grid, lights, walls, labels, measuring, and line-of-sight **2D Fog of War** (unexplored / explored / currently visible; translucent overview for the GM, line-of-sight obscured for players); hex grids are display-only and never executed. **Quick Battle** places the party and encounter tokens and activates the scene, while the live combat bar displays action economy, in-combat transcript lines (ally chatter and GM beat narration), and immunity/resistance/vulnerability badges.

The host can create scenes, upload backgrounds, place tokens, walls and lights, and adjust grid, darkness, layers and object properties in the scene editor. Unsaved changes can be discarded; if the scene changed elsewhere, reload or explicitly overwrite it. A token must be bound to a player, enemy or companion before it can join grid combat; unimported Foundry actors show only the token's own data, and attributes are never guessed.

The scene page imports Foundry VTT scene JSON (v14 primary, v13 best-effort) and portable scene definitions from content packs or adventures. Preview the conversion report, then create, update, duplicate or skip each item; scripts and macros are never executed, and only the host can import or edit. A scene imported from FVTT JSON alone may have no background: create one from the game's map background, upload a background in the editor, or ask DF Agent for a top-down battlemap.

## Honors and clients

**System → Settings → Honors** lights community badges with a `DFB1.` claim code redeemed on the website. The cabinet shows owned badges and lets you set a featured badge to wear on the Play page; one plaque is shown per device, and pasting another plaque's code switches the display while the old code remains reusable. The community honors wall shows event winners and contributors, or this device's records when offline.

## DF Agent and recovery

Story plans, deferred CoC development, whole-run finales and carrying settled
characters are described in [Story plans, intermissions and finales](run-story-and-finale.md).

The owner's DF Agent can search documentation, inspect game/content state and prepare drafts. Model-directed writes require the application's review and confirmation flow and remain subject to the owning service's permissions. Ordinary player pages do not expose the owner agent. Read the proposed changes before confirming; AI operations use the configured provider and may consume tokens.

Operations use the live tool catalog and current application state. Help is retrieved only when needed through `search_documentation`, using this installed version's bundled English or Simplified Chinese instructions. Development checkouts use their current local files. Moving remote manuals and older unversioned indexes do not describe the Agent's available actions or enter every conversation automatically.

On phones, **Game tools** groups character information, scene maps and the party; the GM workspace retains its own top entry. The compact character status strip also opens the character drawer. When the character panel is not docked or open, the left-edge **Character Status** button provides another way to reopen it; the party has its own edge control.

The DF Agent task workspace can fold to leave more room for conversation on phones. If its draggable launcher becomes hard to find, use **System → Settings → Gameplay & Assistant** to reset the launcher position.
The party rail is ordered **Party members → Party actions → Rules recap**.
Each member shows their submitted, waiting-for-roll or away status. Rulesets
with a registered rest interface offer **Party rest**, opening the character
center directly at its rest controls. An active rest shows readiness and a
**Join rest** or **View party rest** action. Opening it does not resolve the rest;
the player must confirm elapsed game time and submit.
GMs **Request roll** here. Players see **Pending roll · count** for unfinished
requests and **Roll history** when records exist. Empty history and unsupported
rest controls stay hidden. The server retains dice, actor and current-run authority;
a player who already rolled is not prompted again while others are pending.
On phones, **Game tools → Party** opens the same controls. Targeted roll
confirmations still arrive with the party drawer closed; postponed requests can
be reopened from the pending entry. The GM workspace retains management tools
without a duplicate roll panel.

Lorebook operation history supports reviewing and recovering supported changes. Recovery is owner-private and validates its plan before applying it. It does not replace an upgrade backup: preserve the complete `data/` directory before changing program versions.

## Lorebook import and matching details

Lorebooks supply prompt knowledge and never replace current authoritative facts owned by `WorldState`.

- **Preview-first import**: SillyTavern, Character Card, and native `lorebook_v3` imports follow *choose file → detect format → preview warnings → choose binding scope → confirm*. Unknown extensions are preserved as data, unsupported fields are never silently executed, and SillyTavern message-based timed effects warn about their difference from DiceFrame's authoritative turn ticks.
- **Safe regex subset**: External cards use JavaScript regexes while DiceFrame executes Python regexes, so only the safely mappable subset runs. Patterns that cannot be mapped safely warn during preview and are preserved verbatim without being rewritten or executed.
- **Embedded character lorebooks**: Importing `.json` / `.png` / `.zip` character cards can also import embedded lorebooks through the same canonical pipeline, preferring the canonical character UID, then the current world, or leaving the book unbound when neither exists.
- **Editor defaults**: Entries created under **Content → Lorebook** (`/lorebook`) default to `priority` 100, `order` 100, `prompt_slot` `world_background`, and semantic mode `hybrid` (`off` / `hybrid` / `vector_only`, with entry settings overriding book defaults). Imported entries keep their source defaults. Player views never expose hidden entry names, counts, or rejection reasons; GMs can inspect the live dry-run activation trace.

## Module ecosystem, per-game selection and legacy compatibility

This section documents the currently delivered and verified module-ecosystem capabilities while preserving **5.1.2 and earlier** facts and explicitly noting disabled-by-default gates.

### Players: per-game preview, market compatibility and launch presets

- **Per-game content pack preview & dependencies**: In the create wizard, after choosing rules, a world, an adventure, or content packs, you can run a read-only compatibility and dependency preview (`POST /api/games/creation-preview`) showing required dependencies, blockers, and changes requiring re-confirmation. Preview never installs packages, executes code, or writes saves. Older servers without preview fall back to standard creation while preserving your character draft.
- **Marketplace local runtime compatibility badges**: Content markets distinguish sources and deduplicate entries by `(source_id, id)` with four explicit local compatibility states: **Compatible locally** (`compatible`), **System-agnostic** (`system_agnostic`), **Missing or incompatible** (`incompatible`), and **Compatibility unknown** (`unknown`). Legacy indexes that omit machine-readable runtime requirements are shown as unknown; **display or recommendation tags are never treated as proof of compatibility**. Browsing, filtering, and opening details stay strictly read-only.
- **Launch presets fill intent only**: Quick starters inside the create wizard apply only allowlisted pure-data intent fields (rule, world, adventure source, requested modules, etc.)—never authorization flags, confirmation revisions, file paths, runtime objects, snapshots, or executable code. Applying a preset always reruns preview and confirmation and keeps existing Step 2 character drafts intact. The legacy quick-start flow on **Overview** and seed restoration remain compatible.
- **5.1.2 legacy saves & default-off gate**: Saves created in 5.1.2 or earlier keep their original compatibility behavior and are never silently rewritten when other games add or enable extension packs. The explicit per-game creation gate `DICEFRAME_MODULE_SELECTION_CREATE` is **OFF by default**; new games persist explicit `module_selection` records only when an operator enables it. Disabling the gate still recognizes and protects existing explicit saves.

### Admins & authors: save guards, four studio workflows and dual distribution channels

- **Update / uninstall / disable save guards**: In addition to saves bound to an adventure, **explicit per-game selection saves without an adventure binding** and saves needing conservative protection (`conservative_protection`, e.g., unreadable metadata, corruption, or unknown schema versions) block destructive updates, uninstalls, and disables. Mutations accept an impact fingerprint to catch concurrent changes (`MODULE_IMPACT_STALE`). Legacy implicit locks (`content_pack_lock`) are listed separately as informational notices rather than locking unrelated packs.
- **Emergency revoke & restamp boundaries**: `emergency_revoke` is restricted strictly to **disable** and **stop**—never uninstall or overwrite updates. `restamp` still validates the current package inventory and dependency references and **never ignores missing or damaged references**.
- **Cross-device handoff & recovery guards**: Importing a save archive validates `instance_schema_version` before creating or writing any save directory (future or malformed versions are rejected). On a device missing referenced packs, the original selection and lock are preserved with a missing-pack recovery hint. Cross-device handoff blocks legacy implicit saves or corrupted records from overwriting local explicit saves (use the `copy` strategy to keep a separate copy).
- **Four Creator Studio workflows**: Entry points clearly distinguish the **one-shot Import Wizard** (`ImporterGuide`), **persistent draft Workbench** (`ImportWorkbench`), **full project workspace** (**Creator Studio**), and **read-only isolated playtest snapshots** (`playtest`). Playtest snapshots resolve exclusively via `(source_kind="playtest", source_id)` and never overwrite same-ID installed packs. Projects declaring unisolated mechanisms or package-level contributions (`entrypoint`, `declared_contributions`, `ruleset_catalogs`, `prebuilt_ui`, etc.) or missing/out-of-bounds media are rejected for playtest and **never fall back to global installation**.
- **Acquisition planning & transaction boundaries**: Acquisition planning separates unverified remote index declarations from verified local package archives. Confirmed grouped acquisition stages downloads in isolation, re-validates the actual archive and permission changes before publishing, enforces independent authorization for high-trust capabilities, and relies on the group install journal (`install_journal`) to roll back on mid-publish failure or restart.
- **Dual distribution channel admission**:
  - **Official reviewed plugin index** ([Plugin registry and review](https://diceframe.com/en/docs/plugin-registry)): Accepts reviewed high-trust external runtimes (such as `ruleset-runtime`), which remain disabled by default and require independent authorization. Current index validators conservatively reject `requires.rulesets[].maximum_version` and `definition_patch`.
  - **Self-hosted static stores / community stores** ([Open a community store](https://diceframe.com/en/docs/community-store)): **Read-only static `content-pack` packages only**. Both the bazaar builder and the host reject external processes, executable payloads (such as `.py` / `.wasm`), `entrypoint`, `prebuilt_ui`, and permissions outside the static allowlist; community stores are never a high-trust plugin execution channel.

### Legacy term index (5.1.2 compatibility)

To keep older guides and search terms easy to find, internal package IDs, API fields, and `.dfplugin` extensions remain unchanged:

- **Plugin (`plugin`)**: Umbrella term for extensions and runtime providers; managed under **System → Plugins** (the built-in OneBot plugin ID remains `qq-napcat`).
- **Content pack (`content-pack`) / module (`module`)**: Player-facing data-only adventures, world templates, lorebooks, and extension packs; managed under **Content → Content Packs**.
- **Adventure bundle**: A single adventure structure (`.dfadventure.zip`), importable on its own or packaged inside a `.dfplugin`.
- **Legacy save lock (`content_pack_lock`)**: Content-pack lock record used by 5.1.2 and earlier saves, remaining readable after upgrades; new explicit per-game selections use `module_selection` (creation gate OFF by default).

## Module and adventure troubleshooting

- **Import or install blocked**: Run **Preview install impact** under **Content → Content Packs → Import Local Module** and resolve every blocking diagnostic (invalid `.dfplugin`, unsupported app version, missing ruleset runtime, or incompatible adventure format). Never rename or manually extract files to bypass preview validation.
- **Missing module or adventure digest mismatch**: Saves pin the exact adventure ID, version, and content digest. Use **Open Module Library** from the adventure panel to install the matching version and refresh; DiceFrame never silently downgrades or substitutes an approximate version.
- **D&D 2014 / 2024 mismatch**: `core:dnd2024`, `coc7:advanced`, and `core:legacy` are distinct runtimes and are never silently treated as compatible or auto-converted. Match the declared `required_runtime`.
- **Cannot update, disable, or uninstall a pack**: Active save bindings protect referenced packs. Inspect **Saves using this pack** in the module detail view instead of deleting files on disk.
- **Players cannot see hidden nodes**: Expected server-side projection removes GM-only nodes, objectives, and links to hidden nodes. Do not leak GM notes via screenshots or direct file copies.
- **Reporting issues**: Include module ID, version, DiceFrame version, ruleset runtime, preview blocker codes, and whether bound saves exist; never upload GM secrets, private saves, access tokens, or copyrighted source material publicly.
