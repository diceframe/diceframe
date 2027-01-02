"""Pure protocol models for the D&D 2024 character workbench.

This module freezes the line protocol shared by the ``workbench/{plan,
evaluate,commit,sheet}`` endpoints: request and response shapes, the
``plan_id`` digest rule, error-code closure and the JSON-schema snapshot.  It
performs no business computation: deriving plans, evaluating drafts, persisting
a commit and projecting a live sheet belong to the runtime layer.

All models are closed (``extra="forbid"``) and JSON-only.  They exchange plain
dicts across the generic webui boundary, which must not import this package.
"""

from __future__ import annotations

import hashlib
import json
import re
from enum import Enum
from typing import Any, Generic, Literal, Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

import src.rulesets.dnd2024.narrative_profile as _narrative_profile

from .error_codes import (
    ABILITY_ISSUE_CODES,
    ISSUE_CODE_PATTERN,
    WORKBENCH_HTTP_ERROR_CODES,
    WORKBENCH_HTTP_STATUS,
)

CONTRACT_VERSION = 1
MAX_ABILITY_ROLL_HISTORY = 20
ABILITY_ROLL_FORMULA = "4d6kh3"
ABILITY_ROLL_COUNT = 6
ABILITY_ROLL_SIDES = 6
ABILITY_IDS = ("str", "dex", "con", "int", "wis", "cha")
PLAN_AFFECTING_FIELDS = ("class_ref", "species_ref", "background_ref", "subclass_ref")


def _persona_field_limits() -> dict[str, int]:
    return dict(_narrative_profile.FIELD_LIMITS)


def _persona_total_limit() -> int:
    return int(_narrative_profile.TOTAL_LIMIT)


def __getattr__(name: str) -> Any:
    # Derived on access: importing this package eagerly (via runtime) must not
    # freeze the shared narrative-profile limits before callers read them.
    if name == "PERSONA_FIELD_LIMITS":
        return _persona_field_limits()
    if name == "PERSONA_TOTAL_LIMIT":
        return _persona_total_limit()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_PLAN_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_OPERATION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")
_PROJECTION_REVISION_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
_ROLL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_ISSUE_CODE_RE = re.compile(ISSUE_CODE_PATTERN)


class RequirementKind(str, Enum):
    CHOICE = "choice"
    FEAT = "feat"
    ASI = "asi"
    SKILL = "skill"
    SPELL = "spell"
    SUBCLASS = "subclass"
    FEATURE_OPTION = "feature_option"
    EQUIPMENT = "equipment"
    TEXT = "text"
    ABILITIES = "abilities"
    PERSONA = "persona"


class AutomationLevel(str, Enum):
    DETERMINISTIC = "deterministic"
    GUIDED = "guided"
    REFERENCE = "reference"


class DepthLayer(str, Enum):
    GUIDED = "guided"
    FULL = "full"
    WORKSHOP = "workshop"


class IssueSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Readiness(str, Enum):
    INCOMPLETE = "incomplete"
    READY = "ready"


class AbilityStatus(str, Enum):
    NOT_APPLICABLE = "not_applicable"
    VERIFIED = "verified"
    MANUAL = "manual"
    UNVERIFIED = "unverified"


class PersonaSlotKey(str, Enum):
    PRONOUNS = "pronouns"
    PERSONALITY = "personality"
    BACKSTORY = "backstory"
    APPEARANCE = "appearance"
    IDEALS = "ideals"
    BONDS = "bonds"
    FLAWS = "flaws"


class SuggestionSlot(str, Enum):
    PERSONALITY = "personality"
    IDEALS = "ideals"
    BONDS = "bonds"
    FLAWS = "flaws"


class SheetSectionKind(str, Enum):
    IDENTITY = "identity"
    ABILITIES = "abilities"
    SKILLS = "skills"
    FEATURES = "features"
    SPELLS = "spells"
    EQUIPMENT = "equipment"
    PERSONA = "persona"


class SectionAvailability(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class SheetDiffChange(str, Enum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


class PlanMode(str, Enum):
    CREATION = "creation"
    ADVANCEMENT = "advancement"


class TargetKind(str, Enum):
    CARD = "card"
    SEAT = "seat"


class _ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _non_empty(value: str) -> bool:
    return bool(value and value.strip())


def _target_payload(target: WorkbenchTarget | dict[str, Any] | None) -> dict[str, Any] | None:
    if target is None:
        return None
    if isinstance(target, WorkbenchTarget):
        return target.model_dump(mode="json", exclude_none=True)
    validated = WorkbenchTarget.model_validate(target)
    return validated.model_dump(mode="json", exclude_none=True)


def compute_plan_id(
    *,
    rule_id: str,
    mode: str | PlanMode,
    target: WorkbenchTarget | dict[str, Any] | None,
    target_level: int,
    inputs: dict[str, Any],
    content_version: str,
    projection_revision: str,
) -> str:
    """Deterministic sha256 identifying one plan request."""

    mode_value = mode.value if isinstance(mode, Enum) else mode
    canonical = json.dumps(
        {
            "v": CONTRACT_VERSION,
            "rule_id": rule_id,
            "mode": mode_value,
            "target": _target_payload(target),
            "target_level": target_level,
            "inputs": inputs,
            "content_version": content_version,
            "projection_revision": projection_revision,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _clean_ref(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def extract_plan_inputs(draft: dict[str, Any]) -> dict[str, str | None]:
    """Extract the four plan-affecting refs from a builder draft verbatim."""

    features = draft.get("features")
    subclass_ref = (
        _clean_ref(features.get("subclass_ref"))
        if isinstance(features, dict)
        else None
    )
    return {
        "class_ref": _clean_ref(draft.get("class_ref")),
        "species_ref": _clean_ref(draft.get("species_ref")),
        "background_ref": _clean_ref(draft.get("background_ref")),
        "subclass_ref": subclass_ref,
    }


class WorkbenchTarget(_ClosedModel):
    kind: TargetKind
    card_id: str | None = None
    game_key: str | None = None
    user_id: str | None = None

    @model_validator(mode="after")
    def _check_target(self) -> Self:
        if self.kind == TargetKind.CARD:
            if not self.card_id or not self.card_id.strip():
                raise ValueError("card target requires a non-empty card_id")
            if self.game_key is not None or self.user_id is not None:
                raise ValueError("card target must not carry game_key or user_id")
        else:
            if not self.game_key or not self.game_key.strip():
                raise ValueError("seat target requires a non-empty game_key")
            if not self.user_id or not self.user_id.strip():
                raise ValueError("seat target requires a non-empty user_id")
            if self.card_id is not None:
                raise ValueError("seat target must not carry card_id")
        return self


class PlanRequest(_ClosedModel):
    mode: PlanMode
    draft: dict[str, Any]
    target_level: int | None = None
    target: WorkbenchTarget | None = None

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode == PlanMode.CREATION:
            if self.target_level not in (None, 1):
                raise ValueError("creation plans target level 1")
            if self.target is not None:
                raise ValueError("creation plans must not carry a target")
        else:
            if self.target_level is None or not 1 <= self.target_level <= 20:
                raise ValueError("advancement plans require target_level between 1 and 20")
            if self.target is None:
                raise ValueError("advancement plans require a target")
        return self


class EvaluateRequest(_ClosedModel):
    plan_id: str
    draft_revision: int
    draft: dict[str, Any]
    target: WorkbenchTarget | None = None

    @field_validator("plan_id")
    @classmethod
    def _check_plan_id(cls, value: str) -> str:
        if not _PLAN_ID_RE.fullmatch(value):
            raise ValueError("plan_id must be a 64-character lowercase hex digest")
        return value

    @field_validator("draft_revision")
    @classmethod
    def _check_draft_revision(cls, value: int) -> int:
        if value < 0:
            raise ValueError("draft_revision must be non-negative")
        return value


class CommitRequest(_ClosedModel):
    plan_id: str
    operation_id: str
    expected_revision: int | None = None
    draft_revision: int
    draft: dict[str, Any]
    target: WorkbenchTarget | None = None

    @field_validator("plan_id")
    @classmethod
    def _check_plan_id(cls, value: str) -> str:
        if not _PLAN_ID_RE.fullmatch(value):
            raise ValueError("plan_id must be a 64-character lowercase hex digest")
        return value

    @field_validator("operation_id")
    @classmethod
    def _check_operation_id(cls, value: str) -> str:
        if not _OPERATION_ID_RE.fullmatch(value):
            raise ValueError("operation_id must be 1-160 characters of [A-Za-z0-9._:-]")
        return value

    @field_validator("draft_revision")
    @classmethod
    def _check_draft_revision(cls, value: int) -> int:
        if value < 0:
            raise ValueError("draft_revision must be non-negative")
        return value

    @field_validator("expected_revision")
    @classmethod
    def _check_expected_revision(cls, value: int | None) -> int | None:
        if value is not None and value < 0:
            raise ValueError("expected_revision must be non-negative")
        return value


class SheetRequest(_ClosedModel):
    character: dict[str, Any]
    target: WorkbenchTarget | None = None

    @field_validator("character")
    @classmethod
    def _check_character(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value.get("ruleset_character"), dict):
            raise ValueError("character must contain a ruleset_character object")
        return value


class AbilityRollDie(_ClosedModel):
    dice: list[int]
    dropped: int
    total: int

    @field_validator("dice")
    @classmethod
    def _check_dice(cls, value: list[int]) -> list[int]:
        if len(value) != 4:
            raise ValueError("a die must contain four d6 faces")
        if any(face < 1 or face > 6 for face in value):
            raise ValueError("die faces must be between 1 and 6")
        return value

    @model_validator(mode="after")
    def _check_totals(self) -> Self:
        if self.dropped != min(self.dice):
            raise ValueError("dropped must equal the lowest die face")
        if self.total != sum(self.dice) - self.dropped:
            raise ValueError("total must equal sum(dice) - dropped")
        return self


class AbilityRoll(_ClosedModel):
    mode: Literal["rolled", "manual"]
    roll_id: str | None
    formula: str | None
    rolls: list[AbilityRollDie]
    values: list[int]

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode == "rolled":
            if not self.roll_id or not _ROLL_ID_RE.fullmatch(self.roll_id):
                raise ValueError("rolled mode requires a valid roll_id")
            if self.formula != ABILITY_ROLL_FORMULA:
                raise ValueError("rolled mode requires formula 4d6kh3")
            if len(self.rolls) != ABILITY_ROLL_COUNT:
                raise ValueError("rolled mode requires six dice groups")
            expected = sorted((die.total for die in self.rolls), reverse=True)
            if self.values != expected:
                raise ValueError("values must equal the retained totals sorted descending")
        else:
            if self.roll_id is not None or self.formula is not None:
                raise ValueError("manual mode must not carry roll_id or formula")
            if self.rolls != []:
                raise ValueError("manual mode must not carry dice groups")
            if len(self.values) != ABILITY_ROLL_COUNT:
                raise ValueError("manual mode requires six values")
            if any(value < 3 or value > 18 for value in self.values):
                raise ValueError("manual values must be between 3 and 18")
        return self


class LegacyAbilityRoll(_ClosedModel):
    mode: Literal["unverified"]
    source: Literal["legacy"]


class Issue(_ClosedModel):
    code: str
    severity: IssueSeverity = IssueSeverity.ERROR
    requirement_id: str | None = None
    field: str | None = None
    params: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    message: str | None = None

    @field_validator("code")
    @classmethod
    def _check_code(cls, value: str) -> str:
        if not _ISSUE_CODE_RE.fullmatch(value):
            raise ValueError("issue code must be snake_case")
        return value


class PlanOption(_ClosedModel):
    ref: str
    name: str
    description: str | None = None
    source_ref: str | None = None
    facts: dict[str, Any] = Field(default_factory=dict)
    available: bool = True
    unavailable_reasons: list[Issue] = Field(default_factory=list)
    automation_level: AutomationLevel | None = None

    @field_validator("ref", "name")
    @classmethod
    def _check_identity(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("option ref and name must be non-empty")
        return value

    @model_validator(mode="after")
    def _check_availability(self) -> Self:
        if self.available and self.unavailable_reasons:
            raise ValueError("available options must not carry unavailable_reasons")
        if not self.available and not self.unavailable_reasons:
            raise ValueError("unavailable options require unavailable_reasons")
        return self


class AbilityRollSpec(_ClosedModel):
    formula: Literal["4d6kh3"] = "4d6kh3"
    count: Literal[6] = 6
    modes: list[Literal["roll", "manual"]] = Field(
        default_factory=lambda: ["roll", "manual"],
    )

    @field_validator("modes")
    @classmethod
    def _check_modes(cls, value: list[Literal["roll", "manual"]]) -> list[Literal["roll", "manual"]]:
        if not value or len(value) != len(set(value)):
            raise ValueError("modes must be a non-empty deduplicated list")
        return value


class AbilityMethodSpec(_ClosedModel):
    id: Literal["standard_array", "point_buy", "rolled"]
    automation_level: AutomationLevel
    source_ref: str | None = None
    values: list[int] | None = None
    budget: int | None = None
    costs: dict[str, int] | None = None
    roll: AbilityRollSpec | None = None

    @model_validator(mode="after")
    def _check_method(self) -> Self:
        if self.id == "standard_array":
            if self.values != [15, 14, 13, 12, 10, 8]:
                raise ValueError("standard_array requires [15, 14, 13, 12, 10, 8]")
            if self.budget is not None or self.costs is not None or self.roll is not None:
                raise ValueError("standard_array must not carry budget, costs or roll")
        elif self.id == "point_buy":
            if self.budget != 27:
                raise ValueError("point_buy requires budget 27")
            if not self.costs:
                raise ValueError("point_buy requires non-empty costs")
            if self.values is not None or self.roll is not None:
                raise ValueError("point_buy must not carry values or roll")
        else:
            if self.roll is None:
                raise ValueError("rolled requires a roll specification")
            if self.values is not None or self.budget is not None or self.costs is not None:
                raise ValueError("rolled must not carry values, budget or costs")
        return self


class AbilitiesRequirement(_ClosedModel):
    methods: list[AbilityMethodSpec]
    default_method: Literal["standard_array"] = "standard_array"
    manual_min: int = 3
    manual_max: int = 18
    recommended_values: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_abilities(self) -> Self:
        if [method.id for method in self.methods] != ["standard_array", "point_buy", "rolled"]:
            raise ValueError("methods must be standard_array, point_buy, rolled in order")
        if self.manual_min >= self.manual_max:
            raise ValueError("manual_min must be lower than manual_max")
        for key, value in self.recommended_values.items():
            if key not in ABILITY_IDS:
                raise ValueError(f"unknown ability id in recommended_values: {key}")
            if value < 3 or value > 18:
                raise ValueError("recommended_values must be between 3 and 18")
        return self


class PersonaSlot(_ClosedModel):
    key: PersonaSlotKey
    label: str
    limit: int
    required: bool = False

    @field_validator("limit")
    @classmethod
    def _check_limit(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("slot limit must be positive")
        return value


class PersonaSuggestion(_ClosedModel):
    slot: SuggestionSlot
    text: str
    source_ref: str

    @field_validator("text", "source_ref")
    @classmethod
    def _check_text(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("suggestion text and source_ref must be non-empty")
        return value


class PersonaRequirement(_ClosedModel):
    slots: list[PersonaSlot]
    total_limit: int = Field(
        default_factory=_persona_total_limit,
        json_schema_extra={"default": _persona_total_limit()},
    )
    suggestions: list[PersonaSuggestion] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_slots(self) -> Self:
        limits = _persona_field_limits()
        expected_keys = list(limits)
        if [slot.key.value for slot in self.slots] != expected_keys:
            raise ValueError("persona slots must follow the seven field keys in order")
        for slot in self.slots:
            if slot.limit != limits[slot.key.value]:
                raise ValueError("persona slot limits must match the shared field limits")
        if self.total_limit != _persona_total_limit():
            raise ValueError("persona total_limit must match the shared summary budget")
        return self


class Persona(_ClosedModel):
    pronouns: str = ""
    appearance: str = ""
    personality: str = ""
    backstory: str = ""
    ideals: str = ""
    bonds: str = ""
    flaws: str = ""

    @model_validator(mode="after")
    def _check_limits(self) -> Self:
        for key, limit in _persona_field_limits().items():
            value = getattr(self, key)
            if len(value) > limit:
                raise ValueError(f"persona field {key} exceeds its limit of {limit}")
        return self


class Requirement(_ClosedModel):
    id: str
    kind: RequirementKind
    title: str
    description: str | None = None
    guidance: str | None = None
    required: bool = True
    default_layer: DepthLayer = DepthLayer.GUIDED
    options: list[PlanOption] = Field(default_factory=list)
    recommended_refs: list[str] = Field(default_factory=list)
    default_refs: list[str] = Field(default_factory=list)
    total_options: int | None = None
    min_selections: int = 0
    max_selections: int | None = None
    abilities: AbilitiesRequirement | None = None
    persona: PersonaRequirement | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id", "title")
    @classmethod
    def _check_identity(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("requirement id and title must be non-empty")
        return value

    @model_validator(mode="after")
    def _check_requirement(self) -> Self:
        if (self.kind == RequirementKind.ABILITIES) != (self.abilities is not None):
            raise ValueError("abilities payload must appear exactly on abilities requirements")
        if (self.kind == RequirementKind.PERSONA) != (self.persona is not None):
            raise ValueError("persona payload must appear exactly on persona requirements")
        refs = {option.ref for option in self.options}
        if len(refs) != len(self.options):
            raise ValueError("option refs must be unique within a requirement")
        if self.options:
            if any(ref not in refs for ref in self.recommended_refs):
                raise ValueError("recommended_refs must reference existing options")
            if any(ref not in refs for ref in self.default_refs):
                raise ValueError("default_refs must reference existing options")
        if self.total_options is not None and self.total_options < len(self.options):
            raise ValueError("total_options must not be lower than listed options")
        if self.max_selections is not None and self.max_selections < self.min_selections:
            raise ValueError("max_selections must not be lower than min_selections")
        return self


class CharacterPlan(_ClosedModel):
    plan_id: str
    rule_id: str
    mode: PlanMode
    target_level: int
    current_level: int | None = None
    target: WorkbenchTarget | None = None
    content_version: str
    projection_revision: str
    inputs: dict[str, Any]
    requirements: list[Requirement]

    @model_validator(mode="after")
    def _check_plan(self) -> Self:
        if not _PLAN_ID_RE.fullmatch(self.plan_id):
            raise ValueError("plan_id must be a 64-character lowercase hex digest")
        if not _non_empty(self.rule_id):
            raise ValueError("rule_id must be non-empty")
        if not _non_empty(self.content_version):
            raise ValueError("content_version must be non-empty")
        if not _PROJECTION_REVISION_RE.fullmatch(self.projection_revision):
            raise ValueError("projection_revision has an invalid shape")
        if self.mode == PlanMode.CREATION:
            if self.target_level != 1:
                raise ValueError("creation plans target level 1")
            if self.current_level is not None:
                raise ValueError("creation plans must not carry current_level")
            if self.target is not None:
                raise ValueError("creation plans must not carry a target")
        else:
            if self.current_level is None or not 1 <= self.current_level <= 19:
                raise ValueError("advancement plans require current_level between 1 and 19")
            if self.target_level != self.current_level + 1:
                raise ValueError("advancement plans advance exactly one level")
            if self.target is None:
                raise ValueError("advancement plans require a target")
        if any(key not in PLAN_AFFECTING_FIELDS for key in self.inputs):
            raise ValueError("inputs may only contain plan-affecting fields")
        ids = [requirement.id for requirement in self.requirements]
        if len(ids) != len(set(ids)):
            raise ValueError("requirement ids must be unique")
        if self.mode == PlanMode.ADVANCEMENT and any(
            requirement.kind == RequirementKind.EQUIPMENT
            for requirement in self.requirements
        ):
            raise ValueError("advancement plans must not contain equipment requirements")
        expected = compute_plan_id(
            rule_id=self.rule_id,
            mode=self.mode.value,
            target=self.target,
            target_level=self.target_level,
            inputs=self.inputs,
            content_version=self.content_version,
            projection_revision=self.projection_revision,
        )
        if self.plan_id != expected:
            raise ValueError("plan_id does not match the canonical plan inputs")
        return self


class SheetCounts(_ClosedModel):
    filled: int
    empty: int

    @field_validator("filled", "empty")
    @classmethod
    def _check_count(cls, value: int) -> int:
        if value < 0:
            raise ValueError("sheet counts must be non-negative")
        return value


class SheetEntry(_ClosedModel):
    id: str
    label: str
    value: str
    detail: str | None = None
    source_ref: str | None = None
    tags: list[str] = Field(default_factory=list)
    automation_level: AutomationLevel | None = None

    @field_validator("id", "label")
    @classmethod
    def _check_identity(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("sheet entry id and label must be non-empty")
        return value


class SheetEmptySlot(_ClosedModel):
    id: str
    label: str
    reason: str | None = None
    requirement_id: str | None = None

    @field_validator("id", "label")
    @classmethod
    def _check_identity(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("empty slot id and label must be non-empty")
        return value


class SheetSection(_ClosedModel):
    id: str
    kind: SheetSectionKind
    title: str
    availability: SectionAvailability = SectionAvailability.AVAILABLE
    counts: SheetCounts
    entries: list[SheetEntry] = Field(default_factory=list)
    empty_slots: list[SheetEmptySlot] = Field(default_factory=list)

    @field_validator("id", "title")
    @classmethod
    def _check_identity(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("section id and title must be non-empty")
        return value

    @model_validator(mode="after")
    def _check_counts(self) -> Self:
        if self.counts.filled != len(self.entries):
            raise ValueError("counts.filled must equal the number of entries")
        if self.counts.empty != len(self.empty_slots):
            raise ValueError("counts.empty must equal the number of empty slots")
        entry_ids = [entry.id for entry in self.entries]
        if len(entry_ids) != len(set(entry_ids)):
            raise ValueError("entry ids must be unique within a section")
        slot_ids = [slot.id for slot in self.empty_slots]
        if len(slot_ids) != len(set(slot_ids)):
            raise ValueError("empty slot ids must be unique within a section")
        return self


class CharacterSheetProjection(_ClosedModel):
    sections: list[SheetSection]

    @model_validator(mode="after")
    def _check_sections(self) -> Self:
        ids = [section.id for section in self.sections]
        if len(ids) != len(set(ids)):
            raise ValueError("section ids must be unique")
        return self


class SheetDiffEntry(_ClosedModel):
    change: SheetDiffChange
    section_id: str
    entry_id: str
    label: str
    before: str | None = None
    after: str | None = None

    @model_validator(mode="after")
    def _check_change(self) -> Self:
        if self.change == SheetDiffChange.ADDED:
            if self.before is not None or not _non_empty(self.after or ""):
                raise ValueError("added entries require an after value and no before value")
        elif self.change == SheetDiffChange.REMOVED:
            if not _non_empty(self.before or "") or self.after is not None:
                raise ValueError("removed entries require a before value and no after value")
        else:
            if not _non_empty(self.before or "") or not _non_empty(self.after or ""):
                raise ValueError("changed entries require both before and after values")
            if self.before == self.after:
                raise ValueError("changed entries require different before and after values")
        return self


class SheetDiff(_ClosedModel):
    entries: list[SheetDiffEntry] = Field(default_factory=list)


class Evaluation(_ClosedModel):
    rule_id: str
    plan_id: str
    draft_revision: int
    content_version: str
    projection_revision: str
    expected_revision: int | None = None
    sheet: CharacterSheetProjection
    diff: SheetDiff | None = None
    issues: list[Issue] = Field(default_factory=list)
    readiness: Readiness
    ability_status: AbilityStatus

    @model_validator(mode="after")
    def _check_evaluation(self) -> Self:
        if not _PLAN_ID_RE.fullmatch(self.plan_id):
            raise ValueError("plan_id must be a 64-character lowercase hex digest")
        if self.draft_revision < 0:
            raise ValueError("draft_revision must be non-negative")
        if self.expected_revision is not None and self.expected_revision < 0:
            raise ValueError("expected_revision must be non-negative")
        if not _non_empty(self.content_version):
            raise ValueError("content_version must be non-empty")
        if not _PROJECTION_REVISION_RE.fullmatch(self.projection_revision):
            raise ValueError("projection_revision has an invalid shape")
        has_error = any(issue.severity == IssueSeverity.ERROR for issue in self.issues)
        if self.readiness == Readiness.READY and has_error:
            raise ValueError("ready evaluations must not contain error issues")
        if self.readiness == Readiness.INCOMPLETE and not has_error:
            raise ValueError("incomplete evaluations must contain at least one error issue")
        return self


class CommitResult(_ClosedModel):
    mode: PlanMode
    plan_id: str
    operation_id: str
    replayed: bool = False
    content_version: str
    projection_revision: str
    revision: int | None = None
    character: dict[str, Any]
    sheet: CharacterSheetProjection

    @model_validator(mode="after")
    def _check_commit(self) -> Self:
        if not _PLAN_ID_RE.fullmatch(self.plan_id):
            raise ValueError("plan_id must be a 64-character lowercase hex digest")
        if not _OPERATION_ID_RE.fullmatch(self.operation_id):
            raise ValueError("operation_id must be 1-160 characters of [A-Za-z0-9._:-]")
        if not _non_empty(self.content_version):
            raise ValueError("content_version must be non-empty")
        if not _PROJECTION_REVISION_RE.fullmatch(self.projection_revision):
            raise ValueError("projection_revision has an invalid shape")
        if self.mode == PlanMode.ADVANCEMENT:
            if self.revision is None or self.revision < 1:
                raise ValueError("advancement commits require a revision of at least 1")
        elif self.revision is not None:
            raise ValueError("creation commits must not carry a revision")
        return self


class SheetResult(_ClosedModel):
    rule_id: str
    content_version: str
    projection_revision: str
    ability_status: AbilityStatus
    sheet: CharacterSheetProjection

    @model_validator(mode="after")
    def _check_sheet_result(self) -> Self:
        if not _non_empty(self.rule_id):
            raise ValueError("rule_id must be non-empty")
        if not _non_empty(self.content_version):
            raise ValueError("content_version must be non-empty")
        if not _PROJECTION_REVISION_RE.fullmatch(self.projection_revision):
            raise ValueError("projection_revision has an invalid shape")
        return self


T = TypeVar("T")


class WorkbenchSuccess(_ClosedModel, Generic[T]):
    ok: Literal[True] = True
    contract_version: int = CONTRACT_VERSION
    result: T

    @field_validator("contract_version")
    @classmethod
    def _check_contract_version(cls, value: int) -> int:
        if value != CONTRACT_VERSION:
            raise ValueError("unsupported contract_version")
        return value


class WorkbenchError(_ClosedModel):
    ok: Literal[False] = False
    contract_version: int = CONTRACT_VERSION
    error_code: str
    error: str
    issues: list[Issue] = Field(default_factory=list)

    @field_validator("contract_version")
    @classmethod
    def _check_contract_version(cls, value: int) -> int:
        if value != CONTRACT_VERSION:
            raise ValueError("unsupported contract_version")
        return value

    @field_validator("error_code")
    @classmethod
    def _check_error_code(cls, value: str) -> str:
        if value not in WORKBENCH_HTTP_ERROR_CODES:
            raise ValueError("error_code is not part of the workbench HTTP error table")
        return value

    @field_validator("error")
    @classmethod
    def _check_error(cls, value: str) -> str:
        if not _non_empty(value):
            raise ValueError("error must be non-empty")
        return value

    @model_serializer(mode="wrap")
    def _serialize(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict) and not data.get("issues"):
            data.pop("issues", None)
        return data


PlanResponse = WorkbenchSuccess[CharacterPlan]
EvaluateResponse = WorkbenchSuccess[Evaluation]
CommitResponse = WorkbenchSuccess[CommitResult]
SheetResponse = WorkbenchSuccess[SheetResult]

_ENUMS: dict[str, type[Enum]] = {
    "RequirementKind": RequirementKind,
    "AutomationLevel": AutomationLevel,
    "DepthLayer": DepthLayer,
    "IssueSeverity": IssueSeverity,
    "Readiness": Readiness,
    "AbilityStatus": AbilityStatus,
    "PersonaSlotKey": PersonaSlotKey,
    "SuggestionSlot": SuggestionSlot,
    "SheetSectionKind": SheetSectionKind,
    "SectionAvailability": SectionAvailability,
    "SheetDiffChange": SheetDiffChange,
    "PlanMode": PlanMode,
    "TargetKind": TargetKind,
}

_MODELS: dict[str, Any] = {
    "WorkbenchTarget": WorkbenchTarget,
    "PlanRequest": PlanRequest,
    "EvaluateRequest": EvaluateRequest,
    "CommitRequest": CommitRequest,
    "SheetRequest": SheetRequest,
    "AbilityRollDie": AbilityRollDie,
    "AbilityRoll": AbilityRoll,
    "LegacyAbilityRoll": LegacyAbilityRoll,
    "Issue": Issue,
    "PlanOption": PlanOption,
    "AbilityRollSpec": AbilityRollSpec,
    "AbilityMethodSpec": AbilityMethodSpec,
    "AbilitiesRequirement": AbilitiesRequirement,
    "PersonaSlot": PersonaSlot,
    "PersonaSuggestion": PersonaSuggestion,
    "PersonaRequirement": PersonaRequirement,
    "Persona": Persona,
    "Requirement": Requirement,
    "CharacterPlan": CharacterPlan,
    "SheetCounts": SheetCounts,
    "SheetEntry": SheetEntry,
    "SheetEmptySlot": SheetEmptySlot,
    "SheetSection": SheetSection,
    "CharacterSheetProjection": CharacterSheetProjection,
    "SheetDiffEntry": SheetDiffEntry,
    "SheetDiff": SheetDiff,
    "Evaluation": Evaluation,
    "CommitResult": CommitResult,
    "SheetResult": SheetResult,
    "WorkbenchSuccess": WorkbenchSuccess,
    "WorkbenchError": WorkbenchError,
}


def contract_schema() -> dict[str, Any]:
    """Deterministic JSON-schema snapshot of the frozen workbench contract."""

    return {
        "schema": "diceframe.character_workbench.contract",
        "contract_version": CONTRACT_VERSION,
        "enums": {
            name: [member.value for member in enum_cls]
            for name, enum_cls in _ENUMS.items()
        },
        "error_codes": dict(WORKBENCH_HTTP_STATUS),
        "issue_codes": list(ABILITY_ISSUE_CODES),
        "plan_affecting_fields": list(PLAN_AFFECTING_FIELDS),
        "models": {
            name: model.model_json_schema()
            for name, model in _MODELS.items()
        },
    }
