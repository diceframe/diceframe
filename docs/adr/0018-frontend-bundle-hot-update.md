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

2. **Manifest & API Contract Gate**:
   - Every installable UI bundle `.zip` must contain `index.html` and `ui-manifest.json` declaring `id`, `version`, and `api_contract_version` (integer).
   - Installation refuses any bundle whose `api_contract_version` exceeds the host backend's `UI_API_CONTRACT_VERSION`, preventing incompatible frontend-backend skew.
   - All ZIP entries are validated against path traversal, absolute paths, and size limits (`<= 64 MiB`).

3. **Local / AI Modification Detection & Backup-Before-Overwrite**:
   - Upon installation, a canonical `sha256sums.json` manifest is verified (if shipped) or generated for every file in the bundle directory.
   - Before activating a new bundle, `UiBundleManager.inspect_modifications()` recomputes SHA-256 digests of the currently active directory and detects `modified_files`, `added_files`, and `removed_files`.
   - If the active bundle is dirty (`dirty == true`) and the caller did not specify an explicit resolution policy (`on_conflict`), installation fails closed with HTTP `409` (`LOCAL_MODIFICATIONS_DETECTED`) and returns the exact changed file list.
   - Supported conflict policies:
     - `backup_and_replace`: snapshots the modified active directory into `ui_bundles/custom-backup-<timestamp>/` (switchable back at any time), then atomically activates the new bundle.
     - `force`: activates the new bundle directly without creating a backup snapshot.

4. **Security & Authority**:
   - All mutating endpoints (`install`, `activate`, `rollback`) require owner authentication (`require_content_owner`) and the explicit confirmation header (`X-TRPG-Confirm: true`).

## Consequences

- Frontend updates ship as lightweight static `.zip` bundles that take effect on browser refresh with zero backend downtime.
- Users who customize their UI with AI tools are never silently overwritten and can snapshot/switch between their custom build and official releases.
