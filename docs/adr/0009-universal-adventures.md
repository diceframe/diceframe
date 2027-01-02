# ADR-0009: Rule-neutral Adventure packages

- Status: Accepted for local implementation; unreleased
- Date: 2026-10-17

## Decision

Adventure graph v2 is the shared story execution contract. A new, explicit
package requirement, `required_runtime: {"id": "core:adventure",
"minimum_version": 1}`, selects its rule-neutral narrative profile. This is
an Adventure requirement, not a character ruleset registration. A ruleset opts
in through `capabilities.adventure_formats`; no rule name or translated label
determines compatibility. The built-in legacy adapter opts into graph v2,
covering CoC and custom rules that already use its free-form check pipeline.

The profile supports scenes, objectives, decisions, milestones, references,
world facts and progress outcomes. It rejects executable encounters, mechanical
items/rewards, rules.* gates and item_reward outcomes. Such mechanics continue
to require a specific registered ruleset and its validator. Narrative references
to checks or rewards remain descriptions for the GM, never automatic authority.
Unsupported profile versions and formats fail closed before installation or play.

The package loader owns profile validation. One Adventure compatibility module
owns admission, reused by the catalogue, launch, binding and D&D loading paths.
The module installer recognizes this profile only for Adventure requirements;
it does not relax plugin/ruleset dependency checks. Existing ruleset-specific
packages keep their runtime identity, digest, source binding and mechanics.
No package or save is silently relabelled or migrated.

Known Adventure commands use the shared application service with membership,
GM/actor authorization, current phase, binding integrity, locks and durable
rollback. They do not require a ruleset's authoritative combat-intent capability.
Other intents retain their existing admission. Player projections remain filtered.

New packages and prose imports default to this profile and graph v2. An adopted
free-game plan can be copied to an editable, reviewed Adventure draft. The copy
contains only deliberately selected plan fields, starts a fresh graph, and never
includes live progress, players, credentials, logs or world authority references.
GM notes remain GM-only content. Publication uses the existing review/digest/commit
boundary, requires explicit review, and does not bind or mutate the source game.

## Implementation and acceptance

1. Add the profile validator, shared admission, v2 authoring defaults and installer
   support. Test the same narrative package with legacy and D&D rules; reject old
   D&D packages under legacy, future versions and unsupported mechanics.
2. Admit only the two existing Adventure commands through the shared context.
   Test GM completion, player choices, unauthorized writes, save rollback and
   lifecycle fences without enabling arbitrary legacy ruleset intents.
3. Share frontend compatibility logic across creation and the library; show a
   readable universal-profile label and preserve specific-rule filtering.
4. Add plan-to-draft preparation through an explicit service dependency and the
   existing Adventure review UI. Test privacy, identity, stale source revisions,
   source immutability and the review-before-publication requirement.
5. Update architecture and author/user documentation. Verify backend regressions,
   frontend types/lint/locales/tests/build and isolated browser journeys.

## Source-library provenance

Graph v2 packages may carry a rule-neutral source library (`source_section` trees and
`source_block` logical reading units) referenced from nodes and catalog resources via
`source_refs`. Blocks declare `provenance.kind`: `authored` blocks use a stable block ID
and positive `revision` with no physical evidence; `extracted` blocks keep ordered
six-field evidence and may omit `revision`; `adapted` blocks keep raw evidence,
`relation: translation | adaptation` and a positive `revision`. Compiled blocks carry
`text_sha256` over exact text; authors never fill in hashes. Legacy bundles without
provenance require complete evidence and are read as extracted without rewriting;
evidence-less legacy blocks fail closed instead of being relabelled as authored.
Rewriting block text keeps the stable block ID so existing `source_refs` remain valid.

## Pack-scoped shared libraries

A content pack may explicitly declare read-only `shared_libraries` in `plugin.json`
(`library_id`, `version`, relative safe `path`, canonical entities `digest`); directory
presence never loads a library. An adventure manifest lists only the libraries it uses
in `shared_dependencies` (`library_id`, `version`, `digest`). Composed views are read-only
deep copies and never merge into the adventure's own entities or another run's state.
Bare `kind:id` refs resolve only inside the owning adventure and never fall back to shared
libraries; explicit ContentRef dicts with `source: "shared_library:<library_id>"` require a
declared dependency and matching digest. Bindings that use shared libraries record an
opaque `content_closure` lock (adventure digest plus library `id/version/digest` list);
changed, missing or undeclared closures fail closed with specific recovery reasons
instead of silently rebinding to new content. Runs mutate only their own world/progress
state, never the shared author template.
## Scope

This enables reusable narrative Adventures across rules. It does not implement
CoC-specific automatic SAN, combat, reward or progression settlement, convert
old D&D mechanics, or introduce a scripting DSL. No persisted GameInstance shape
changes: existing graph/progress and plan owners keep their schemas and fences.
