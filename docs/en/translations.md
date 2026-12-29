# Translation maintenance

English | [简体中文](../zh/translations.md)

DiceFrame maintains **English and Simplified Chinese** as its core interface and documentation languages. **Feature PRs only need to wire i18n keys and provide whichever core language (`en` or `zh-CN`) the contributor knows** — omit the other core language rather than adding unreviewed machine translation. Strict 100% `en`/`zh-CN` parity is enforced at release time (`--strict`), while community review fingerprints continue to track English sources.

Japanese, German and Russian are existing **community translations**. They remain selectable, but coverage and continued translation work belong to volunteers for those languages. Adding a language does not transfer an ongoing translation obligation to the core project owner. Existing contributions do not automatically appoint their authors as permanent maintainers.

## Language maintenance overview

English and Simplified Chinese are the officially maintained interface and documentation languages. Japanese, German and Russian remain available as community translations; volunteers maintain them, and adding a language does not make the core project owner responsible for future translations.

Central UI lookups fall back bidirectionally between core languages (`zh-CN -> en`, `en -> zh-CN`), and missing or unreviewed community translations fall back `locale -> en -> zh-CN` so raw keys are never exposed. Community catalogs can be paused without deleting locale IDs or changing saved games and mechanics. See the [translation policy](translations.md) for status, source review and contributor responsibilities.

## Backend intent resources

Natural-language recognition for purchases, price inquiries, declined purchases, free grants and deferred payment uses stable intent IDs. The resources live in `src/engine/intent/locales/<locale>/intents.json`. A new language adds a resource file declaring the stable keys currently used by the parser:

```text
purchase_intent
purchase_decline
purchase_offer
free_purchase
deferred_payment
currency_labels
purchase_target_prefix
purchase_target_connector
purchase_target_suffix
purchase_quantity_classifier
purchase_generic_target
purchase_quantity_word
purchase_balance
```

Resources describe language cues only. They must not change canonical currencies, amount conversion, budgets, permissions, transaction states or rules mechanics. The economy engine consumes stable intent IDs; translated display names are never canonical identity. When a locale resource is missing, parsing falls back locale → English → Simplified Chinese. Missing resources must never cause price guessing or free item delivery.

Every new language must pass the intent-resource contract tests, UTF-8 validation and the relevant economy regressions. Adding a language should not modify `src/engine/economy.py` or settlement logic. If business code must change, add a stable intent ID or resource field first and document why the existing resource contract is insufficient.

Economy boundary notices and the economy planner repair prompt live in `messages.json` beside the intent resource. The stable message keys are `unbacked_payment_notice`, `unbacked_purchase_notice`, `unpriced_purchase_notice`, `pending_decision_notice` and `economy_repair_prompt`. A new language must provide them; missing messages fall back locale → English → Simplified Chinese.

Quote semantics do not treat translated keywords as authority. A structured quote may carry verbatim `evidence`; the server verifies that it came from trusted player action or GM narration, and downgrades unverifiable evidence to an unpriced intent without creating an order.

## Frontend catalogs (default V3 and frozen legacy V2)

The default V3 frontend (`frontend-v3/`) maintains independent five-locale JSON catalogs at `frontend-v3/src/i18n/locales/{zh-CN,en,ja,de,ru}.json` without coupling back to `frontend-v2`. After updating V3 UI copy, run:

```bash
cd frontend-v3
npm run check               # PR gate: typecheck, lint, test, locales:check (either core locale satisfies refs), audit:ui
npm run locales:missing     # list pending en / zh-CN keys awaiting translation
npm run locales:check:strict # release gate: enforces 100% zh-CN / en key parity
```

The legacy `frontend-v2/` catalog and `source-review.json` described below remain frozen for `/legacy/` compatibility fixes only.

## Status and fallback

`src/localization/registry.json` declares each language's `core`/`community` tier, `active`/`paused` status and consenting maintainers. Empty community maintainer lists mean volunteers are welcome; existing catalogs remain active as an accepted baseline. A maintainer is listed only with their consent. New community languages need a volunteer, fallback verification and an integration PR.

Missing central UI keys fall back bidirectionally (`zh-CN -> en`, `en -> zh-CN`, community `-> en -> zh-CN`). Community translations are checked against the English source fingerprints in `frontend-v3/src/i18n/source-review.json`. If English changes, the old translation stops overriding it until a volunteer reviews and updates that key. Official releases enforce 100% `zh-CN`/`en` parity via `release.yml` and `release-ui-bundle.yml`, but never wait for complete community coverage.

Set a community language to `paused` when its continued maintenance or correctness cannot be established. It disappears from UI-language pickers; an existing saved UI preference displays English. Its locale ID remains known for games, content, filters and save loading. Reactivating the catalog restores reviewed translations. Pausing does not rename content, convert mechanics or change the language requested for AI GM narration.

The source fingerprint mechanism covers the central frontend catalog, including nested API errors. Shared backend text/field helpers and content overlays honor paused status and fall back to English. Other feature-local/backend translations are not automatically checked for semantic staleness; a pause is the explicit fallback control for a discontinued catalog. This is a deliberate display policy, not a promise of complete translated rule content.

## Community translation queue

`frontend-v2/src/i18n/community-proposals.json` holds **machine-drafted, unreviewed** `apiErrors.<code>` proposals for de / ja / ru.
They are not in any locale catalog and no source fingerprint is recorded for them, so they have no effect on the UI:
`policy.ts` only lets a community string override English once its English source fingerprint has been reviewed. The file exists
so a volunteer can check entries one by one, not so the core maintainer can sign on their behalf.

```bash
cd frontend-v2
npm run locales:queue          # which API error keys each locale still lacks, and which have a draft
```

To accept a batch: review (and rewrite if needed) each line, copy the accepted values into the `apiErrors` block of
`src/i18n/messages/<locale>.ts`, then record the review for exactly those keys with `npm run locales:review`.
## Contributor workflow

1. **Default V3 frontend**: update `frontend-v3/src/i18n/locales/<locale>.json` (preserving interpolation parameters, protocol tags, and canonical identities), then record only the reviewed keys with `npm run locales:review -- --locale de --keys <key>` from `frontend-v3` and run `npm run check`. Untranslated entries can be omitted.
2. **Frozen legacy V2 snapshot** (compatibility maintenance only): update `frontend-v2/src/i18n/messages/<locale>.ts`, review any changed English sources, and record only reviewed keys:

   ```bash
   cd frontend-v2
   npm run locales:review -- --locale de --keys scriptImportHint,apiErrors.WORLD_NOT_FOUND
   npm run locales:check
   ```

3. Submit the translation and review record together. Never regenerate the accepted baseline merely to silence stale-key reports.

Official user documentation is published in English and Simplified Chinese. Other documentation translations may be maintained separately by community volunteers, without a core release requirement. Updating display language must never silently rewrite a game's language, rule ID, character IDs or numerical mechanics.
