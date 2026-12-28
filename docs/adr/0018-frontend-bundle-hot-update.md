# ADR-0018: Frontend UI Bundle Hot-Update & Local-Edit Conflict Protection

- Status: Accepted
- Date: 2026-12-14

## Context

DiceFrame serves its WebUI as static build artifacts hosted by the Python `aiohttp` backend (`/v3-preview/` and static asset roots). Rebuilding or releasing the entire Python/Docker/portable host package for every pure UI iteration slows down frontend polish, and users who customize their local UI (manually or with AI coding tools) risk having their changes silently overwritten during upgrades.

## Decision

1. **Decoupled UI Bundle Storage**:
   - The shipped `static-v3/` directory remains the read-only built-in fallback (`bundle_id = "builtin"`).
   - Hot-updatable frontend bundles live under `<host_data_dir>/ui_bundles/<bundle_id>/`, with an atomic pointer file `<host_data_dir>/ui_bundles/active.json` recording `active_id` and `previous_id`.
   - Static routes resolve the active root via `UiBundleManager.resolve_active_dir()` on each request. If the active bundle is missing or corrupted (`index.html` absent), serving fails safe back to built-in `static-v3/` without restarting Python.
   - `active.json` records the host `app_version` and `builtin_version` at selection. Startup compares UI versions when the host changes or the built-in advances. Compatible equal/newer external builds stay active. SemVer build metadata has no precedence. Same-version restarts respect manual selections.
   - Automatic replacement requires a readable, nonempty built-in entry point and a valid, compatible manifest. Uncertain versions and I/O failures defer maintenance. Commit the new pointer atomically before pruning clean official bundles outside the active/previous slots. Local edits, custom backups and unofficial uploads remain installed.
   - Legacy pointers without a built-in baseline cannot prove an upgrade. Keep compatible modified or unofficial selections and likely manual rollbacks (a newer or unversioned previous bundle). Otherwise switch an older clean official bundle to built-in but keep it available for rollback. Backfill the baseline so this decision happens only once.

2. **Manifest, UI Version & API Contract Gate**:
   - `frontend-v3/package.json` is the single semantic UI version source. App release builds stamp the same version into built-in `static-v3/ui-manifest.json` (`id = "builtin"`, `source = "builtin"`), and `scripts/build_ui_bundle.py` requires any explicit release version/tag to match it.
   - Every installable UI bundle `.zip` must contain `index.html` and `ui-manifest.json` declaring `id`, `version`, and `api_contract_version` (integer).
   - UI release version and `api_contract_version` are separate: UI versions track page content; API contract gates frontend-backend compatibility. Installation refuses any bundle whose `api_contract_version` exceeds the host backend's `UI_API_CONTRACT_VERSION`.
   - Optional `min_app_version` (stamped from `frontend-v3/package.json` `ui_min_app_version`, also published beside the ZIP as `*.manifest.json`): hosts older than that app version ignore the release in update checks and refuse manual installs with `HOST_VERSION_TOO_OLD`. A host only enforces this once its own app version ships the gate; bundles for an unreleased host feature still need `api_contract_version` bumped together with the host release.
   - Remote UI checks compare the active bundle's manifest version (including built-in) against the published `ui-v*` version and only install a strictly newer version, never downgrading. Legacy built-ins without a manifest fall back to `3.0.0`.
   - Remote update checks only fetch `*.manifest.json` when the published release is strictly newer than the active bundle and not already installed locally, and persist bounded remote metadata, host-scoped incompatibility records, and staged-conflict archive pointers in `<host_data_dir>/ui_bundles/.remote_cache.json` (keyed by repository, tag, and asset fingerprint, re-evaluated live against host `app_version` and `api_contract_version`). This avoids redundant manifest/archive downloads across 6-hour polls and restarts while keeping GitHub Release asset counters accurate.
   - All ZIP entries are validated against path traversal, absolute paths, and size limits (`<= 64 MiB`).

3. **Silent Mandatory Auto-Update & Local-Edit Conflict Protection**:
   - On backend startup (`WebUIBootstrap.start_background`), `UiBundleRemoteUpdater.background_sync_loop()` checks for newer `ui-v*` releases using the exact same mirror pool (`MirrorManager`) and proxy configuration as application updates, with exponential backoff (`120s -> 600s -> 1800s`) and silent error suppression on network outages.
   - Published `.sha256` digests (when present) are strictly verified via mirrors with direct proxy fallback before extraction; archive checksums (`sha256sums.json`) and `api_contract_version` are always enforced.
   - Upon installation, a canonical `sha256sums.json` manifest is verified (if shipped) or generated for every file in the bundle directory.
   - Before activating a new bundle, `UiBundleManager.inspect_modifications()` recomputes SHA-256 digests of the currently active directory and detects `modified_files`, `added_files`, and `removed_files`.
   - **Clean active bundle (`dirty == false`)**: downloaded updates are silently and automatically installed and activated without prompting. Active browser tabs reload once safely on non-editing routes (or defer until navigation away from active gameplay/editor views).
   - **Modified active bundle (`dirty == true`)**: silent activation pauses (`state = "conflict"`, HTTP `409` `LOCAL_MODIFICATIONS_DETECTED`), staging the verified archive without overwriting user/AI modifications and returning the exact changed file list so the user can choose:
     - `backup_and_replace`: snapshots the modified active directory into `ui_bundles/custom-backup-<timestamp>/` (switchable back at any time), then atomically activates the new bundle.
     - `force`: activates the new bundle directly without creating a backup snapshot.
   - Set `TRPG_UI_AUTO_UPDATE=0` to disable background silent polling in offline or local development environments.

4. **Default Serving & Frozen Legacy V2 Sunset**:
   - Primary routes (`/`, `/player`, `/login`, and `/assets/*`) serve the active V3 bundle by default whenever `static-v3/index.html` is built, falling back to `static-v2` only if `static-v3` is absent (such as legacy V2-only test harnesses).
   - Legacy V2 is frozen (no new features or UI fixes) and served exclusively as a temporary fallback at `/legacy/` with a non-dismissible sunset banner and a one-click link back to `/`. `/v3-preview/` remains mounted for bookmark compatibility.
   - Theme plugins migrate directly to V3 CSS tokens without adding V2 variable compatibility shims to `frontend-v3`.

5. **Security & Authority**:
   - All mutating endpoints (`install`, `activate`, `rollback`) require owner authentication (`require_content_owner`) and the explicit confirmation header (`X-TRPG-Confirm: true`).

## Consequences

- Frontend updates ship as lightweight static `.zip` bundles that take effect on browser refresh with zero backend downtime.
- Users who customize their UI with AI tools are never silently overwritten and can snapshot/switch between their custom build and official releases.
