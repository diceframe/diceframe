# Character Dialogue Mode

English | [简体中文](../zh/character-dialogue.md)

During game creation (Step 3 **Preferences & launch**), set **Narrative presentation** to **Character dialogue** to render openings and subsequent turns as separate narrator blocks and NPC speech bubbles (parsed via fault-tolerant line-by-line NDJSON streaming so minor model formatting glitches degrade gracefully instead of dropping the whole turn). You can also switch modes later under **Host Workbench → Deep Workbench → Settings**; changes persist to the current save and take effect from the next generation or regeneration while keeping existing turns untouched.

Standard prose narration remains available. Legacy saves default to standard prose without guessing historical speakers. Character dialogue reuses the same rulesets, player action input, and multiplayer round flow.

The play button beside each speech bubble sits in a dedicated lane so long lines and manual line breaks never push it onto the last line or clip it outside the bubble.

## Avatars for large casts

- Existing NPC avatars are reused automatically; characters without a custom image fall back to gender/role silhouettes or initials without spending image-generation quota.
- Open **Dialogue character avatars** in the Host Workbench to search all characters who have appeared, pick a built-in avatar, upload an image, or reuse an existing image. Choose **No avatar** to restore the default fallback.
- Characters sharing the same name are tracked independently by character ID; masked or unrevealed speakers do not prematurely reveal their true identity's avatar.
- Updating a character's avatar updates their historical bubbles as well and persists across reloads.

Assign dedicated portraits to recurring leads and leave transient passersby on default initials.

## Merging duplicate speaker records

When a character first speaks and is registered as an NPC in the same turn, the server reuses that NPC ID so only one avatar record exists. Otherwise, the model reuses existing speaker IDs; a temporary speaker later promoted to an NPC keeps their original speaker identity. Distinct characters with the same name are never auto-merged by name.

If duplicates appear, inspect the first appearance round and trailing character ID in **Dialogue character avatars**, expand **Merge duplicate character** on the temporary record, select the confirmed target character, and confirm. Merging unifies the avatar, public character ID, and future attribution while preserving original lines and save history (the target's custom avatar takes precedence; if unset, the temporary record's avatar is kept). Merging distinct public identities, unappeared characters, or during an active generation is rejected. Associations apply only to the current run.

## Regeneration and future Galgame presentation

Each regeneration branch stores its own narrator and character lines and switches cleanly with the branch. Chat, Bot output, and history continue reading the same canonical story.

Under the hood, lines are stored as versioned ordered story segments so future Galgame staging, active-speaker highlights, and per-line playback can consume them directly. The current mode provides speech-bubble presentation and avatar management without sprite stages, expression switching, per-character voice routing, or romance routes yet.
