"""First-party 5E 2024 SRD professional ruleset runtime."""

from src.rulesets.dnd2024.runtime import Dnd2024Runtime

# DNDMOD-04：把本 runtime 的 declared-catalog 装载契约注册到 generic registry
# seam（``src.rulesets.module_catalogs``）。注册点放在 runtime 包入口——只要这个
# runtime 可用，generic 安装/预览校验就一定能问到它的 catalog 契约，不依赖
# "恰好先同步过一次 catalog"。
from src.rulesets.dnd2024.content.catalog import (  # noqa: E402
    load_catalog_dir as _load_catalog_dir,
    validate_catalog_source as _validate_catalog_source,
)
from src.rulesets.module_catalogs import (  # noqa: E402
    register_module_catalog_loader as _register_module_catalog_loader,
    register_module_catalog_validator as _register_module_catalog_validator,
)

_register_module_catalog_loader("core:dnd2024", _load_catalog_dir)
_register_module_catalog_validator("core:dnd2024", _validate_catalog_source)

# C0：把本 runtime 的 kind 契约描述符注册到中立注册表（键 (owner_runtime,
# kind)）；与上面的 catalog 注册同一模式——runtime 可用即表在。
from src.rulesets.dnd2024.content import kind_contracts as _kind_contracts  # noqa: E402,F401

# T02 / T09：本 runtime 声明并注册统一导入 adapter（legacy Plan v1 + tactical Plan v2）到中立分派宿主
# （``src.content_modules.import_profiles``）；公共宿主与 CLI/网页都不认识 D&D，
# 只按 runtime/profile 身份解析。与上面同模式：runtime 可用即表在。
from src.rulesets.dnd2024 import import_adapter as _import_adapter  # noqa: E402,F401

__all__ = ["Dnd2024Runtime"]
