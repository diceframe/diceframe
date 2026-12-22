"""Read-only projection of active D&D party companions for roster UIs."""

from __future__ import annotations

from typing import Any

from src.engine.modules import ruleset_runtime


def project_party_companions(instance: Any) -> list[dict[str, str]]:
    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, dict) else None
    companions = party.get("companions") if isinstance(party, dict) else None
    if not isinstance(companions, dict):
        return []
    rows: list[dict[str, str]] = []
    for companion_id in sorted(companions):
        companion = companions.get(companion_id)
        if not isinstance(companion, dict) or not companion.get("active", True):
            continue
        canonical = companion.get("ruleset_character")
        canonical = canonical if isinstance(canonical, dict) else {}
        identity = canonical.get("identity")
        identity = identity if isinstance(identity, dict) else {}
        name = str(
            companion.get("name")
            or identity.get("name")
            or canonical.get("character_name")
            or companion_id
        ).strip()[:80]
        rows.append({"id": str(companion_id), "name": name or str(companion_id)})
    return rows
