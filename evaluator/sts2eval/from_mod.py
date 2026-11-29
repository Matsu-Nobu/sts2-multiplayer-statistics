"""mod が送る card_reward_offered の payload（docs/spec/api.md「card_reward_offered」）を、encode.py が読む局面の事実に直す。

payload はゲームの値をそのまま持つ。値の無い項目は、mod が JSON にするときに省く。ここで、AlphaDefect の学習のときの扱いに合わせる。
- 名前で送られた列挙値（部屋の種類、状態など）を、ゲームの列挙値の番号に直す。
- ID に語彙の分類（CARD. など）を付ける。
- AlphaDefect のエンジンはゴールドの報酬と、悪い効果の無いレリックの報酬を自動で受け取る（RewardsFlow.cs）。
  学習のときの局面には、受け取っていないこれらの報酬が出てこないので、受け取ったものとして扱う。
- AlphaDefect のエンジンは、一度開いて取らずに閉じたカード報酬を、同じ報酬画面のほかの判断の入力から外す（RewardsFlow.Unclaimed）。
  一度開いたかどうかは、同じ報酬画面で先に届いた card_reward_offered のカードと見比べて決める。
"""
from __future__ import annotations

ROOM_TYPES = ["Unassigned", "Monster", "Elite", "Boss", "Treasure", "Shop", "Event", "RestSite", "Map"]
RELIC_STATUS = ["Normal", "Active", "Disabled"]
ENCHANT_STATUS = ["Normal", "Disabled"]
CARD_TYPES = ["None", "Attack", "Skill", "Power", "Status", "Curse", "Quest"]
RIDERS = ["None", "Sapping", "Violence", "Choking", "Energized", "Wisdom", "Chaos", "Expertise", "Curious", "Improvement"]
ENCOUNTER_ROOMS = {"Monster", "Elite", "Boss"}


def card(c: dict) -> dict:
    enc, aff, tk = c.get("enchantment"), c.get("affliction"), c.get("tinker")
    return {
        "id": "CARD." + c["card_id"], "upgrade": c["upgrade_level"],
        "enchantment": {"id": "ENCHANTMENT." + enc["id"], "amount": enc["amount"], "status": ENCHANT_STATUS.index(enc["status"])} if enc else None,
        "affliction": {"id": "AFFLICTION." + aff["id"], "amount": aff["amount"]} if aff else None,
        "tinker": {"type": CARD_TYPES.index(tk["type"]), "rider": RIDERS.index(tk["rider"])} if tk else None,
        "vars": c["vars"], "keywords": c["keywords"], "cost": c.get("cost"), "star_cost": c["star_cost"],
    }


def relic(r: dict) -> dict:
    return {"id": "RELIC." + r["relic_id"], "amount": r["counter"], "show_counter": r["show_counter"], "used_up": r["used_up"],
            "wax": r["wax"], "melted": r["melted"], "status": RELIC_STATUS.index(r["status"]), "wuppy_max_hp": r.get("max_hp")}


def room(r: dict) -> dict:
    t = r["room_type"]
    mid = r.get("model_id")
    if mid is not None:
        mid = ("ENCOUNTER." if t in ENCOUNTER_ROOMS else "EVENT.") + mid
    return {"room_type": ROOM_TYPES.index(t), "model_id": mid}


def offered_ids(p: dict) -> list[str]:
    """このカード報酬のカードの ID の並び。ほかの card_reward_offered の報酬と見比べるときに使う。"""
    return [c["card_id"] for c in p["offered"]]


def state(p: dict, floor: int) -> dict:
    """card_reward_offered と ancient_options_offered に共通する、プレイヤーの今の状態。floor は event の floor（今の階）。"""
    return {
        "character": "CHARACTER." + p["character_id"], "ascension": p["ascension"],
        "act_index": p["act_index"], "act": "ACT." + p["act_id"], "floor": floor,
        "gold": p["gold"], "hp": p["hp"], "max_hp": p["max_hp"],
        "room_type": ROOM_TYPES.index(p["room_type"]) if p.get("room_type") else 0,
        "bosses": [("ENCOUNTER." + b) if b else None for b in p["boss_ids"]],
        "unknown_odds": [p["unknown_room_odds"]["monster"], p["unknown_room_odds"]["treasure"], p["unknown_room_odds"]["shop"]],
        "potion_reward_odds": p["potion_reward_odds"], "potion_slots": p["potion_slots"],
        "potions": [{"id": "POTION." + x["potion_id"], "slot": x["slot"]} for x in p["potions"]],
        "deck": [card(c) for c in p["deck"]], "relics": [relic(r) for r in p["relics"]],
        "card_removals_used": p["card_shop_removals_used"],
        "rooms_this_act": [room(r) for r in p["rooms_this_act"]] if "rooms_this_act" in p else None,
    }


def facts(p: dict, floor: int, no_downside: set[str], opened: list[list[str]]) -> dict:
    """card_reward_offered の payload を直す。floor は event の floor（今の階）。
    no_downside は悪い効果の無いレリックの ID（no_downside_relics.txt、分類なし）。
    opened は、同じ報酬画面で先に開いたカード報酬のカードの ID の並び（offered_ids）。"""
    f = state(p, floor)
    gold = f["gold"]
    relics = f["relics"]
    others = []
    card_rewards = [r for r in p["rewards"] if r["type"] == "CardReward"]
    for r in p["rewards"]:
        if r["is_this"] or r["taken"]:
            continue
        kind = r["type"]
        if kind == "GoldReward":
            gold += r["amount"]
        elif kind == "RelicReward" and not r["linked"] and r["relic"]["relic_id"] in no_downside:
            relics.append(relic(r["relic"]))
        elif kind == "CardReward":
            if [c["card_id"] for c in r["cards"]] in opened:
                continue
            others.append({"type": kind, "group": card_rewards.index(r), "cards": [card(c) for c in r["cards"]]})
        elif kind == "PotionReward":
            others.append({"type": kind, "potion": "POTION." + r["potion_id"]})
        elif kind == "RelicReward":
            others.append({"type": kind, "relic": relic(r["relic"])})
        else:
            others.append({"type": kind})
    return {
        **f, "gold": gold, "relics": relics,
        "offered": [card(c) for c in p["offered"]],
        "alternatives": ["ALT:" + a.upper() for a in p["alternatives"]],
        "other_rewards": others,
    }


# AlphaDefect のエンジンが候補に入れない選択肢 (RunSession.ExcludedEventOptions)。審判の DOUBLE_DOWN はランの放棄の確認を出すだけ
EXCLUDED_OPTIONS = {"TRIAL.pages.REJECT.options.DOUBLE_DOWN"}
# ゲームがレリックを選択肢に付けていないが、選ぶとレリックをもらえる選択肢 (Observation.AddEventOption の F113 の修正)
OPTION_RELICS = {
    "THERMAE_NONUPEIPE.pages.INITIAL.options.THERMAL_BATHS": "BATH_TOWEL",
    "THERMAE_NONUPEIPE.pages.INITIAL.options.PRIVATE_OASIS": "BATH_ROBES",
    "WUPPY_IN_TROUBLE.pages.INITIAL.options.HELP_IMMEDIATELY": "WUPPY",
    "WUPPY_IN_TROUBLE.pages.INITIAL.options.BE_CAUTIOUS": "WUPPY",
}
# 「ポーションの未来？」の、ポーションが変わるカードの種類と稀少度の番号 (Observation.FuturePotionInfo)
FUTURE_CARD_TYPES = {"Attack": 1, "Skill": 2, "Power": 3}
FUTURE_RARITIES = {"Common": 1, "Uncommon": 2, "Rare": 3}


def is_candidate(o: dict) -> bool:
    """AI の候補に入る選択肢か。選べない選択肢と、エンジンが除く選択肢は入らない。"""
    return not o["is_locked"] and o["text_key"] not in EXCLUDED_OPTIONS


def event_facts(p: dict, floor: int) -> dict:
    """event_options_offered (と、同じ形の ancient_options_offered) の payload を直す。AI の候補に入らない選択肢は除く。
    options の各要素の index は、payload の options の中の位置。"""
    options = []
    for i, o in enumerate(p["options"]):
        if not is_candidate(o):
            continue
        key = o["text_key"]
        hover = None
        if "hover_deck_index" in o:
            hover = {"deck_index": o["hover_deck_index"]}
        elif "hover_card" in o:
            hover = {"card": card(o["hover_card"])}
        elif "hover_relic" in o:
            hover = {"relic": relic(o["hover_relic"])}
        elif "hover_potion_id" in o:
            hover = {"potion": "POTION." + o["hover_potion_id"]}
        if hover is not None and "hover_same_as_option" in o:
            hover["same_as_option"] = o["hover_same_as_option"]
        special = {}
        if key == "THE_FUTURE_OF_POTIONS.pages.INITIAL.options.POTION" and o.get("future_potion"):
            fp = o["future_potion"]
            special[12] = FUTURE_CARD_TYPES.get(fp["card_type"], 4)
            special[13] = FUTURE_RARITIES.get(fp["rarity"], 4)
        elif key.startswith("ENDLESS_CONVEYOR."):
            special[14] = p.get("conveyor_grabs") or 0
        elif key.startswith("RELIC_TRADER.pages.INITIAL.options.") and len(o.get("hover_relic_ids", [])) >= 2:
            special[15] = "RELIC." + o["hover_relic_ids"][1]
        relic_id = o.get("relic_id") or OPTION_RELICS.get(key)
        options.append({
            "index": i, "key": "EVENTOPT:" + key, "proceed": o["is_proceed"],
            "relic": ("RELIC." + relic_id) if relic_id else None,
            "values": [float(v["value"]) for v in o["description_vars"]],
            "hover": hover, "special": special,
        })
    f = state(p, floor)
    for i in p.get("bridge_pool_deck_indices") or []:
        f["deck"][i]["bridge_pool"] = True
    return {
        **f,
        "event_values": [float(v["value"]) for v in p["event_vars"]],
        "options": options,
        "usable_potion_slots": [x["slot"] for x in p["potions"] if x["usable"]],
    }


def shop_facts(p: dict, floor: int) -> dict:
    """shop_offered の payload を直す。entries は品ぞろえ (ゲームの MerchantInventory.AllEntries の順)。
    ゲームはカードの削除を禁じられていると、店に入った時点で削除を使用済みにする (NMerchantCardRemoval)。"""
    entries = []
    for e in p["entries"]:
        kind = e["kind"]
        x = {"kind": kind, "cost": e["cost"], "stocked": e["is_stocked"], "enough_gold": e["enough_gold"]}
        if kind == "card":
            x["card"] = card(e["card"]) if e.get("card") else None
        elif kind == "relic":
            x["relic"] = relic(e["relic"]) if e.get("relic") else None
        elif kind == "potion":
            x["potion"] = ("POTION." + e["potion_id"]) if e.get("potion_id") else None
        elif kind == "card_removal" and not p["card_removal_allowed"]:
            x["stocked"] = False
        entries.append(x)
    return {
        **state(p, floor),
        "shop": entries,
        "has_open_potion_slots": p["has_open_potion_slots"],
        "can_remove_potions": p["can_remove_potions"],
        "usable_potion_slots": [x["slot"] for x in p["potions"] if x["usable"]],
    }


def select_facts(p: dict, floor: int) -> dict:
    """card_select_offered の payload を直す。options の各カードは、デッキのカードならデッキの位置 (deck_index) を持つ。"""
    return {
        **state(p, floor),
        "select": {
            "options": [{"deck_index": o.get("deck_index"), "card": card(o["card"]),
                         "upgraded": card(o["upgraded"]) if o.get("upgraded") else None} for o in p["options"]],
            "min": p["min_select"], "max": p["max_select"], "cancelable": p["cancelable"], "method": p["method"],
            "prompt_table": p.get("prompt_table"), "prompt_key": p.get("prompt_key"),
            "source": p.get("source_id"), "enchantment": p.get("enchantment_id"),
        },
        "usable_potion_slots": [],
    }
