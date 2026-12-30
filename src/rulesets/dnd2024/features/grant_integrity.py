"""Referential integrity for the *grant* side of class features.

``validate_owner_grant`` owns one direction: a declaration must be granted by
the class or subclass table that owns it.  The opposite direction had no owner,
and it cannot be folded into that module because the two sides live in different
catalogs.  The resolver treats an unresolvable id as absent -- ``_key_for_grant``
returns ``None`` and the id is dropped -- so a character reaching the level a
subclass table promised silently gains nothing: no error, no log, no failing
test.  Six subclass grants were in exactly that state when this check was added.

Scope note: only subclass tables are checked.  A class table's
``features_by_level`` legitimately carries process slots -- ``subclass_feature``,
``spellcasting``, ``weapon_mastery``, ``extra_attack``, ``<class>_subclass`` --
that no catalog declares and nothing resolves by design; checking them would
reject a valid catalog dozens of times over.  Covering that table needs those
slots modelled first, which is a content decision, not an integrity check.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from .errors import ClassFeatureError


class Declaration(Protocol):
    """What this check needs from a declaration; ``ClassFeatureDefinition`` fits.

    Read-only properties, not attributes: the declaration is a frozen dataclass,
    and a writable Protocol attribute would reject it structurally.
    """

    @property
    def id(self) -> str: ...

    @property
    def owner(self) -> str: ...


class ProgressionCatalog(Protocol):
    """The granting table; ``Dnd2024ProgressionCatalog`` fits."""

    subclasses: Mapping[str, Mapping[str, Any]]


def validate_subclass_grants_resolve(
    declarations: Iterable[Declaration],
    progression_catalog: ProgressionCatalog,
) -> int:
    """Fail closed when a subclass grant names an id nothing declares.

    An id is resolved for a subclass grant when it is declared by that subclass
    or by its class: several pre-existing subclass features were declared under
    the class owner before owner scoping existed (``fleet_step`` is one), and
    that shape is legal.

    Returns the number of grants checked, so a caller can assert the walk ran
    rather than trusting that "no exception" means "nothing to check".
    """

    owners_by_id: dict[str, set[str]] = {}
    for declaration in declarations:
        owners_by_id.setdefault(declaration.id, set()).add(declaration.owner)

    checked = 0
    for subclass in progression_catalog.subclasses.values():
        class_id = str(subclass["class_ref"]).removeprefix("class:")
        subclass_id = str(subclass["id"])
        subclass_owner = f"subclass:{subclass_id}"
        accepted = {f"class:{class_id}", subclass_owner}
        for level, feature_ids in subclass["feature_ids_by_level"].items():
            for feature_id in feature_ids:
                checked += 1
                if owners_by_id.get(feature_id, set()) & accepted:
                    continue
                declared_by = sorted(owners_by_id.get(feature_id, set()))
                state = f"declared only by {declared_by}" if declared_by else "not declared at all"
                raise ClassFeatureError(
                    f"subclass {subclass_id} (class {class_id}) grants {feature_id} "
                    f"at level {level}, but the catalog resolves it for neither "
                    f"{sorted(accepted)}: {state}"
                )
    return checked
