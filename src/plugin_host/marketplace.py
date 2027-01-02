"""DiceFrame plugin marketplace index and repository installation helpers."""

from __future__ import annotations

import json
import hashlib
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .kind_schema_versions import marketplace_kind_schema_versions
from .official_covers import OfficialCovers
from .store_covers import cover_digest, cover_kind
from .package_limits import MAX_PLUGIN_PACKAGE_BYTES
from .policy import effective_plugin_permissions, plugin_risk_level, plugin_update_policy
from .requirements import marketplace_ruleset_requirements
from .support import (
    marketplace_ruleset_labels,
    normalize_ruleset_label,
    plugin_type_support,
)
from src.net.mirrors import (
    DEFAULT_MARKETPLACE_BRANCH,
    DEFAULT_MARKETPLACE_FILE,
    DEFAULT_MARKETPLACE_OWNER,
    DEFAULT_MARKETPLACE_REPO,
    MirrorManager,
    github_commit_archive_url,
    parse_github_repository,
    validate_public_http_url,
)
from src.version import needs_core_update
from src.localization.messages import t

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class MarketplaceSource:
    owner: str = DEFAULT_MARKETPLACE_OWNER
    repo: str = DEFAULT_MARKETPLACE_REPO
    branch: str = DEFAULT_MARKETPLACE_BRANCH
    file_path: str = DEFAULT_MARKETPLACE_FILE


class PluginMarketplace:
    def __init__(
        self,
        mirrors: MirrorManager,
        source: MarketplaceSource | None = None,
        *,
        hub_client: Any = None,
        cache_path: Path | None = None,
    ) -> None:
        self.mirrors = mirrors
        self.source = source or MarketplaceSource()
        self.hub_client = hub_client
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.covers = OfficialCovers(mirrors, self.source, self.cache_path)

    async def list_plugins(self) -> dict[str, Any]:
        if self.hub_client is not None:
            hub_listing = await self.hub_client.catalog()
            if hub_listing.get("ok"):
                plugins = self.covers.remember(_normalize_market_items(hub_listing.get("items", [])), hub=True)
                self._write_cache(hub_listing.get("items", []), hub_listing.get("source", {}))
                return {
                    "ok": True,
                    "plugins": plugins,
                    "total": len(plugins),
                    "source": hub_listing.get("source", {"mirror_name": "DiceFrame Hub"}),
                }
        fetched = await self.mirrors.fetch_raw(
            self.source.owner,
            self.source.repo,
            self.source.branch,
            self.source.file_path,
        )
        if not fetched.ok or not isinstance(fetched.data, str):
            cached = self._read_cache()
            if cached is not None:
                raw_items, source = cached
                plugins = self.covers.remember(_normalize_market_items(raw_items), hub=bool(source.get("hub")))
                source.update({"stale": True, "error": fetched.error or t("plugin_host.marketplace.index_read_failed")})
                return {"ok": True, "plugins": plugins, "total": len(plugins), "source": source}
            return {"ok": False, "error": fetched.error or t("plugin_host.marketplace.index_read_failed"), "plugins": [], "source": fetched.to_dict()}
        try:
            raw_items = json.loads(fetched.data)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": t("plugin_host.marketplace.index_invalid", exc=exc), "plugins": [], "source": fetched.to_dict()}
        if not isinstance(raw_items, list):
            return {"ok": False, "error": t("plugin_host.marketplace.index_not_array"), "plugins": [], "source": fetched.to_dict()}
        source = fetched.to_dict()
        source.pop("data", None)
        self._write_cache(raw_items, source)
        plugins = self.covers.remember(_normalize_market_items(raw_items), hub=False)
        return {"ok": True, "plugins": plugins, "total": len(plugins), "source": source}

    def _read_cache(self) -> tuple[list[Any], dict[str, Any]] | None:
        if self.cache_path is None or not self.cache_path.is_file():
            return None
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                return None
            source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
            return list(payload["items"]), dict(source)
        except (OSError, json.JSONDecodeError):
            return None

    def _write_cache(self, items: list[Any], source: dict[str, Any]) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            temp.write_text(json.dumps({
                "schema_version": 1,
                "items": items,
                "source": source,
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(self.cache_path)
        except OSError:
            logger.warning("写入插件市场缓存失败: %s", self.cache_path, exc_info=True)

    async def resolve_release(self, item: dict[str, Any]) -> dict[str, Any]:
        listing_status = str(item.get("listing_status") or item.get("status") or "approved").strip().lower()
        if listing_status in {"paused", "withdrawn"}:
            reason = str(item.get("listing_status_reason") or item.get("status_reason") or "").strip()
            label = "暂停" if listing_status == "paused" else "撤回"
            raise ValueError(f"该插件当前已{label}，暂不允许安装" + (f"：{reason}" if reason else ""))
        if listing_status != "approved":
            raise ValueError("插件索引状态无效，已拒绝安装")
        repository_url = str(item.get("repository_url") or "")
        owner, repo = parse_github_repository(repository_url)
        approved_commit = str(item.get("approved_commit") or "").strip().lower()
        approved_tag = str(item.get("approved_release_tag") or "").strip()
        approved_digest = str(item.get("approved_artifact_sha256") or "").strip().lower()
        approved = bool(approved_commit)
        if approved_digest and (len(approved_digest) != 64 or any(char not in "0123456789abcdef" for char in approved_digest)):
            raise ValueError("官方批准工件 SHA-256 无效")
        if approved and not approved_digest:
            raise ValueError("官方批准工件缺少 SHA-256")
        if approved_digest and not approved:
            raise ValueError("官方批准工件必须绑定 approved_commit")
        if approved:
            if len(approved_commit) != 40 or any(char not in "0123456789abcdef" for char in approved_commit):
                raise ValueError("官方批准的 Git commit 身份无效")
            tag = approved_tag or str(item.get("release_tag") or "").strip()
            if not tag:
                raise ValueError("官方批准工件缺少 Release tag")
            release = {
                "tag_name": tag,
                "html_url": str(item.get("approved_release_url") or item.get("release_url") or ""),
            }
            commit_sha = approved_commit
        else:
            release_result = await self.mirrors.fetch_github_api(
                f"/repos/{quote(owner)}/{quote(repo)}/releases/latest",
                official_first=True,
            )
            if not release_result.ok or not isinstance(release_result.data, str):
                raise ValueError(release_result.error or t("plugin_host.marketplace.latest_release_unreadable"))
            try:
                release = json.loads(release_result.data)
            except json.JSONDecodeError as exc:
                raise ValueError(t("plugin_host.marketplace.release_response_invalid", exc=exc)) from exc
            tag = str(release.get("tag_name") or "").strip()
            if not tag or release.get("draft") or release.get("prerelease"):
                raise ValueError(t("plugin_host.marketplace.no_installable_release"))

            commit_result = await self.mirrors.fetch_github_api(
                f"/repos/{quote(owner)}/{quote(repo)}/commits/{quote(tag, safe='')}",
                official_first=True,
            )
            if not commit_result.ok or not isinstance(commit_result.data, str):
                raise ValueError(commit_result.error or t("plugin_host.marketplace.release_commit_unresolved"))
            try:
                commit_sha = str(json.loads(commit_result.data).get("sha") or "").lower()
            except json.JSONDecodeError as exc:
                raise ValueError(t("plugin_host.marketplace.commit_response_invalid", exc=exc)) from exc
        archive_url = github_commit_archive_url(repository_url, commit_sha)
        if approved and str(item.get("approved_archive_url") or "").strip():
            archive_url = validate_public_http_url(str(item["approved_archive_url"]))

        manifest_result = await self.mirrors.fetch_raw(owner, repo, commit_sha, "plugin.json")
        if not manifest_result.ok or not isinstance(manifest_result.data, str):
            raise ValueError(manifest_result.error or t("plugin_host.marketplace.release_manifest_missing"))
        try:
            manifest = json.loads(manifest_result.data)
        except json.JSONDecodeError as exc:
            raise ValueError(t("plugin_host.marketplace.release_manifest_invalid", exc=exc)) from exc
        if not isinstance(manifest, dict):
            raise ValueError(t("plugin_host.marketplace.release_manifest_not_object"))
        if str(manifest.get("id") or "") != str(item.get("id") or ""):
            raise ValueError(t("plugin_host.marketplace.release_id_index_mismatch"))
        version = str(manifest.get("version") or "").strip()
        if not version:
            raise ValueError(t("plugin_host.marketplace.release_manifest_no_version"))
        min_app_version = _min_app_version(item, manifest)
        if needs_core_update(min_app_version):
            raise ValueError(t(
                "plugin_host.marketplace.release_requires_newer_app",
                version=min_app_version,
            ))

        config_path = str(manifest.get("config_schema") or "config.schema.json").strip()
        config_result = await self.mirrors.fetch_raw(owner, repo, commit_sha, config_path)
        if not config_result.ok or not isinstance(config_result.data, str):
            raise ValueError(config_result.error or t("plugin_host.marketplace.release_schema_missing", config_path=config_path))
        try:
            schema = json.loads(config_result.data)
        except json.JSONDecodeError as exc:
            raise ValueError(t("plugin_host.marketplace.release_schema_invalid", exc=exc)) from exc
        if not isinstance(schema, dict):
            raise ValueError(t("plugin_host.marketplace.release_schema_not_object"))

        permissions = effective_plugin_permissions(manifest, schema)
        approved_permissions = _string_list(item.get("approved_permissions"))
        added_permissions = [permission for permission in permissions if permission not in approved_permissions]
        risk_level = plugin_risk_level(manifest)
        approved_risk = str(item.get("risk_level") or "").strip()
        if added_permissions or (approved_risk and approved_risk != risk_level):
            details = "、".join(added_permissions) if added_permissions else f"{approved_risk} → {risk_level}"
            raise ValueError(t("plugin_host.marketplace.release_needs_review", details=details))
        update_policy = plugin_update_policy(manifest)
        resolved = dict(item)
        resolved.update({
            "version": version,
            "manifest": manifest,
            "release_tag": tag,
            "release_url": str(release.get("html_url") or ""),
            "commit_sha": commit_sha,
            "archive_url": archive_url,
            "approved_commit": approved_commit,
            "approved_release_tag": approved_tag,
            "approved_artifact_sha256": approved_digest,
            "approved": approved,
            "risk_level": risk_level,
            "update_policy": update_policy,
            "permissions": permissions,
            "installable": True,
            "verification_error": "",
            "listing_status": listing_status,
            "listing_status_reason": str(item.get("listing_status_reason") or item.get("status_reason") or ""),
            "listing_status_at": str(item.get("listing_status_at") or item.get("status_at") or ""),
        })
        return resolved

    async def download_release(
        self,
        indexed_item: dict[str, Any],
        *,
        timeout: Any = None,
    ) -> bytes:
        """Resolve and download one marketplace release archive into memory."""

        if indexed_item.get("distribution") == "bundled":
            raise ValueError(t("plugin_host.marketplace.bundled_plugin"))
        item = await self.resolve_release(indexed_item)
        archive_url = str(item.get("archive_url") or "")
        result = await self.mirrors.download_bytes(
            archive_url,
            max_bytes=MAX_PLUGIN_PACKAGE_BYTES,
            timeout=timeout,
        )
        if not result.ok or not isinstance(result.data, (bytes, bytearray)):
            raise ValueError(result.error or t("plugin_host.marketplace.latest_release_unreadable"))
        data = bytes(result.data)
        approved_digest = str(item.get("approved_artifact_sha256") or "").strip().lower()
        if approved_digest and hashlib.sha256(data).hexdigest().lower() != approved_digest:
            raise ValueError("approved artifact sha256 mismatch")
        return data

    async def package_for_plugin(
        self,
        plugin_id: str,
        *,
        before_download: Any = None,
    ) -> dict[str, Any]:
        listing = await self.list_plugins()
        if not listing.get("ok"):
            return listing
        normalized_id = plugin_id.strip()
        for indexed_item in listing["plugins"]:
            if indexed_item["id"] != normalized_id:
                continue
            if indexed_item.get("distribution") == "bundled":
                return {"ok": False, "error": t("plugin_host.marketplace.bundled_plugin"), "plugin": indexed_item}
            try:
                item = await self.resolve_release(indexed_item)
            except ValueError as exc:
                return {"ok": False, "error": str(exc), "plugin": indexed_item}
            if callable(before_download):
                short_circuit = before_download(item)
                if isinstance(short_circuit, dict):
                    return short_circuit
            event_id = secrets.token_urlsafe(18)
            if self.hub_client is not None:
                self.hub_client.queue_download_event(
                    plugin_id,
                    event_id=event_id,
                    kind="download_started",
                    plugin_version=str(item.get("version") or ""),
                )
            archive_url = validate_public_http_url(str(item.get("archive_url") or ""))
            fetched = await self.mirrors.download_bytes(
                archive_url,
                max_bytes=MAX_PLUGIN_PACKAGE_BYTES,
            )
            if not fetched.ok or not isinstance(fetched.data, bytes):
                return {"ok": False, "error": fetched.error or t("plugin_host.marketplace.snapshot_download_failed"), "plugin": item, "source": fetched.to_dict()}
            source = fetched.to_dict()
            source.pop("data", None)
            artifact_hash = hashlib.sha256(fetched.data).hexdigest()
            expected_hash = str(item.get("approved_artifact_sha256") or "").strip().lower()
            if expected_hash and artifact_hash != expected_hash:
                return {
                    "ok": False,
                    "error": t("plugin_host.marketplace.artifact_hash_mismatch"),
                    "error_code": "marketplace_artifact_hash_mismatch",
                    "plugin": item,
                    "source": source,
                    "artifact_hash": artifact_hash,
                }
            return {
                "ok": True,
                "plugin": item,
                "payload": fetched.data,
                "source": source,
                "hub_event_id": event_id,
                "artifact_hash": artifact_hash,
            }
        return {"ok": False, "error": t("plugin_host.marketplace.plugin_not_in_index", plugin_id=plugin_id)}


def _marketplace_ruleset_targets(manifest: dict[str, Any]) -> list[str]:
    """Ruleset ids the catalogue may filter on: runtime deps ∪ attribution labels.

    ``requires.rulesets`` is a hard runtime dependency; ``compatible_rulesets`` is
    display metadata for packs written for systems whose runtime is not registered
    (CoC and others). Filtering must see both, deduped and order-stable.
    """

    labels: list[str] = []
    for value in (
        *_declared_rulesets(manifest),
        # 远端 manifest 不可信：恶意/损坏的 compatible_rulesets（整数、字符串、
        # 列表含 dict）不能在归一化时抛错，也不能拆成逐字符伪标签。
        *marketplace_ruleset_labels(manifest.get("compatible_rulesets")),
    ):
        label = normalize_ruleset_label(value)
        if label and label not in labels:
            labels.append(label)
    return labels


def _normalize_market_items(raw_items: list[Any]) -> list[dict[str, Any]]:
    """Normalize a remote catalogue list, isolating broken entries.

    索引是远端不可信数据：单个坏条目归一化时抛异常，绝不能让整个市场目录
    返回失败（ok=false）。坏条目丢弃并告警，好包照常展示。
    """

    plugins: list[dict[str, Any]] = []
    for item in raw_items:
        try:
            normalized = _normalize_market_item(item)
        except Exception:  # noqa: BLE001 - 隔离不可信索引数据的任何形状错误
            broken_id = ""
            if isinstance(item, dict):
                manifest = item.get("manifest")
                broken_id = str(
                    manifest.get("id") if isinstance(manifest, dict) else ""
                ) or str(item.get("id") or "")
            logger.warning("市场索引条目归一化失败，已丢弃: id=%r", broken_id or "<unknown>")
            continue
        if normalized is not None:
            plugins.append(normalized)
    return plugins


def _declared_rulesets(manifest: dict[str, Any]) -> list[str]:
    """Ruleset runtime ids a manifest explicitly targets (``requires.rulesets``)."""

    requires = manifest.get("requires")
    if not isinstance(requires, dict):
        return []
    rulesets = requires.get("rulesets")
    if not isinstance(rulesets, list):
        return []
    return [
        str(requirement.get("id") or "")
        for requirement in rulesets
        if isinstance(requirement, dict) and requirement.get("id")
    ]


def _derive_capabilities(raw: list[str], manifest: dict) -> list[str]:
    """Derive high-level capability tags from raw capabilities + manifest contributions.

    Old packs declared low-level caps like 'content.rule', 'content.world'.
    The frontend filters by high-level tags: adventure, rules, ui, materials.
    Map both so old packs appear in the right category chips.
    """
    caps = set(raw)
    contributions = manifest.get("contributions") or {}

    # adventure: has adventure_resources contribution or adventure cap
    if contributions.get("adventure_resources") or any(
        "adventure" in c for c in raw
    ):
        caps.add("adventure")

    # rules: has rules contribution or any content.rule cap
    if contributions.get("rules") or any("rule" in c for c in raw):
        caps.add("rules")

    # ui: has ui-related caps
    if any(c in ("ui", "voice.preset", "voice.assets", "channel.group", "channel.private") for c in raw):
        caps.add("ui")

    # materials: has world/character/lorebook contributions or caps
    if (
        contributions.get("worlds")
        or contributions.get("world_templates")
        or contributions.get("lorebooks")
        or contributions.get("character_templates")
        or any(c in ("content.world", "content.character-template", "content.lorebook", "content.map") for c in raw)
    ):
        caps.add("materials")

    return sorted(caps)


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({str(item).strip() for item in value if str(item).strip()})


def _min_app_version(item: Any, manifest: dict) -> str:
    """索引条目顶层审核基线优先，manifest 兜底；两侧都取，保证展示与 needs_core_update 同源。"""
    return str((item.get("min_app_version") if isinstance(item, dict) else None)
               or manifest.get("min_app_version") or "").strip()


def _latest_field(item: Any) -> dict[str, Any]:
    """透传索引同步写入的最新 Release 信息；无则返回空对象。

    latest.version 是插件仓库最新正式 Release 的真实版本（由索引每晚同步
    刷新），用于与本地已装版本比较，判断是否真的有新版可更新。
    """
    latest = item.get("latest") if isinstance(item, dict) else None
    if not isinstance(latest, dict):
        return {}
    return {
        "version": str(latest.get("version") or ""),
        "release_tag": str(latest.get("release_tag") or ""),
        "release_url": str(latest.get("release_url") or ""),
        "commit_sha": str(latest.get("commit_sha") or ""),
        "published_at": str(latest.get("published_at") or ""),
        "requires_approval": bool(latest.get("requires_approval")),
    }


def _normalize_market_item(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    manifest = item.get("manifest") if isinstance(item.get("manifest"), dict) else {}
    plugin_id = str(manifest.get("id") or item.get("id") or "").strip()
    if not plugin_id:
        return None
    repository_url = str(item.get("repository_url") or item.get("repositoryUrl") or manifest.get("repository_url") or "")
    urls = manifest.get("urls") if isinstance(manifest.get("urls"), dict) else {}
    if not repository_url:
        repository_url = str(urls.get("repository") or "")
    name = str(manifest.get("name") or item.get("name") or plugin_id)
    description = str(manifest.get("description") or item.get("description") or item.get("summary") or "")
    version = str(manifest.get("version") or item.get("version") or "")
    plugin_type = str(manifest.get("plugin_type") or item.get("plugin_type") or item.get("pluginType") or "")
    support = plugin_type_support(plugin_type)
    distribution = str(item.get("distribution") or "repository")
    risk_level = str(item.get("risk_level") or item.get("riskLevel") or plugin_risk_level(manifest))
    update_policy = str(item.get("update_policy") or item.get("updatePolicy") or plugin_update_policy(manifest))
    tags = item.get("tags") if isinstance(item.get("tags"), list) else []
    trust_level = str(item.get("trust_level") or item.get("trustLevel") or "").strip().lower()
    if not trust_level:
        trust_level = "official" if "official" in tags or distribution == "bundled" else "community"
    verification_error = str(item.get("verification_error") or "")
    installable = bool(item.get("installable", True))
    listing_status = str(item.get("listing_status") or item.get("status") or "approved").strip().lower()
    if listing_status in {"paused", "withdrawn"}:
        installable = False
        label = "暂停" if listing_status == "paused" else "撤回"
        reason = str(item.get("listing_status_reason") or item.get("status_reason") or "").strip()
        verification_error = f"该条目已{label}" + (f"：{reason}" if reason else "")
    elif listing_status != "approved":
        installable = False
        verification_error = "插件索引状态无效，已拒绝安装"
    security = item.get("security") if isinstance(item.get("security"), dict) else {}
    if security.get("install_allowed") is False:
        installable = False
        reasons = security.get("blocking_reasons")
        if isinstance(reasons, list) and reasons:
            verification_error = "；".join(str(reason) for reason in reasons if str(reason))
        verification_error = verification_error or "Hub 安全策略暂不允许安装该插件"
    if distribution == "bundled":
        installable = False
        verification_error = verification_error or "该插件随 DiceFrame 提供，不需要从商店安装"
    elif support["level"] == "reserved":
        installable = False
        verification_error = "该插件类型仍为预留能力，当前版本不能从商店安装"
    elif support["level"] == "unsupported":
        installable = False
        verification_error = "DiceFrame 不支持该插件类型"
    elif update_policy in {"approval-required", "blocked"}:
        installable = False
        verification_error = verification_error or "该版本需要重新审核"
    # Public catalog entries flatten content metadata. An attached manifest
    # stays authoritative, including fields it intentionally leaves absent.
    info = manifest if manifest else item
    ruleset_targets = (_marketplace_ruleset_targets(manifest) if manifest
                       else marketplace_ruleset_labels(item.get("ruleset_targets")))
    locales = manifest.get("supported_locales") if manifest else item.get("languages")
    count = len(manifest["adventure_packages"]) if isinstance(manifest.get("adventure_packages"), list) else 0
    if not manifest and type(item.get("adventure_count")) is int:
        count = max(0, item["adventure_count"])
    return {
        "id": plugin_id,
        "name": name,
        "version": version,
        "description": description,
        **({"cover_sha256": item["cover_sha256"]} if plugin_type == "content-pack" and installable
           and cover_digest(item.get("cover_sha256")) else {}),
        "plugin_type": plugin_type,
        "support": support,
        "repository_url": repository_url,
        "archive_url": str(item.get("archive_url") or ""),
        "release_tag": str(item.get("release_tag") or ""),
        "release_url": str(item.get("release_url") or ""),
        "branch": str(item.get("branch") or "main"),
        "stars": int(item.get("stars") or 0),
        "distribution": distribution,
        "listing_status": listing_status,
        "listing_status_reason": str(item.get("listing_status_reason") or item.get("status_reason") or ""),
        "listing_status_at": str(item.get("listing_status_at") or item.get("status_at") or ""),
        "risk_level": risk_level,
        "update_policy": update_policy,
        "author": item.get("author") or manifest.get("author") or "",
        "license": item.get("license") or manifest.get("license") or "",
        "tags": tags,
        "trust_level": trust_level,
        # 模组元数据（LIFE-03，母方案 §126）：仅 content-pack 携带；
        # 规则目标 / 冒险数 / 自动化等级 / 语言供模块库过滤与卡片展示。
        "cover_kind": cover_kind(
            info.get("content_profile"), _string_list(manifest.get("capabilities") or item.get("capabilities")),
        ),
        "content_profile": str(info.get("content_profile") or "content-pack"),
        "content_delivery_mode": str(info.get("content_delivery_mode") or "legacy_autoimport"),
        "ruleset_targets": ruleset_targets,
        # 「没声明」和「声明了别的」是两件事：前者是通用/未标注，后者才是不兼容。
        # 目录筛选需要这个区分，否则未声明的包会被当成不匹配而被静默丢掉。
        "ruleset_declared": bool(ruleset_targets),
        # C3：区间依赖与 per-kind schema 版本的宽容只读摘要（市场展示与安装预检对齐）。
        "ruleset_requirements": marketplace_ruleset_requirements(manifest),
        "kind_schema_versions": marketplace_kind_schema_versions(manifest),
        "system_agnostic": info.get("system_agnostic") is True,
        "adventure_count": count,
        "automation_level": str(info.get("automation_level") or ""),
        "languages": [str(locale) for locale in locales] if isinstance(locales, list) else [],
        "commit_sha": str(item.get("commit_sha") or item.get("commitSha") or ""),
        "approved_release_tag": str(item.get("approved_release_tag") or ""),
        "approved_release_url": str(item.get("approved_release_url") or ""),
        "approved_commit": str(item.get("approved_commit") or ""),
        "approved_archive_url": str(item.get("approved_archive_url") or ""),
        "approved_artifact_sha256": str(item.get("approved_artifact_sha256") or "").lower(),
        "approved_permissions": _string_list(item.get("approved_permissions")),
        "permissions": _string_list(manifest.get("permissions") or item.get("permissions")),
        "verified": bool(item.get("commit_sha") or item.get("approved_commit")) or distribution == "bundled",
        "installable": installable,
        "verification_error": verification_error,
        "capabilities": _derive_capabilities(
            _string_list(manifest.get("capabilities") or item.get("capabilities")),
            manifest,
        ),
        "min_app_version": _min_app_version(item, manifest),
        "needs_core_update": needs_core_update(_min_app_version(item, manifest)),
        "docs": str(manifest.get("docs") or item.get("docs") or urls.get("documentation") or ""),
        "homepage": str(item.get("homepage") or urls.get("homepage") or repository_url),
        "latest": _latest_field(item),
        "manifest": manifest,
        "stats": item.get("stats") if isinstance(item.get("stats"), dict) else {},
        "security": item.get("security") if isinstance(item.get("security"), dict) else {},
        "readme": item.get("readme") if isinstance(item.get("readme"), dict) else {},
    }
