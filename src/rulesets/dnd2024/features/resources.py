"""Read-only projection of the bundled D&D 2024 resource declarations.

The resource *lifecycle* -- creation at the granting level, resize on
advancement, and short/long rest recovery -- remains owned by
``src.rulesets.dnd2024.resting``, which also validates the bundle's
``rest_catalog.class_resources`` table.  This module reads the same bundle
declarations, so the feature boundary can answer "what is Focus right now"
without inventing a second resource table or a second rest system.

Class resources are keyed by class id.  Feat resources (origin-feat pools
such as Lucky's Luck Points) live in a sibling ``feat_resources`` table keyed
by feat id: the class table's bucket keys must match the progression classes
exactly, so a feat pool can never be smuggled into a class bucket.  Both
tables share one entry shape, and the canonical state still lands in the same
``resources.class.<id>`` map, so the combat/reducer read path is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from src.rulesets.bundle import LoadedRulesetBundle

from .models import ClassFeatureError


MAXIMUM_FIELDS = (
    "maximum_track", "maximum_fixed", "maximum_ability_modifier",
    "maximum_proficiency_bonus",
)


def _require_id(value: Any, field_name: str) -> str:
    text = str(value or "")
    if not text or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789_.-" for character in text):
        raise ClassFeatureError(f"{field_name} is not a canonical id: {value!r}")
    return text


def _parse_declaration(
    raw_spec: Any, *, owner_id: str, bucket: str, resource_ids: dict[str, Any],
) -> ClassResourceDeclaration:
    """Validate one resource spec shared by class and feat tables."""

    if not isinstance(raw_spec, dict):
        raise ClassFeatureError(f"{bucket}.{owner_id} has an invalid resource")
    resource_id = _require_id(raw_spec.get("id"), f"{bucket}.{owner_id} resource id")
    if resource_id in resource_ids:
        raise ClassFeatureError(f"{bucket}.{owner_id} duplicates {resource_id}")
    maximum_fields = [key for key in MAXIMUM_FIELDS if key in raw_spec]
    if len(maximum_fields) != 1:
        raise ClassFeatureError(f"{bucket}.{owner_id}.{resource_id} needs one maximum")
    if "maximum_proficiency_bonus" in raw_spec and raw_spec["maximum_proficiency_bonus"] is not True:
        raise ClassFeatureError(
            f"{bucket}.{owner_id}.{resource_id} maximum_proficiency_bonus must be true"
        )
    source_ref = str(raw_spec.get("source_ref") or "")
    if not source_ref.startswith("srd-5.2.1:"):
        raise ClassFeatureError(
            f"{bucket}.{owner_id}.{resource_id} source is invalid"
        )
    minimum_level = raw_spec.get("minimum_level", 1)
    if (
        isinstance(minimum_level, bool)
        or not isinstance(minimum_level, int)
        or not 1 <= minimum_level <= 20
    ):
        raise ClassFeatureError(
            f"{bucket}.{owner_id}.{resource_id} minimum level is invalid"
        )
    short_all_from_level = raw_spec.get("short_all_from_level", 99)
    if isinstance(short_all_from_level, bool) or not isinstance(
        short_all_from_level, int,
    ):
        raise ClassFeatureError(
            f"{bucket}.{owner_id}.{resource_id} recovery level is invalid"
        )
    return ClassResourceDeclaration(
        id=resource_id,
        class_id=owner_id,
        minimum_level=minimum_level,
        source_ref=source_ref,
        short_rest=raw_spec.get("short", "none"),
        long_rest=raw_spec.get("long", "none"),
        short_all_from_level=short_all_from_level,
        # 休息表按**职业**键入，说不出"只有某个子职"。`sync_resources` 早就按
        # 这个键删池，但投影读的是这份解析结果——不带着它走，投影就会给月德鲁伊
        # 报一个 store 里根本不存在的自然恢复。
        requires_subclass=str(raw_spec.get("requires_subclass") or ""),
    )


@dataclass(frozen=True, slots=True)
class ClassResourceDeclaration:
    """One declared resource of one class or one feat."""

    id: str
    class_id: str
    minimum_level: int
    source_ref: str
    short_rest: Any
    long_rest: Any
    short_all_from_level: int
    requires_subclass: str = ""

    def recovery(self) -> dict[str, Any]:
        return {
            "short": self.short_rest,
            "long": self.long_rest,
            "short_all_from_level": self.short_all_from_level,
        }


@dataclass(frozen=True, slots=True)
class Dnd2024ClassResourceCatalog:
    """Validated, read-only view of ``rest_catalog.class_resources``."""

    source_ref: str
    by_class: Mapping[str, Mapping[str, ClassResourceDeclaration]]
    by_feat: Mapping[str, Mapping[str, ClassResourceDeclaration]] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> Dnd2024ClassResourceCatalog:
        """An empty declaration catalog, for bundles that ship no rest catalog."""

        return cls(source_ref="", by_class={}, by_feat={})

    @classmethod
    def from_bundle(cls, bundle: LoadedRulesetBundle) -> Dnd2024ClassResourceCatalog:
        raw = bundle.get("rest_catalog", "srd_recovery")
        if raw is None:
            raise ClassFeatureError("D&D 2024 rest catalog is missing")
        raw_classes = raw.get("class_resources")
        if not isinstance(raw_classes, dict):
            raise ClassFeatureError("rest class_resources must be an object")
        by_class: dict[str, dict[str, ClassResourceDeclaration]] = {}
        for raw_class_id, raw_specs in raw_classes.items():
            class_id = _require_id(raw_class_id, "rest class_resources class id")
            if not isinstance(raw_specs, list):
                raise ClassFeatureError(f"class_resources.{class_id} must be an array")
            declarations: dict[str, ClassResourceDeclaration] = {}
            for raw_spec in raw_specs:
                declaration = _parse_declaration(
                    raw_spec, owner_id=class_id, bucket="class_resources",
                    resource_ids=declarations,
                )
                declarations[declaration.id] = declaration
            by_class[class_id] = declarations
        by_feat: dict[str, dict[str, ClassResourceDeclaration]] = {}
        raw_feats = raw.get("feat_resources")
        if raw_feats is not None:
            if not isinstance(raw_feats, dict):
                raise ClassFeatureError("rest feat_resources must be an object")
            for raw_feat_id, raw_specs in raw_feats.items():
                feat_id = _require_id(raw_feat_id, "rest feat_resources feat id")
                if bundle.get("feat", feat_id) is None:
                    raise ClassFeatureError(
                        f"feat_resources.{feat_id} references an unknown feat"
                    )
                if not isinstance(raw_specs, list):
                    raise ClassFeatureError(f"feat_resources.{feat_id} must be an array")
                declarations = {}
                for raw_spec in raw_specs:
                    declaration = _parse_declaration(
                        raw_spec, owner_id=feat_id, bucket="feat_resources",
                        resource_ids=declarations,
                    )
                    declarations[declaration.id] = declaration
                by_feat[feat_id] = declarations
        return cls(
            source_ref=str(raw.get("source_ref") or ""),
            by_class=by_class,
            by_feat=by_feat,
        )

    def declaration(self, class_id: str, resource_id: str) -> ClassResourceDeclaration | None:
        return self.by_class.get(str(class_id), {}).get(str(resource_id))

    def feat_declarations(self, feat_id: str) -> Mapping[str, ClassResourceDeclaration]:
        return self.by_feat.get(str(feat_id), {})


def resource_state(
    character: Mapping[str, Any] | None, resource_id: str,
) -> Mapping[str, Any]:
    """Return the canonical ``resources.class.<id>`` entry, or an empty mapping."""

    resources = character.get("resources") if isinstance(character, Mapping) else None
    resources = resources if isinstance(resources, Mapping) else {}
    class_state = resources.get("class")
    class_state = class_state if isinstance(class_state, Mapping) else {}
    state = class_state.get(str(resource_id))
    return state if isinstance(state, Mapping) else {}


USAGE_SCOPE_LONG_REST = "long_rest"
FEATURE_USAGE_SCOPES = frozenset({USAGE_SCOPE_LONG_REST})

# The only feature declared with a long-rest usage counter today.  The owner is
# part of the identity on purpose: a short feature id alone would let another
# subclass's `overchannel` share the same counter.
OVERCHANNEL_FEATURE_ID = "overchannel"
OVERCHANNEL_OWNER = "subclass:evoker"
OVERCHANNEL_SPELL_CLASS = "class:wizard"


def feature_usage_records(character: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Validated copy of ``features.usage``; a missing key means no uses.

    This is the whole ``count`` contract: entries are identified by
    ``(owner, feature_id, scope)``, so the short id alone is never enough.
    Anything unreadable raises instead of collapsing to zero -- treating a
    corrupted save as "never used" would hand out a free maximized cast.
    """

    features = character.get("features") if isinstance(character, Mapping) else None
    features = features if isinstance(features, Mapping) else {}
    raw = features.get("usage")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ClassFeatureError("features.usage must be an array")
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise ClassFeatureError("features.usage entries must be objects")
        owner = str(item.get("owner") or "")
        feature_id = str(item.get("feature_id") or "")
        scope = str(item.get("scope") or "")
        if not owner or not feature_id:
            raise ClassFeatureError("features.usage needs an owner and a feature id")
        if scope not in FEATURE_USAGE_SCOPES:
            raise ClassFeatureError(f"features.usage scope is unknown: {scope!r}")
        count = item.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ClassFeatureError(
                "features.usage count must be a non-negative integer"
            )
        key = (owner, feature_id, scope)
        if key in seen:
            raise ClassFeatureError(
                f"features.usage duplicates {owner}.{feature_id}"
            )
        seen.add(key)
        records.append({
            "owner": owner, "feature_id": feature_id, "scope": scope, "count": count,
        })
    return records


def feature_usage_count(
    character: Mapping[str, Any] | None,
    owner: str,
    feature_id: str,
    scope: str = USAGE_SCOPE_LONG_REST,
) -> int:
    """How many times ``(owner, feature_id)`` was used in this ``scope``."""

    for record in feature_usage_records(character):
        if (
            record["owner"] == owner
            and record["feature_id"] == feature_id
            and record["scope"] == scope
        ):
            return int(record["count"])
    return 0


def set_feature_usage_count(
    character: dict[str, Any],
    owner: str,
    feature_id: str,
    scope: str,
    count: int,
) -> None:
    """Write one counter; zero drops the record so saves stay compact."""

    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ClassFeatureError("features.usage count must be a non-negative integer")
    if scope not in FEATURE_USAGE_SCOPES:
        raise ClassFeatureError(f"features.usage scope is unknown: {scope!r}")
    if not isinstance(character, dict):
        raise ClassFeatureError("character is not writable")
    records = feature_usage_records(character)
    found = False
    kept: list[dict[str, Any]] = []
    for record in records:
        if (record["owner"], record["feature_id"], record["scope"]) == (
            owner, feature_id, scope,
        ):
            record = {**record, "count": count}
            found = True
        if record["count"]:
            kept.append(record)
    if not found and count:
        kept.append({
            "owner": owner, "feature_id": feature_id, "scope": scope, "count": count,
        })
    _store_usage(character, kept)


def reset_feature_usage(
    character: dict[str, Any], scope: str = USAGE_SCOPE_LONG_REST,
) -> list[dict[str, Any]]:
    """Clear every non-zero counter in ``scope`` and report what was cleared."""

    if scope not in FEATURE_USAGE_SCOPES:
        raise ClassFeatureError(f"features.usage scope is unknown: {scope!r}")
    if not isinstance(character, dict):
        raise ClassFeatureError("character is not writable")
    reset = [
        record for record in feature_usage_records(character)
        if record["scope"] == scope and record["count"]
    ]
    kept = [
        record for record in feature_usage_records(character)
        if not (record["scope"] == scope and record["count"])
    ]
    _store_usage(character, kept)
    return reset


LONG_EFFECTS_KEY = "long_effects"


def long_effects(character):
    """The live long-effect records, defensively copied."""

    raw = (character or {}).get(LONG_EFFECTS_KEY)
    if not isinstance(raw, Mapping):
        return {}
    return {
        str(key): dict(value)
        for key, value in raw.items()
        if isinstance(value, Mapping)
    }


def _expired(effect, now_minutes):
    expires = effect.get("expires_at")
    return (
        isinstance(expires, int)
        and not isinstance(expires, bool)
        and now_minutes >= expires
    )


def long_effect_active(character, effect_id, now_minutes):
    """One live effect, or ``None`` when absent or already expired."""

    effect = long_effects(character).get(str(effect_id))
    if effect is None or _expired(effect, now_minutes):
        return None
    return effect


def fly_speed_from(character, now_minutes=0, *, walk_speed=0):
    """The highest Fly Speed any live long-effect grants.

    多个来源取最高而不是相加：飞行速度不是可以叠加的加值。声明为
    ``speed_from: "walk"`` 的授予（如龙裔展翼）跟随角色当前 Speed；调用方
    未提供当前 Speed 时退回施放当刻记录的快照，保持旧读取方兼容。
    """

    best = 0
    for effect in long_effects(character).values():
        if _expired(effect, now_minutes):
            continue
        detail = effect.get("detail") or {}
        if not isinstance(detail, Mapping):
            continue
        granted = int(detail.get("fly_speed", 0) or 0)
        if detail.get("speed_from") == "walk" and walk_speed > 0:
            granted = int(walk_speed)
        best = max(best, granted)
    return best


def long_effect_size_override(
    character: Any, now_minutes: int | None = None,
) -> str:
    """The size declared by a live long effect, or ``""`` when none is active.

    ``now_minutes=None`` is for reducer replay, where the caller has already
    decided which entries are still present; any ``int`` compares against the
    effect's ``expires_at`` on the same world-clock predicate the view uses.
    """

    raw = (character or {}).get(LONG_EFFECTS_KEY)
    if not isinstance(raw, Mapping):
        return ""
    size = ""
    for effect in raw.values():
        if not isinstance(effect, Mapping):
            continue
        if now_minutes is not None and _expired(effect, now_minutes):
            continue
        detail = effect.get("detail")
        if not isinstance(detail, Mapping):
            continue
        declared = str(detail.get("size") or "")
        if declared:
            size = declared
    return size


def effective_character_size(
    character: Any, now_minutes: int | None = None,
) -> str:
    """The creature's effective size: a live long effect override, else sheet."""

    override = long_effect_size_override(character, now_minutes)
    if override:
        return override
    identity = (character or {}).get("identity") if isinstance(character, Mapping) else None
    if not isinstance(identity, Mapping):
        return ""
    return str(identity.get("size") or "")


def _store_usage(character: dict[str, Any], records: list[dict[str, Any]]) -> None:
    features = character.get("features")
    if not isinstance(features, dict):
        features = {}
        character["features"] = features
    if records:
        features["usage"] = records
    else:
        features.pop("usage", None)


@dataclass(frozen=True, slots=True)
class ResourceDefinition:
    """Presentation-safe view of one class resource the character owns."""

    id: str
    name: str
    current: int
    maximum: int
    minimum_level: int
    source_ref: str
    recovery: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "current": self.current,
            "maximum": self.maximum,
            "minimum_level": self.minimum_level,
            "source_ref": self.source_ref,
            "recovery": dict(self.recovery),
        }
