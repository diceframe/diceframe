# DiceFrame Worlds (`/town`) — Credits, Acknowledgments & Clean-Room Attribution

DiceFrame Worlds (`/town`) is an original, clean-room MIT implementation of a 3D HD-2D AI living town and structured tabletop RPG sandbox built inside **DiceFrame**.

## Open-Source Libraries & Specifications
- **Three.js** (`https://github.com/mrdoob/three.js`, MIT License) — real-time WebGL HD-2D terrain, water, procedural voxel/timber architecture, lighting, weather particles, and nearest-neighbor pixel sprite billboard rendering.
- **Phaser** (`https://github.com/phaserjs/phaser`, MIT License) — 2D canvas rendering engine support.
- **Vue 3 / Pinia / TypeScript / Vite** (`https://github.com/vuejs/core`, MIT License) — reactive HUD, World Creation Folio, World Forge, and real-time scenario theater UI.
- **aiohttp / SQLite / WebSockets / Pillow** (Apache-2.0 / Public Domain / MIT-CMU) — deterministic world simulation kernel, persistent town SQLite saves, multiplayer room sync, and 21-frame chromakey/pixel sprite processing.
- **Tiled TMJ Map Specification** — open map, collision, and region interchange format.

## Conceptual, Layout & Visual Inspiration (Clean-Room Only)
The genre concepts, layout conventions, and design explorations of DiceFrame Worlds draw broad inspiration from the AI living-town and HD-2D tabletop RPG ecosystem:
- **WorldX** (`https://github.com/YGYOOO/WorldX`, MIT License) — inspiration for the 6×5 (21-frame, 4-direction) spritesheet layout convention and autonomous living-world theater paradigm.
- **Generative Agents** (Park et al., Stanford University & Google Research) — autonomous daily routines, nightly reflection, and emergent agent-to-agent social dynamics.
- **AI Town** (`https://github.com/a16z-infra/ai-town`, MIT License) — open web-based AI town sandbox architecture.
- **My AI Town** (community open project) — inspiration for high-freedom seedable HD-2D living towns, multi-scenario rule engines (Werewolf / Battle Royale / Council Vote / Relic Hunt), and narrative director rhythms.
- **HD-2D RPG visual tradition** (e.g. *Octopath Traveler*) — low-pitch tilt-shift diorama framing and crisp nearest-neighbor pixel character sprites on lit 3D voxel/timber stages.

> **Clean-Room Guarantee**: Zero source code, shaders, scripts, prompts, textures, or art assets were copied from any non-MIT or proprietary project. All terrain generators, scenario state machines, UI components, and artwork in `src/town/` and `frontend-v2/src/features/town/` are authored from scratch for DiceFrame.
