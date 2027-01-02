"""Shared errors for invalid module-selection payloads."""
from src.localization.messages import t


def invalid_selection() -> dict[str, object]:
    return {
        "ok": False,
        "error_code": "module_selection_invalid",
        "error": t("webui.services.module_selection_creation.selection_invalid"),
    }
