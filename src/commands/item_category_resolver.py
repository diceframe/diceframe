"""战利品物品分类规则加载。

从 state_update_applier 拆出的物品分类表加载逻辑：
按世界规则 JSON 的 item_categories 加载，规则未定义时回退内置表。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from src.compat.callbacks import load_world_template as load_world_template_compat
from src.engine.game_instance import GameInstance
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem

logger = logging.getLogger("trpg")

# 兜底分类表：覆盖常见武器/防具/消耗品/杂项，
# 避免「步兵长剑」「硬牛皮甲」这种装备被堆到道具栏（issue #9）
_DEFAULT_ITEM_CATEGORIES: dict[str, list[str]] = {
    "equipment": [
        "剑", "刀", "弓", "弩", "法杖", "匕首", "弯刀", "巨剑", "长矛",
        "矛", "钉头锤", "锤", "战锤", "斧", "盾", "皮甲", "链甲", "板甲",
        "袍", "靴", "手套", "头盔", "披风", "护腕", "项链", "戒指",
        "铠甲", "护甲", "胸甲", "腿甲", "臂甲", "护肩", "甲",
    ],
    "consumable": [
        "药水", "卷轴", "药剂", "干粮", "绷带", "解毒剂", "炸弹",
        "符咒", "火把", "箭矢", "弩箭", "口粮", "水壶",
    ],
    "misc": [
        "石头", "宝石", "水晶", "背包", "绳索", "灯笼", "金币",
    ],
    "key_item": [
        "钥匙", "地图", "信", "信件", "令牌", "凭证", "通行证",
        "徽章", "笔记", "手稿", "档案", "线索", "契约", "访问卡",
    ],
}


class ItemCategoryResolver:
    """按世界规则加载物品分类表，规则未定义时回退内置表。"""

    def __init__(
        self,
        rules_dir: Path,
        worlds_dir: Path | None,
        load_world_template: Callable[[str, str], dict],
    ):
        self.rules_dir = rules_dir
        self.worlds_dir = worlds_dir
        self._load_world_template = load_world_template

    def load_categories(self, instance: GameInstance) -> dict[str, list[str]]:
        rule_cats: dict[str, list[str]] = {}
        language = str(getattr(instance, "language", "") or "")
        rule_id = str(getattr(instance, "rule_id", "") or "").strip()
        loaded_active_rule = False
        if rule_id and self.rules_dir:
            try:
                rule = None
                if (self.rules_dir / f"{rule_id}.json").exists():
                    rule = RuleSystem(RuleBundleLoader().load_rule(self.rules_dir, rule_id, language))
                else:
                    rule_path = RuleSystem.path_for(self.rules_dir, rule_id, language)
                    if rule_path.exists():
                        rule = RuleSystem.load(rule_path)
                if rule is not None:
                    rule_cats = rule.item_categories
                    loaded_active_rule = True
            except ValueError:
                raise
            except Exception:
                logger.warning(
                    "按 instance.rule_id 加载物品分类表失败，回退世界规则: rule_id=%s world_id=%s",
                    rule_id, instance.world_id, exc_info=True,
                )
        if not loaded_active_rule:
            try:
                if instance.world_id and self.worlds_dir:
                    world_data = load_world_template_compat(
                        self._load_world_template,
                        instance.world_id,
                        language,
                    )
                    if world_data:
                        rule = RuleSystem.load_for_world(world_data, self.rules_dir, language)
                        if rule:
                            rule_cats = rule.item_categories
            except ValueError:
                raise
            except Exception:
                logger.warning("物品分类表加载失败，回退内置表: world_id=%s", instance.world_id, exc_info=True)

        if not rule_cats:
            rule_cats = _DEFAULT_ITEM_CATEGORIES
        return rule_cats
