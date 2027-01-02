"""Authoritative deterministic simulation kernel for DiceFrame Worlds (/town).

All state mutations flow through ``apply_command`` with invariant checks:
- No negative balances or inventories
- Food diversity diminishing returns (inspired by WhaleTown)
- Sealed reverse auction against rival AI merchant on Caravan days
- Bridge restoration project with permanent custom naming
- Structured 4-step onboarding quest tracker with automatic gold rewards
"""

from __future__ import annotations

import random
import time
from typing import Any

from .worldgen import tile_index

_BUILD_ITEMS: dict[str, tuple[str, str, bool]] = {
    "build_fence": ("fence", "fence", False),
    "build_barrel": ("brew_barrel", "brew_barrel", False),
    "build_lamp": ("lamp", "lamp", True),
    "build_pot": ("flower_pot", "flower_pot", False),
    "build_stall": ("shop_stall", "shop_stall", False),
}

_DECOR_WEIGHTS: dict[str, int] = {
    "lamp": 12,
    "flower_pot": 15,
    "fence": 6,
    "brew_barrel": 10,
    "shop_stall": 18,
}

_SANDBOX_TILES = frozenset({"grass", "dirt_path", "stone_path", "water"})


def _recalc_decor_score(town: dict[str, Any]) -> int:
    score = 20
    for s in town.get("structures") or []:
        score += _DECOR_WEIGHTS.get(str(s.get("kind") or ""), 0)
    town["decorScore"] = min(300, score)
    return town["decorScore"]


def _get_item(town: dict[str, Any], item_id: str) -> dict[str, Any] | None:
    for item in town.get("inventory") or []:
        if item.get("id") == item_id:
            return item
    return None


def _add_item(town: dict[str, Any], item_id: str, delta: int) -> bool:
    existing = _get_item(town, item_id)
    if existing is None:
        if delta <= 0:
            return False
        town.setdefault("inventory", []).append(
            {
                "id": item_id,
                "nameKey": item_id,
                "category": "crop",
                "quantity": delta,
                "basePrice": 25,
                "icon": "📦",
            }
        )
        return True
    next_qty = int(existing.get("quantity", 0)) + delta
    if next_qty < 0:
        return False
    existing["quantity"] = next_qty
    return True


def _blocked_by_structure(town: dict[str, Any], tx: int, ty: int) -> bool:
    for s in town.get("structures") or []:
        if s["tx"] <= tx < s["tx"] + s["width"] and s["ty"] <= ty < s["ty"] + s["height"]:
            return True
    return False


def _can_place_at(town: dict[str, Any], tx: int, ty: int) -> bool:
    w = int(town["width"])
    h = int(town["height"])
    if tx < 1 or ty < 1 or tx >= w - 1 or ty >= h - 1:
        return False
    if tx == int(town.get("playerTx", -1)) and ty == int(town.get("playerTy", -1)):
        return False
    tile = town["tiles"][tile_index(tx, ty, w)]
    if tile in {"water", "bridge"}:
        return False
    if _blocked_by_structure(town, tx, ty):
        return False
    if f"{tx},{ty}" in (town.get("crops") or {}):
        return False
    return True


def _push_gazette(town: dict[str, Any], tag: str, text: str) -> None:
    gazette = town.setdefault("gazette", [])
    gazette.insert(
        0,
        {
            "id": f"gz-{int(time.time() * 1000)}-{len(gazette)}",
            "day": int(town.get("day", 1)),
            "tag": tag,
            "text": text,
        },
    )
    del gazette[20:]


def _sync_quests(town: dict[str, Any]) -> list[dict[str, Any]]:
    """Update quest progress from authoritative stats and auto-award newly completed quests."""
    stats = town.setdefault("stats", {})
    newly_completed: list[dict[str, Any]] = []
    for quest in town.get("quests") or []:
        metric = str(quest.get("metric") or "")
        target = max(1, int(quest.get("target", 1)))
        progress = min(target, int(stats.get(metric, 0)))
        quest["progress"] = progress
        if progress >= target and not quest.get("completed"):
            quest["completed"] = True
            quest["claimed"] = True
            reward = int(quest.get("reward_gold", 0))
            if reward > 0:
                town["gold"] = int(town.get("gold", 0)) + reward
            newly_completed.append({"id": quest["id"], "title": quest.get("title", ""), "rewardGold": reward})
            _push_gazette(town, "social", f"[Quest] {quest.get('title', '')} (+{reward}G)")
    return newly_completed


def _settle_shop_shelf(town: dict[str, Any]) -> dict[str, Any]:
    """AI residents browse player's shop shelf; decorScore & reputation affect max willingness to pay."""
    shelf = town.setdefault("shopShelf", [])
    if not shelf:
        return {"soldCount": 0, "earned": 0, "repDelta": 0}
    decor = int(town.get("decorScore", 50))
    rep = int(town.get("reputation", 50))
    price_mult = 1.05 + min(0.45, decor / 400.0) + (rep - 50) / 250.0
    earned = 0
    sold_count = 0
    rep_delta = 0
    remaining: list[dict[str, Any]] = []
    npcs = town.get("npcs") or []

    for idx, slot in enumerate(shelf):
        item_id = str(slot["itemId"])
        qty = int(slot["qty"])
        ask = int(slot["price"])
        market_p = next((int(m["price"]) for m in town.get("market") or [] if m["itemId"] == item_id), 30)
        fair_ceiling = max(12, int(round(market_p * price_mult)))

        if ask <= fair_ceiling:
            buyer = npcs[idx % len(npcs)] if npcs else None
            earned += ask * qty
            sold_count += qty
            if ask <= market_p:
                rep_delta += 2
            if buyer is not None:
                buyer["gold"] = max(0, int(buyer.get("gold", 300)) - ask * qty)
                buyer["trust"] = min(100, int(buyer.get("trust", 40)) + 2)
        else:
            remaining.append(slot)
            if ask > int(market_p * 1.65):
                rep_delta -= 2
                _push_gazette(town, "social", f"Shoppers grumbled about overpriced {item_id} ({ask}G) at the player's stall.")

    town["shopShelf"] = remaining
    if earned > 0:
        town["gold"] = int(town.get("gold", 0)) + earned
        stats = town.setdefault("stats", {})
        stats["sell_count"] = int(stats.get("sell_count", 0)) + sold_count
        _push_gazette(town, "market", f"Player shop sold {sold_count} item(s) to neighbors for +{earned}G!")
    if rep_delta != 0:
        town["reputation"] = max(0, min(100, int(town.get("reputation", 50)) + rep_delta))
    return {"soldCount": sold_count, "earned": earned, "repDelta": rep_delta}


def apply_command(town: dict[str, Any], command: dict[str, Any]) -> dict[str, Any]:
    """Apply one authoritative player command and return structured outcome."""
    action = str(command.get("type") or "").strip().lower()
    w = int(town["width"])
    h = int(town["height"])
    crops = town.setdefault("crops", {})
    stats = town.setdefault("stats", {})

    def ok(code: str, **params: Any) -> dict[str, Any]:
        completed = _sync_quests(town)
        return {"ok": True, "code": code, "params": params, "questsCompleted": completed}

    def reject(code: str, **params: Any) -> dict[str, Any]:
        return {"ok": False, "code": code, "params": params, "questsCompleted": []}

    if action == "dismiss_welcome":
        if isinstance(town.get("welcomeBanner"), dict):
            town["welcomeBanner"]["dismissed"] = True
        return ok("welcome_dismissed")

    if action == "move_player":
        tx = int(command.get("tx", town.get("playerTx", 7)))
        ty = int(command.get("ty", town.get("playerTy", 11)))
        if 0 <= tx < w and 0 <= ty < h:
            town["playerTx"] = tx
            town["playerTy"] = ty
        return ok("moved", tx=tx, ty=ty)

    if action == "toggle_sandbox":
        town["sandboxEnabled"] = not bool(town.get("sandboxEnabled", False))
        return ok("sandbox_toggled", enabled=town["sandboxEnabled"])

    if action == "sandbox_brush":
        if not town.get("sandboxEnabled"):
            return reject("sandbox_disabled")
        tx = int(command.get("tx", -1))
        ty = int(command.get("ty", -1))
        brush = str(command.get("brush") or "grass")
        if tx < 0 or ty < 0 or tx >= w or ty >= h:
            return reject("out_of_bounds")
        key = f"{tx},{ty}"
        if brush == "clear":
            town["structures"] = [
                s for s in town["structures"]
                if not (s["tx"] <= tx < s["tx"] + s["width"] and s["ty"] <= ty < s["ty"] + s["height"])
            ]
            crops.pop(key, None)
            return ok("sandbox_cleared", tx=tx, ty=ty)
        if brush in {"tree", "lamp"}:
            if not _can_place_at(town, tx, ty):
                return reject("blocked_tile")
            town["structures"].append(
                {
                    "id": f"sb-{brush}-{int(time.time() * 1000)}",
                    "kind": brush,
                    "tx": tx,
                    "ty": ty,
                    "width": 1,
                    "height": 1,
                    "emitsLight": brush == "lamp",
                }
            )
            return ok("sandbox_placed", brush=brush)
        if brush in _SANDBOX_TILES:
            town["tiles"][tile_index(tx, ty, w)] = brush
            if brush == "water":
                crops.pop(key, None)
            return ok("sandbox_painted", brush=brush)
        return reject("invalid_brush")

    if action == "interact_tile":
        tx = int(command.get("tx", -1))
        ty = int(command.get("ty", -1))
        tool = str(command.get("tool") or "hoe")
        if tx < 0 or ty < 0 or tx >= w or ty >= h:
            return reject("out_of_bounds")
        idx = tile_index(tx, ty, w)
        tile = town["tiles"][idx]
        key = f"{tx},{ty}"
        crop = crops.get(key)

        if tool in _BUILD_ITEMS:
            item_id, kind, emits_light = _BUILD_ITEMS[tool]
            if not _can_place_at(town, tx, ty):
                return reject("blocked_tile")
            if not _add_item(town, item_id, -1):
                return reject("not_enough_items")
            town["structures"].append(
                {
                    "id": f"placed-{int(time.time() * 1000)}",
                    "kind": kind,
                    "tx": tx,
                    "ty": ty,
                    "width": 1,
                    "height": 1,
                    "emitsLight": emits_light,
                }
            )
            _recalc_decor_score(town)
            return ok("placed", itemId=item_id, tx=tx, ty=ty, decorScore=town["decorScore"])

        # Harvest mature crop
        if crop and int(crop.get("stage", 0)) >= 3 and tool in {"harvest", "hoe"}:
            crop_id = str(crop.get("cropId") or "wheat")
            qty = 2
            _add_item(town, crop_id, qty)
            crops.pop(key, None)
            town["tiles"][idx] = "soil_dry"
            stats["harvest_count"] = int(stats.get("harvest_count", 0)) + 1
            return ok("harvested", itemId=crop_id, qty=qty, tx=tx, ty=ty)

        if int(town.get("stamina", 0)) < 4:
            return reject("no_stamina")

        tool_level = max(1, int(town.get("toolLevel", 1)))
        work_cost = 2 if tool_level >= 2 else 4

        # Fishing when clicking adjacent water tile
        if tile == "water":
            town["stamina"] = max(0, int(town["stamina"]) - work_cost)
            rng = random.Random(int(time.time() * 1000) ^ (tx * 31 + ty * 17))
            rare_chance = 0.30 if town.get("weather") == "rainy" else 0.16
            caught_id = "golden_carp" if rng.random() < rare_chance else "river_fish"
            _add_item(town, caught_id, 1)
            stats["fish_count"] = int(stats.get("fish_count", 0)) + 1
            stats["explore_count"] = int(stats.get("explore_count", 0)) + 1
            return ok("fished", itemId=caught_id, tx=tx, ty=ty)

        # Mining when clicking an ore rock
        rock = next((s for s in town.get("structures") or [] if s.get("kind") == "rock" and s["tx"] == tx and s["ty"] == ty), None)
        if rock is not None:
            town["stamina"] = max(0, int(town["stamina"]) - work_cost)
            ore_qty = 2 if tool_level >= 2 else 1
            _add_item(town, "iron_ore", ore_qty)
            stats["mine_count"] = int(stats.get("mine_count", 0)) + 1
            stats["explore_count"] = int(stats.get("explore_count", 0)) + 1
            return ok("mined", itemId="iron_ore", qty=ore_qty, tx=tx, ty=ty)

        if tool == "hoe":
            if tile in {"grass", "grass_flower"} and not _blocked_by_structure(town, tx, ty):
                town["tiles"][idx] = "soil_wet" if town.get("weather") == "rainy" else "soil_dry"
                town["stamina"] = max(0, int(town["stamina"]) - work_cost)
                return ok("tilled", tx=tx, ty=ty, cost=work_cost)
            return reject("cannot_plant_here")

        if tool == "watercan":
            if tile in {"soil_dry", "soil_wet"}:
                town["tiles"][idx] = "soil_wet"
                if crop:
                    crop["wateredToday"] = True
                town["stamina"] = max(0, int(town["stamina"]) - 3)
                stats["water_count"] = int(stats.get("water_count", 0)) + 1
                return ok("watered", tx=tx, ty=ty)
            return reject("need_soil")

        if tool in {"seed_wheat", "seed_berry"}:
            if tile not in {"soil_dry", "soil_wet"}:
                return reject("need_soil")
            if crop:
                return reject("cannot_plant_here")
            if not _add_item(town, tool, -1):
                return reject("need_seed")
            crop_id = "wheat" if tool == "seed_wheat" else "berry"
            crops[key] = {
                "cropId": crop_id,
                "stage": 0,
                "wateredToday": tile == "soil_wet" or town.get("weather") == "rainy",
                "daysGrown": 0,
            }
            town["stamina"] = max(0, int(town["stamina"]) - 2)
            return ok("planted", cropId=crop_id, tx=tx, ty=ty)

        return reject("unsupported_tool")

    if action == "trade":
        item_id = str(command.get("itemId") or "")
        mode = str(command.get("mode") or "")
        market_row = next((m for m in town.get("market") or [] if m.get("itemId") == item_id), None)
        if market_row is None:
            return reject("unknown_item")
        price = int(market_row["price"])
        if mode == "sell":
            if not _add_item(town, item_id, -1):
                return reject("not_enough_items")
            town["gold"] = int(town.get("gold", 0)) + price
            market_row["stock"] = int(market_row.get("stock", 0)) + 1
            stats["sell_count"] = int(stats.get("sell_count", 0)) + 1
            return ok("sold", itemId=item_id, gold=price)
        if mode == "buy":
            if int(town.get("gold", 0)) < price:
                return reject("not_enough_gold")
            town["gold"] = int(town["gold"]) - price
            _add_item(town, item_id, 1)
            market_row["stock"] = max(0, int(market_row.get("stock", 0)) - 1)
            return ok("bought", itemId=item_id, gold=price)
        return reject("invalid_trade_mode")

    if action == "upgrade_tool":
        cur_lvl = max(1, int(town.get("toolLevel", 1)))
        if cur_lvl >= 3:
            return reject("tool_max_level")
        cost_gold = 120 * cur_lvl
        cost_ore = 3 * cur_lvl
        if int(town.get("gold", 0)) < cost_gold:
            return reject("not_enough_gold")
        if int((_get_item(town, "iron_ore") or {}).get("quantity", 0)) < cost_ore:
            return reject("not_enough_items")
        town["gold"] = int(town["gold"]) - cost_gold
        _add_item(town, "iron_ore", -cost_ore)
        town["toolLevel"] = cur_lvl + 1
        _push_gazette(town, "social", f"Tools upgraded to Tier {town['toolLevel']} (lower stamina cost & higher ore yield).")
        return ok("tool_upgraded", level=town["toolLevel"])

    if action == "claim_mail":
        mail_id = str(command.get("mailId") or "")
        mailbox = town.setdefault("mailbox", [])
        target = next((m for m in mailbox if m.get("id") == mail_id and not m.get("claimed")), None)
        if target is None:
            return reject("mail_not_found")
        target["claimed"] = True
        gift_item = str(target.get("giftItemId") or "")
        gift_qty = int(target.get("giftQty") or 0)
        gift_gold = int(target.get("giftGold") or 0)
        if gift_item and gift_qty > 0:
            _add_item(town, gift_item, gift_qty)
        if gift_gold > 0:
            town["gold"] = int(town.get("gold", 0)) + gift_gold
        return ok("mail_claimed", itemId=gift_item, qty=gift_qty, gold=gift_gold)

    if action == "fish_complete":
        if int(town.get("stamina", 0)) < 4:
            return reject("no_stamina")
        tool_level = max(1, int(town.get("toolLevel", 1)))
        cost = 2 if tool_level >= 2 else 4
        town["stamina"] = max(0, int(town["stamina"]) - cost)
        perfect = bool(command.get("perfect", False))
        rng = random.Random(int(time.time() * 1000))
        rare_chance = 0.65 if perfect else (0.34 if town.get("weather") == "rainy" else 0.18)
        caught_id = "golden_carp" if rng.random() < rare_chance else "river_fish"
        qty = 2 if perfect and caught_id == "river_fish" else 1
        _add_item(town, caught_id, qty)
        stats["fish_count"] = int(stats.get("fish_count", 0)) + 1
        stats["explore_count"] = int(stats.get("explore_count", 0)) + 1
        return ok("fished", itemId=caught_id, qty=qty, perfect=perfect)

    if action == "mine_explore":
        floor = max(1, min(10, int(command.get("floor", town.get("mineDepth", 1)))))
        stamina_cost = 8 + floor
        if int(town.get("stamina", 0)) < stamina_cost:
            return reject("no_stamina")
        town["stamina"] = max(0, int(town["stamina"]) - stamina_cost)
        tool_level = max(1, int(town.get("toolLevel", 1)))
        rng = random.Random(int(time.time() * 1000) ^ (floor * 97))
        loot: dict[str, int] = {}
        loot["iron_ore"] = (1 if floor <= 3 else 2) + (1 if tool_level >= 2 else 0)
        if floor >= 3 and rng.random() < 0.72:
            loot["silver_ore"] = 1 + (1 if floor >= 7 else 0)
        if floor >= 5 and rng.random() < (0.32 + floor * 0.05):
            loot["crystal"] = 1
        event_code = "vein_normal"
        bonus_gold = 0
        roll = rng.random()
        if roll < 0.22:
            event_code = "treasure_chest"
            bonus_gold = 30 + floor * 12
            town["gold"] = int(town.get("gold", 0)) + bonus_gold
        elif roll > 0.84:
            event_code = "rockfall_dodge"
            town["stamina"] = max(0, int(town["stamina"]) - 5)
        for item_id, qty in loot.items():
            _add_item(town, item_id, qty)
        town["mineDepth"] = min(10, max(int(town.get("mineDepth", 1)), floor + 1))
        stats["mine_count"] = int(stats.get("mine_count", 0)) + 1
        stats["explore_count"] = int(stats.get("explore_count", 0)) + 1
        return ok("mine_explored", floor=floor, loot=loot, eventCode=event_code, bonusGold=bonus_gold, nextDepth=town["mineDepth"])

    if action == "shelf_list":
        item_id = str(command.get("itemId") or "")
        qty = max(1, min(10, int(command.get("qty", 1))))
        ask_price = max(5, min(600, int(command.get("price", 40))))
        if not _add_item(town, item_id, -qty):
            return reject("not_enough_items")
        shelf = town.setdefault("shopShelf", [])
        shelf.append(
            {
                "id": f"sh-{int(time.time() * 1000)}-{len(shelf)}",
                "itemId": item_id,
                "qty": qty,
                "price": ask_price,
            }
        )
        return ok("shelf_listed", itemId=item_id, qty=qty, price=ask_price)

    if action == "shelf_remove":
        slot_id = str(command.get("slotId") or "")
        shelf = town.setdefault("shopShelf", [])
        idx = next((i for i, s in enumerate(shelf) if s.get("id") == slot_id), -1)
        if idx < 0:
            return reject("slot_not_found")
        removed = shelf.pop(idx)
        _add_item(town, str(removed["itemId"]), int(removed["qty"]))
        return ok("shelf_removed", itemId=removed["itemId"])

    if action == "shop_tick":
        sold_summary = _settle_shop_shelf(town)
        return ok("shop_settled", **sold_summary)

    if action == "festival_submit":
        fest = town.get("festival") or {}
        if not fest.get("active"):
            return reject("festival_inactive")
        item_id = str(command.get("itemId") or "")
        if not _add_item(town, item_id, -1):
            return reject("not_enough_items")
        market_val = next((int(m["price"]) for m in town.get("market") or [] if m["itemId"] == item_id), 35)
        decor_bonus = int(town.get("decorScore", 50)) // 12
        rep_bonus = int(town.get("reputation", 50)) // 10
        player_score = market_val + decor_bonus + rep_bonus
        rng = random.Random(int(town.get("day", 1)) * 4127)
        rival_score = 78 + rng.randint(0, 52)
        won = player_score >= rival_score
        prize = int(fest.get("prizeGold", 380)) if won else 75
        town["gold"] = int(town.get("gold", 0)) + prize
        town["reputation"] = min(100, int(town.get("reputation", 50)) + (12 if won else 4))
        if won:
            fest["trophies"] = int(fest.get("trophies", 0)) + 1
        fest["active"] = False
        fest["nextDay"] = int(town["day"]) + int(fest.get("intervalDays", 7))
        fest["lastResult"] = {"won": won, "playerScore": player_score, "rivalScore": rival_score, "prize": prize, "itemId": item_id}
        _push_gazette(
            town,
            "social",
            f"{fest.get('name', 'Festival')}: {'Champion!' if won else 'Runner-up'} ({player_score} vs {rival_score}), +{prize}G!",
        )
        return ok("festival_judged", won=won, playerScore=player_score, rivalScore=rival_score, prize=prize)

    if action == "deepen_bond":
        npc_id = str(command.get("npcId") or "")
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return reject("unknown_npc")
        trust = int(npc.get("trust", 0))
        cur_bond = str(npc.get("bond") or "acquaintance")
        if cur_bond != "partner" and trust >= 80:
            npc["bond"] = "partner"
            npc["mood"] = "happy"
            town["maxStamina"] = min(160, int(town.get("maxStamina", 100)) + 10)
            npc.setdefault("memories", []).insert(0, f"Day {town['day']}: became lifelong partner with the player.")
            _push_gazette(town, "social", f"Celebration! {npc['name']} and the player formed a lifelong bond!")
            return ok("bond_upgraded", npcName=npc["name"], bond="partner")
        if cur_bond in {"stranger", "acquaintance"} and trust >= 55:
            npc["bond"] = "best_friend"
            npc["mood"] = "happy"
            npc.setdefault("memories", []).insert(0, f"Day {town['day']}: became best friends with the player.")
            return ok("bond_upgraded", npcName=npc["name"], bond="best_friend")
        return reject("trust_too_low", required=55 if cur_bond in {"stranger", "acquaintance"} else 80)

    if action == "god_event":
        ev_kind = str(command.get("eventKind") or "")
        if ev_kind == "festival_now":
            fest = town.setdefault("festival", {})
            fest["active"] = True
            _push_gazette(town, "social", f"Special Decree: {fest.get('name', 'Festival')} opened early in Market [M]!")
            return ok("god_event_applied", eventKind=ev_kind)
        if ev_kind == "caravan_now":
            caravan = town.setdefault("caravan", {})
            caravan["active"] = True
            _push_gazette(town, "market", f"Special Decree: {caravan.get('name', 'Caravan')} arrived ahead of schedule!")
            return ok("god_event_applied", eventKind=ev_kind)
        if ev_kind == "gold_rush":
            for m in town.get("market") or []:
                if m["itemId"] in {"iron_ore", "silver_ore", "crystal", "steel_ingot"}:
                    m["price"] = min(280, int(m["price"]) + 28)
                    m["trend"] = "up"
            _push_gazette(town, "market", "World Event: Mineral boom! Ore and crystal prices surged.")
            return ok("god_event_applied", eventKind=ev_kind)
        if ev_kind == "blessing_rain":
            town["weather"] = "rainy"
            for i, kind in enumerate(town["tiles"]):
                if kind == "soil_dry":
                    town["tiles"][i] = "soil_wet"
            for plot in crops.values():
                plot["wateredToday"] = True
                plot["stage"] = min(3, int(plot.get("stage", 0)) + 1)
            _push_gazette(town, "weather", "World Event: Harvest rain blessed every crop on the farm!")
            return ok("god_event_applied", eventKind=ev_kind)
        if ev_kind == "anonymous_letter":
            note = str(command.get("customText") or "An anonymous sealed letter was left on the town square notice board.").strip()[:140]
            for npc in town.get("npcs") or []:
                mem = npc.setdefault("memories", [])
                mem.insert(0, f"[Event] Day {town['day']}: {note}")
                del mem[10:]
                npc["mood"] = "surprised"
            _push_gazette(town, "social", f"World Event: {note}")
            return ok("god_event_applied", eventKind=ev_kind)
        if ev_kind == "secret_rumor":
            note = str(command.get("customText") or "A startling midnight rumor swept through the tavern and market stalls.").strip()[:140]
            for npc in town.get("npcs") or []:
                mem = npc.setdefault("memories", [])
                mem.insert(0, f"[Rumor] Day {town['day']}: {note}")
                del mem[10:]
                npc["mood"] = "serious"
            _push_gazette(town, "social", f"World Event: {note}")
            return ok("god_event_applied", eventKind=ev_kind)
        return reject("unknown_god_event")

    if action == "whisper":
        npc_id = str(command.get("npcId") or "").strip()
        text = str(command.get("text") or "").strip()[:160]
        if not text:
            return reject("empty_whisper")
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return reject("unknown_npc")
        npc["pendingWhisper"] = text
        npc["innerThought"] = text[:80]
        npc["mood"] = "surprised"
        mem = npc.setdefault("memories", [])
        mem.insert(0, f"[Whisper] Day {town['day']}: {text}")
        del mem[10:]
        return ok("whisper_sent", npcId=npc_id, npcName=npc["name"])

    if action == "update_hd2d_world":
        valid_topos = {"river_valley", "snow_hollow", "island_ring", "peninsula", "twin_rivers", "ring_town"}
        if "hd2dTopology" in command and command.get("hd2dTopology"):
            topo = str(command.get("hd2dTopology") or "").strip().lower()
            if topo in valid_topos:
                town["hd2dTopology"] = topo
        if "seed" in command and command.get("seed") is not None:
            new_seed = str(command.get("seed") or "").strip()[:40]
            if new_seed:
                town["seed"] = new_seed
        if "weather" in command and command.get("weather") in {"sunny", "rainy"}:
            town["weather"] = str(command.get("weather"))
        if "minutesOfDay" in command and command.get("minutesOfDay") is not None:
            try:
                mins = int(command.get("minutesOfDay"))
                town["minutesOfDay"] = max(0, min(1439, mins))
            except (TypeError, ValueError):
                pass
        return ok("hd2d_world_updated", hd2dTopology=town.get("hd2dTopology", ""), seed=town.get("seed", ""))

    if action == "update_npc_profile":
        npc_id = str(command.get("npcId") or "").strip()
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return reject("unknown_npc")
        if "name" in command and command.get("name") is not None:
            nm = str(command.get("name") or "").strip()[:28]
            if nm:
                npc["name"] = nm
        if "personality" in command and command.get("personality") is not None:
            p = str(command.get("personality") or "").strip()[:240]
            if p:
                npc["personality"] = p
        if "roleTitle" in command and command.get("roleTitle") is not None:
            rt = str(command.get("roleTitle") or "").strip()[:48]
            if rt:
                npc["roleTitle"] = rt
        if "greeting" in command and command.get("greeting") is not None:
            gr = str(command.get("greeting") or "").strip()[:160]
            if gr:
                npc["greeting"] = gr
        if "avatarUrl" in command and command.get("avatarUrl") is not None:
            av = str(command.get("avatarUrl") or "").strip()[:260]
            if av:
                npc["avatarUrl"] = av
        if "spriteSheetUrl" in command and command.get("spriteSheetUrl") is not None:
            sp = str(command.get("spriteSheetUrl") or "").strip()[:260]
            if sp:
                npc["spriteSheetUrl"] = sp
        if "wantsItemId" in command and command.get("wantsItemId") is not None:
            wi = str(command.get("wantsItemId") or "").strip()[:32]
            if wi:
                npc["wantsItemId"] = wi
        return ok("npc_profile_updated", npcId=npc_id, npcName=npc["name"])

    if action == "update_player_profile":
        profile = town.setdefault("playerProfile", {})
        if not isinstance(profile, dict):
            profile = {}
            town["playerProfile"] = profile
        if "name" in command and command.get("name") is not None:
            nm = str(command.get("name") or "").strip()[:24]
            if nm:
                profile["name"] = nm
        if "avatarUrl" in command and command.get("avatarUrl") is not None:
            av = str(command.get("avatarUrl") or "").strip()[:260]
            if av and (av.startswith("/api/town/") or av.startswith("/shared-assets/") or av.startswith("/v2-assets/")):
                profile["avatarUrl"] = av
        if "spriteSheetUrl" in command and command.get("spriteSheetUrl") is not None:
            sp = str(command.get("spriteSheetUrl") or "").strip()[:260]
            if sp and (sp.startswith("token:") or sp.startswith("/api/town/") or sp.startswith("/shared-assets/") or sp.startswith("/v2-assets/")):
                profile["spriteSheetUrl"] = sp
        return ok("player_profile_updated")

    if action == "craft":
        recipes = (town.get("themeLabels") or {}).get("recipes") or []
        req_id = str(command.get("recipeId") or "")
        chosen = next((r for r in recipes if r.get("id") == req_id or (req_id and r.get("output_id") == req_id)), None)
        if chosen is not None:
            inputs: dict[str, int] = chosen.get("inputs") or {}
            for in_id, in_qty in inputs.items():
                if int((_get_item(town, in_id) or {}).get("quantity", 0)) < int(in_qty):
                    return reject("not_enough_items")
            for in_id, in_qty in inputs.items():
                _add_item(town, in_id, -int(in_qty))
            out_id = str(chosen["output_id"])
            out_qty = max(1, int(chosen.get("output_qty", 1)))
            _add_item(town, out_id, out_qty)
            return ok("crafted", itemId=out_id, qty=out_qty)
        recipe = (town.get("themeLabels") or {}).get("craftRecipe") or {
            "output_id": "ale",
            "input_id": "wheat",
            "input_qty": 2,
        }
        in_id = str(recipe.get("input_id") or "wheat")
        in_qty = max(1, int(recipe.get("input_qty") or 2))
        out_id = str(recipe.get("output_id") or "ale")
        if not _add_item(town, in_id, -in_qty):
            return reject("not_enough_items")
        _add_item(town, out_id, 1)
        return ok("crafted", itemId=out_id, qty=1)

    if action == "eat":
        item_id = str(command.get("itemId") or "berry")
        recovery_map = {"berry": 26, "bread": 32, "ale": 36, "grilled_fish": 42, "carp_feast": 68}
        base_recovery = recovery_map.get(item_id, 18)
        if not _add_item(town, item_id, -1):
            return reject("not_enough_items")
        # WhaleTown-inspired diversity rule: repeating the same food within last 3 meals halves recovery
        recent: list[str] = list(town.get("recentFoods") or [])
        diminished = item_id in recent[-3:]
        recovery = max(8, base_recovery // 2) if diminished else base_recovery
        recent.append(item_id)
        town["recentFoods"] = recent[-3:]
        town["stamina"] = min(int(town.get("maxStamina", 100)), int(town.get("stamina", 0)) + recovery)
        return ok("ate_food", itemId=item_id, amount=recovery, diminished=diminished)

    if action == "gift":
        npc_id = str(command.get("npcId") or "")
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return reject("unknown_npc")
        gift_item = "ale" if (_get_item(town, "ale") or {}).get("quantity", 0) > 0 else (
            "berry" if (_get_item(town, "berry") or {}).get("quantity", 0) > 0 else "wheat"
        )
        if not _add_item(town, gift_item, -1):
            return reject("not_enough_items")
        npc["trust"] = min(100, int(npc.get("trust", 0)) + 10)
        npc["mood"] = "happy"
        memories = npc.setdefault("memories", [])
        memories.insert(0, f"Day {town['day']}: received gift ({gift_item}) from player.")
        del memories[8:]
        return ok("gifted", npcId=npc_id, npcName=npc["name"], itemId=gift_item)

    if action == "toggle_weather":
        next_weather = "rainy" if town.get("weather") == "sunny" else "sunny"
        town["weather"] = next_weather
        if next_weather == "rainy":
            for i, kind in enumerate(town["tiles"]):
                if kind == "soil_dry":
                    town["tiles"][i] = "soil_wet"
            for plot in crops.values():
                plot["wateredToday"] = True
        return ok("weather_changed", weather=next_weather)

    if action == "caravan_bid":
        caravan = town.get("caravan") or {}
        if not caravan.get("active"):
            return reject("caravan_inactive")
        target_item = str(caravan.get("targetItemId") or "ale")
        target_qty = max(1, int(caravan.get("targetQty", 2)))
        cap = int(caravan.get("baseBidCap", 150))
        bid_unit = max(30, min(cap, int(command.get("unitPrice", cap - 15))))
        have = int((_get_item(town, target_item) or {}).get("quantity", 0))
        if have < target_qty:
            return reject("not_enough_items")

        # Rival AI merchant places a competitive sealed reverse bid
        rng = random.Random(int(town.get("day", 1)) * 7919 + hash(town["seed"]))
        rival_bid = max(45, int(cap * (0.72 + rng.random() * 0.22)))
        caravan["active"] = False
        caravan["nextArrivalDay"] = int(town["day"]) + int(caravan.get("intervalDays", 3))

        if bid_unit <= rival_bid:
            _add_item(town, target_item, -target_qty)
            earned = bid_unit * target_qty
            town["gold"] = int(town.get("gold", 0)) + earned
            stats["sell_count"] = int(stats.get("sell_count", 0)) + 1
            caravan["lastResult"] = {"won": True, "playerBid": bid_unit, "rivalBid": rival_bid, "earned": earned}
            _push_gazette(town, "market", f"{caravan.get('name', 'Caravan')}: Player won bid ({bid_unit}G vs {rival_bid}G), +{earned}G!")
            return ok("caravan_won", playerBid=bid_unit, rivalBid=rival_bid, earned=earned)

        caravan["lastResult"] = {"won": False, "playerBid": bid_unit, "rivalBid": rival_bid, "earned": 0}
        _push_gazette(town, "market", f"{caravan.get('name', 'Caravan')}: Rival won bid ({rival_bid}G vs {bid_unit}G).")
        return ok("caravan_lost", playerBid=bid_unit, rivalBid=rival_bid)

    if action == "project_contribute":
        proj = town.get("project") or {}
        if proj.get("completed"):
            return reject("project_completed")
        need_wood = max(0, int(proj.get("requiredWood", 12)) - int(proj.get("contributedWood", 0)))
        need_gold = max(0, int(proj.get("requiredGold", 120)) - int(proj.get("contributedGold", 0)))
        give_wood = min(need_wood, max(0, int(command.get("wood", 4))))
        give_gold = min(need_gold, max(0, int(command.get("gold", 40))))
        if give_wood == 0 and give_gold == 0:
            return reject("nothing_to_contribute")
        if give_wood > 0 and not _add_item(town, "wood", -give_wood):
            return reject("not_enough_items")
        if give_gold > 0:
            if int(town.get("gold", 0)) < give_gold:
                if give_wood > 0:
                    _add_item(town, "wood", give_wood)
                return reject("not_enough_gold")
            town["gold"] = int(town["gold"]) - give_gold
        proj["contributedWood"] = int(proj.get("contributedWood", 0)) + give_wood
        proj["contributedGold"] = int(proj.get("contributedGold", 0)) + give_gold
        custom_name = str(command.get("customName") or "").strip()[:24]
        if custom_name:
            proj["customName"] = custom_name

        finished = (
            proj["contributedWood"] >= int(proj.get("requiredWood", 12))
            and proj["contributedGold"] >= int(proj.get("requiredGold", 120))
        )
        if finished:
            proj["completed"] = True
            reward = int(proj.get("rewardGold", 260))
            town["gold"] = int(town.get("gold", 0)) + reward
            _push_gazette(town, "social", f"Bridge completed & named '{proj.get('customName')}'! (+{reward}G)")
            return ok("project_finished", customName=proj.get("customName"), rewardGold=reward)
        return ok("project_contributed", wood=give_wood, gold=give_gold)

    if action == "sign_contract":
        npc_id = str(command.get("npcId") or "")
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return reject("unknown_npc")
        payout = max(15, min(400, int(command.get("dailyPayoutGold", 55))))
        days = max(2, min(14, int(command.get("days", 5))))
        title = str(command.get("title") or npc["name"]).strip()[:60]
        terms = str(command.get("terms") or "").strip()[:240]
        contract = {
            "id": f"ct-{int(time.time() * 1000)}",
            "npcId": npc_id,
            "npcName": npc["name"],
            "title": title,
            "terms": terms,
            "dailyPayoutGold": payout,
            "supplyItemId": str(command.get("supplyItemId") or npc.get("wantsItemId") or "wheat"),
            "supplyQtyPerDay": 1,
            "daysRemaining": days,
            "signedDay": int(town.get("day", 1)),
            "status": "active",
        }
        town.setdefault("contracts", []).insert(0, contract)
        npc["trust"] = min(100, int(npc.get("trust", 0)) + 8)
        npc["mood"] = "happy"
        npc.setdefault("memories", []).insert(0, f"Day {town['day']}: signed {days}-day contract ({payout}G/day).")
        stats["contract_count"] = int(stats.get("contract_count", 0)) + 1
        _push_gazette(town, "contract", f"Contract sealed with {npc['name']} (+{payout}G/day × {days}d).")
        return ok("contract_signed", npcName=npc["name"], payout=payout)

    if action == "sleep":
        town["day"] = int(town.get("day", 1)) + 1
        town["minutesOfDay"] = 420
        town["stamina"] = int(town.get("maxStamina", 100))
        town.setdefault("aiUsage", {})["callsToday"] = 0

        if town["day"] > 1 and town["day"] % 28 == 1:
            seasons = ("spring", "summer", "autumn", "winter")
            cur_idx = seasons.index(town.get("season", "spring")) if town.get("season") in seasons else 0
            town["season"] = seasons[(cur_idx + 1) % len(seasons)]

        rng = random.Random(int(town["day"]) * 104729 + hash(town["seed"]))
        town["weather"] = "rainy" if rng.random() < 0.28 else "sunny"

        for key, plot in crops.items():
            if plot.get("wateredToday"):
                plot["daysGrown"] = int(plot.get("daysGrown", 0)) + 1
                plot["stage"] = min(3, int(plot.get("stage", 0)) + 1)
            plot["wateredToday"] = town["weather"] == "rainy"
            xs, ys = key.split(",")
            idx = tile_index(int(xs), int(ys), w)
            if town["tiles"][idx] == "soil_wet" and town["weather"] != "rainy":
                town["tiles"][idx] = "soil_dry"
            elif town["tiles"][idx] == "soil_dry" and town["weather"] == "rainy":
                town["tiles"][idx] = "soil_wet"

        total_payout = 0
        for contract in town.get("contracts") or []:
            if contract.get("status") != "active":
                continue
            total_payout += int(contract.get("dailyPayoutGold", 0))
            contract["daysRemaining"] = int(contract.get("daysRemaining", 1)) - 1
            if contract["daysRemaining"] <= 0:
                contract["status"] = "completed"
        if total_payout > 0:
            town["gold"] = int(town.get("gold", 0)) + total_payout

        # Caravan & Festival arrival triggers + autonomous shop shelf sales
        caravan = town.get("caravan") or {}
        caravan_arrived = False
        if caravan and int(town["day"]) >= int(caravan.get("nextArrivalDay", 3)):
            caravan["active"] = True
            caravan_arrived = True
            _push_gazette(
                town,
                "market",
                f"{caravan.get('name', 'Caravan')} arrived! Sealed reverse auction open in Market [M].",
            )

        fest = town.get("festival") or {}
        if fest and int(town["day"]) >= int(fest.get("nextDay", 7)):
            fest["active"] = True
            _push_gazette(
                town,
                "social",
                f"{fest.get('name', 'Festival')} is open today! Submit your finest item in Market [M].",
            )

        shop_res = _settle_shop_shelf(town)
        total_payout += int(shop_res.get("earned", 0))

        # Partner daily stamina blessing
        if any(n.get("bond") == "partner" for n in town.get("npcs") or []):
            town["stamina"] = int(town.get("maxStamina", 100))

        # Market price drift + Rival AI autonomous market move
        for m in town.get("market") or []:
            base = int((_get_item(town, m["itemId"]) or {}).get("basePrice", m["price"]))
            delta = round((rng.random() - 0.48) * max(2, base * 0.14))
            nxt = max(round(base * 0.7), min(round(base * 1.45), int(m["price"]) + delta))
            m["trend"] = "up" if nxt > int(m["price"]) else ("down" if nxt < int(m["price"]) else "flat")
            m["price"] = nxt

        rival = next((n for n in town.get("npcs") or [] if n.get("roleKey") == "merchant"), None)
        if rival is not None and int(town["day"]) % 2 == 0:
            hot = max(town.get("market") or [], key=lambda row: int(row.get("price", 0)), default=None)
            if hot is not None:
                hot["stock"] = max(1, int(hot.get("stock", 5)) - 2)
                hot["price"] = min(220, int(hot["price"]) + 6)
                hot["trend"] = "up"
                rival["gold"] = int(rival.get("gold", 1000)) + 35
                _push_gazette(
                    town,
                    "market",
                    f"{rival['name']} cornered {hot['itemId']} supply overnight (price rose to {hot['price']}G)!",
                )

        # Autonomous NPC resident letter to prevent dead air
        if int(town["day"]) % 2 == 0:
            mailbox = town.setdefault("mailbox", [])
            helper = next((n for n in town.get("npcs") or [] if n.get("roleKey") in {"apprentice", "innkeeper"}), None)
            if helper is not None:
                mailbox.insert(
                    0,
                    {
                        "id": f"mail-d{town['day']}-{int(time.time() * 1000)}",
                        "day": town["day"],
                        "fromNpcId": helper["id"],
                        "fromName": helper["name"],
                        "giftItemId": "seed_wheat" if town["day"] % 4 == 0 else "wood",
                        "giftQty": 3,
                        "giftGold": 15,
                        "noteCode": "tip_rival" if town["weather"] == "sunny" else "rain_gift",
                        "claimed": False,
                    },
                )
                del mailbox[12:]

        return ok("new_day", day=town["day"], payout=total_payout, caravanArrived=caravan_arrived)

    return reject("unknown_command", action=action)
