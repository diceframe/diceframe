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
- **WorldX** (`https://github.com/YGYOOO/WorldX`, MIT License) — inspiration for the 6×5 (21-frame, 4-direction) spritesheet layout convention and autonomous living-world theater paradigm. The 21-frame character sprite rig, Tiled (.tmj) map manager, and binary-heap A* pathfinding manager in `frontend-v2/src/features/town/engine/` are ported from WorldX under its MIT license; the required copyright and permission notice is reproduced in [Third-Party License Notices](#third-party-license-notices) below.
- **Generative Agents** (Park et al., Stanford University & Google Research) — autonomous daily routines, nightly reflection, and emergent agent-to-agent social dynamics.
- **AI Town** (`https://github.com/a16z-infra/ai-town`, MIT License) — open web-based AI town sandbox architecture.
- **My AI Town** (community open project) — inspiration for high-freedom seedable HD-2D living towns, multi-scenario rule engines (Werewolf / Battle Royale / Council Vote / Relic Hunt), and narrative director rhythms.
- **HD-2D RPG visual tradition** (e.g. *Octopath Traveler*) — low-pitch tilt-shift diorama framing and crisp nearest-neighbor pixel character sprites on lit 3D voxel/timber stages.

> **Clean-Room Guarantee**: Zero source code, shaders, scripts, prompts, textures, or art assets were copied from any non-MIT or proprietary project. All terrain generators, scenario state machines, UI components, and artwork in `src/town/` and `frontend-v2/src/features/town/` are authored from scratch for DiceFrame.

## Third-Party License Notices

### WorldX (MIT License)

`CharacterSprite.ts`, `MapManager.ts`, and `PathfindingManager.ts` in `frontend-v2/src/features/town/engine/` are ported from [WorldX](https://github.com/YGYOOO/WorldX) and remain under its MIT license:

```text
MIT License

Copyright (c) 2026 WorldX Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
