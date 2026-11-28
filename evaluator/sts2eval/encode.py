"""カード報酬の局面の事実（mod が送る JSON）から、AlphaDefect のネットワークの入力（観測）を組み立てる。

AlphaDefect の観測の符号化（engine/Sts2Headless/Engine/Observation.cs ほか、MIT ライセンス）のうち、
戦闘の外のカード報酬の判断に使う部分を Python に移したもの。ゲームのデータで決まる値は tables.json から引く。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

TOK_INTS, TOK_FEATS, TOK_PRIV = 5, 30, 2
CAND_INTS, CAND_FEATS = 5, 20
HEADER_INTS = 34

# Observation.cs の TokenKind と Zone、Decision.cs の ActionKind、RunSession の DecisionKind の値
TK_GLOBAL, TK_CREATURE, TK_POWER, TK_CARD, TK_RELIC, TK_POTION, TK_OPTION, TK_SELECT_PROMPT, TK_ENCOUNTER_POOL = 1, 2, 3, 4, 5, 6, 9, 12, 16
Z_NONE, Z_ALLY, Z_DECK, Z_OFFER, Z_UPGRADE_PREVIEW, Z_REWARD_GROUP1 = 0, 1, 7, 8, 12, 13
AK_USE_POTION, AK_DISCARD_POTION, AK_SELECT_CARD, AK_CONFIRM_SELECTION, AK_PICK_CARD_REWARD, AK_CARD_REWARD_ALT, AK_LEAVE, AK_EVENT_OPTION, AK_BUY = 3, 4, 5, 6, 7, 8, 11, 12, 14
DK_CARD_SELECT, DK_CARD_REWARD, DK_EVENT, DK_SHOP = 2, 3, 6, 8
RELIC_ACTIVE, RELIC_DISABLED = 1, 2
ENCHANT_DISABLED = 1

# Cards.cs の AddCard が、カードのキーワードを書く列
KEYWORD_COLUMNS = {"Ethereal": 9, "Retain": 10, "Exhaust": 11, "Unplayable": 12, "Innate": 15, "Sly": 18, "Eternal": 19}

MEMBERSHIP_CARD = "RELIC.MEMBERSHIP_CARD"
# カードを選ぶ画面の決まった説明文 (Observation.GenericPrompts の順)
GENERIC_SELECT_PROMPTS = ["TO_TRANSFORM", "TO_EXHAUST", "TO_REMOVE", "TO_ENCHANT", "TO_DISCARD", "TO_UPGRADE"]
# 説明文の表の名前と、その説明文を持つモデルの語彙の分類 (Observation.PromptOwner)
PROMPT_OWNER_CATEGORY = {"cards": "CARD", "relics": "RELIC", "potions": "POTION", "powers": "POWER"}
SHOP_REMOVAL = "SHOP:CARD_REMOVAL"      # Vocab.ShopRemoval


def is_shop_candidate(e: dict, open_potion_slots: bool) -> bool:
    """買える商品か (RunSession.AddShopEntries)。在庫があり、ゴールドが足り、ポーションなら枠が空いているもの。"""
    return e["stocked"] and e["enough_gold"] and not (e["kind"] == "potion" and not open_potion_slots)


def shop_item_key(e: dict) -> str:
    """商品の語彙のキー。カード・レリック・ポーションはそのもの、カードの削除は SHOP:CARD_REMOVAL。"""
    if e["kind"] == "card":
        return e["card"]["id"]
    if e["kind"] == "relic":
        return e["relic"]["id"]
    if e["kind"] == "potion":
        return e["potion"]
    return SHOP_REMOVAL


# マッドサイエンスの型 (from_mod.CARD_TYPES の番号) ごとに、エンチャントの効果を借りる基本カード
TINKER_REFERENCE_CARDS = {1: "CARD.STRIKE_IRONCLAD", 2: "CARD.DEFEND_IRONCLAD"}

# Format.cs の FormatFor（キャラクターごとの観測の形式）
FORMAT_FOR = {"CHARACTER.DEFECT": 19, "CHARACTER.REGENT": 20, "CHARACTER.SILENT": 23, "CHARACTER.FOOL": 27,
              "CHARACTER.IRONCLAD": 28, "CHARACTER.NECROBINDER": 28}


@dataclass
class Obs:
    """sts2env.protocol.Obs と同じ並び（parse した後の形。特徴の列は TOK_FEATS、CAND_FEATS まで 0 で埋める）。"""
    header: np.ndarray
    tok_ints: np.ndarray
    tok_feats: np.ndarray
    tok_priv: np.ndarray
    cand_ints: np.ndarray
    cand_feats: np.ndarray
    labels: list
    extra: dict | None


class Vocab:
    """Vocab.cs と同じ ID の付け方：vocab.txt の行番号（先頭 2 行は <pad> と <unk>）。aliases.txt の新しい名前は古い名前の ID にする。"""

    def __init__(self, catalog_dir: Path):
        lines = (catalog_dir / "vocab.txt").read_text(encoding="utf-8").split("\n")
        self.ids = {k: i for i, k in enumerate(lines) if k and i >= 2}
        self.aliases = {}
        alias_path = catalog_dir / "aliases.txt"
        if alias_path.exists():
            for raw in alias_path.read_text(encoding="utf-8").split("\n"):
                f = raw.split("#")[0].split()
                if len(f) == 2 and f[1] in self.ids:
                    self.aliases[f[0]] = self.ids[f[1]]

    def id(self, key: str | None) -> int:
        if key is None:
            return 0
        if key in self.aliases:
            return self.aliases[key]
        return self.ids.get(key, 1)


class Encoder:
    def __init__(self, tables: dict, vocab: Vocab):
        self.t = tables
        self.v = vocab

    def encode(self, f: dict) -> Obs:
        fmt = FORMAT_FOR[f["character"]]
        v27 = fmt >= 27
        ti: list[list[int]] = []
        tf: list[list[float]] = []

        def emit(ints: list[int], feats: dict[int, float] | list[float]) -> int:
            row = [0.0] * TOK_FEATS
            items = feats.items() if isinstance(feats, dict) else enumerate(feats)
            for k, x in items:
                row[k] = float(x)
            ti.append(list(ints)); tf.append(row)
            return len(ti) - 1

        def add_card(card: dict, zone: int) -> int:
            """Cards.cs の AddCard と同じ順に記録を足す：カード、苦痛、エンチャントの附帯の記録（無効、再演の回数）。"""
            if card.get("tinker"):      # マッドサイエンス：型と追加効果ごとの記録
                ups = self.t["mad_science"][str(fmt)][f'{card["tinker"]["type"]}.{card["tinker"]["rider"]}']
            else:
                ups = self.t["cards"][card["id"]][str(fmt)]
            records = ups[min(card["upgrade"], len(ups) - 1)]
            first = len(ti)
            ints, feats = records[0]
            emit([ints[0], ints[1], zone, -1, ints[4]], feats)
            # ランの途中で値が変わるカード（入った部屋の数を覚えるダウジングなど）は、送られたカードの数値で上書きする。
            # 牌組や供選択のカードでは、16、17 列はダメージ、ブロックと同じ値になる（Cards.cs の AddCard）
            if not card.get("tinker"):
                for name, col in self.t["var_columns"][card["id"]][str(fmt)]:
                    if name in card.get("vars", {}):
                        tf[first][col] = card["vars"][name]
                        if col in (5, 6):
                            tf[first][col + 11] = card["vars"][name]
            enc, aff = card.get("enchantment"), card.get("affliction")
            effect = self.enchant_effect(card, fmt) if enc else None
            if enc:
                ti[first][4] = self.v.id(enc["id"])
                if effect:
                    a = enc["amount"]
                    for col, d in effect["d1"].items():
                        tf[first][int(col)] += d
                    for col, d in effect["slope"].items():
                        tf[first][int(col)] += (a - 1) * d
                    if enc["status"] == ENCHANT_DISABLED:
                        for col, d in effect["dis"].items():
                            tf[first][int(col)] += d
                else:
                    tf[first][13] = enc["amount"]
            # コストとキーワードはエンチャントやイベントでも変わるので、送られたカードの今の値で上書きする（AddCard の 0、2、9–12、15、18、19 列）
            if "keywords" in card:
                if card["cost"] is not None:
                    tf[first][0] = card["cost"]
                if tf[first][1] != 2:      # 星の X コスト（列 1 が 2）は列 2 を 0 にする
                    tf[first][2] = card["star_cost"]
                for kw, col in KEYWORD_COLUMNS.items():
                    tf[first][col] = 1.0 if kw in card["keywords"] else 0.0
            if aff:
                tf[first][14] = aff["amount"]
                emit([TK_POWER, self.v.id(aff["id"]), zone, first, 0], {0: aff["amount"], 1: 1})
            if effect:
                disabled = enc["status"] == ENCHANT_DISABLED
                extra = effect["dis_extra"] if disabled else effect["extra"]
                for k, (e_ints, e_feats) in enumerate(extra):
                    row = list(e_feats)
                    if not disabled:
                        for col, d in effect["extra_slope"][k].items():
                            row[int(col)] += (enc["amount"] - 1) * d
                    emit([e_ints[0], e_ints[1], zone, first, e_ints[4]], row)
            elif enc and enc["status"] == ENCHANT_DISABLED:
                emit([TK_POWER, self.v.id(enc["id"]), zone, first, 0], {0: enc["amount"], 3: 1})
            # 滑る橋で次に失う可能性のあるデッキのカード (Cards.cs の CARDMOD:BRIDGE_POOL)
            if zone == Z_DECK and card.get("bridge_pool"):
                emit([TK_POWER, self.v.id("CARDMOD:BRIDGE_POOL"), zone, first, 0], {18: 1})
            for ints, feats in records[1:]:
                emit([ints[0], ints[1], zone, first, ints[4]], feats)
            return first

        # 全体の記録（Observation.AddGlobal）
        odds = f["unknown_odds"]
        emit([TK_GLOBAL, self.v.id(f["character"]), Z_NONE, -1, self.v.id(f["act"])],
             {0: f["act_index"], 1: f["floor"], 2: f["ascension"], 3: f["gold"], 4: f["hp"], 5: f["max_hp"],
              11: f["potion_slots"], 12: len(f["deck"]), 14: f["room_type"], 15: 0,
              16: max(0, odds[0]), 17: max(0, odds[1]), 18: max(0, odds[2]), 19: f["potion_reward_odds"]})
        # 戦闘の外：プレイヤーの生物の記録と牌組（AddOutOfCombat）
        emit([TK_CREATURE, self.v.id(f["character"]), Z_ALLY, -1, 0], {0: f["hp"], 1: f["max_hp"], 3: 1, 5: 1})
        deck_tok = [add_card(c, Z_DECK) for c in f["deck"]]
        def add_relic(r: dict, zone: int, wax_order: int = 0) -> int:
            feats = {0: r["amount"], 1: int(r["show_counter"]), 2: int(r["used_up"]), 3: int(r["wax"]),
                     4: int(r["melted"] or r["status"] == RELIC_DISABLED), 5: int(r["status"] == RELIC_ACTIVE), 7: wax_order,
                     9: r.get("wuppy_max_hp") or 0}
            return emit([TK_RELIC, self.v.id(r["id"]), zone, -1, 0], feats)

        # レリック（AddRelic）。蝋のレリックは、まだ溶けていないものに先頭から 1, 2, … と順番を付ける
        wax = 0
        for r in f["relics"]:
            if r["wax"] and not r["melted"]:
                wax += 1
            add_relic(r, Z_ALLY, wax if r["wax"] and not r["melted"] else 0)
        # ポーション（AddPotion）
        potion_tok = {}
        for p in f["potions"]:
            potion_tok[p["slot"]] = emit([TK_POTION, self.v.id(p["id"]), Z_ALLY, -1, 0], {0: p["slot"], 1: int(self.t["potions"][p["id"]])})
        cf: dict[int, dict[int, float]] = {}      # 候補の位置 → 候補の特徴 (0 でない列だけ)
        if "options" in f:
            ci = self.event_choices(f, emit, add_card, add_relic, potion_tok, deck_tok)
        elif "shop" in f:
            ci = self.shop_choices(f, emit, add_card, add_relic, potion_tok, cf)
        elif "select" in f:
            ci = self.select_choices(f["select"], emit, add_card, deck_tok)
        else:
            ci = self.card_reward_choices(f, emit, add_card, add_relic)
        visited = self.visited(f)
        self.encounter_pool(f, visited, emit)

        h = np.zeros(HEADER_INTS, np.int32)
        h[0] = fmt; h[1] = DK_EVENT if "options" in f else DK_SHOP if "shop" in f else DK_CARD_SELECT if "select" in f else DK_CARD_REWARD; h[2] = len(ti); h[3] = len(ci)
        h[6] = f["act_index"]; h[7] = f["floor"]; h[8] = f["hp"]; h[9] = f["max_hp"]; h[10] = f["gold"]
        h[16] = self.v.id(f["bosses"][0]); h[17] = self.v.id(f["bosses"][1])
        act = self.t["acts"][f["act"]]
        h[18] = len(visited["normal"]); h[19] = len(visited["elite"]); h[20] = max(0, act["n_weak"] - len(visited["normal"]))
        h[21], h[22] = self.last_encounters(f)
        total = 2 if f["bosses"][1] else 1
        done = sum(1 for r in f["rooms_this_act"] or [] if r["room_type"] == ROOM_BOSS)
        h[24] = min(done, total); h[25] = max(0, total - done)
        h[26] = 1; h[28] = f["card_removals_used"]; h[29] = removal_price(f)
        h[30] = sum(1 for r in f.get("other_rewards", []) if r["type"] == "CardReward")

        n = len(ti)
        tok_feats = np.zeros((n, TOK_FEATS), np.float32); tok_feats[:] = tf
        if not v27:
            tok_feats[:, 20:] = 0
        cand_ints = np.array(ci, np.int32).reshape(-1, CAND_INTS)
        cand_feats = np.zeros((len(ci), CAND_FEATS), np.float32)
        for k, feats in cf.items():
            for col, x in feats.items():
                cand_feats[k, col] = x
        return Obs(h, np.array(ti, np.int32).reshape(-1, TOK_INTS), tok_feats, np.zeros((n, TOK_PRIV), np.float32),
                   cand_ints, cand_feats, [], None)

    def card_reward_choices(self, f: dict, emit, add_card, add_relic) -> list[list[int]]:
        """カード報酬の判断の、見えている報酬の記録と候補。"""
        # 同じ報酬画面でまだ受け取っていない他の報酬（EncodeBody の d.Shown と Ref）
        for r in f.get("other_rewards", []):
            kind = r["type"]
            if kind == "CardReward":
                emit([TK_OPTION, self.v.id("REWARD:CardReward"), Z_REWARD_GROUP1 + min(r["group"], 2), -1, 0], {})
                for c in r["cards"]:
                    add_card(c, Z_REWARD_GROUP1 + min(r["group"], 2))
            elif kind == "GoldReward":
                emit([TK_OPTION, self.v.id("REWARD:GoldReward"), Z_OFFER, -1, 0], {0: r["amount"]})
            elif kind == "PotionReward":
                emit([TK_POTION, self.v.id(r["potion"]), Z_OFFER, -1, 0], {0: -1, 1: int(self.t["potions"][r["potion"]])})
            elif kind == "RelicReward":
                add_relic(r["relic"], Z_OFFER)
            else:
                emit([TK_OPTION, self.v.id("REWARD:" + kind), Z_OFFER, -1, 0], {})
        # 選択肢（AddChoices）：3 枚はそれぞれのカードの記録を指し、スキップなどは何も指さない
        ci = []
        for c in f["offered"]:
            ci.append([AK_PICK_CARD_REWARD, add_card(c, Z_OFFER), -1, 0, 0])
        for key in f["alternatives"]:
            ci.append([AK_CARD_REWARD_ALT, -1, -1, self.v.id(key), 0])
        return ci

    def event_choices(self, f: dict, emit, add_card, add_relic, potion_tok: dict, deck_tok: list[int]) -> list[list[int]]:
        """イベントの判断の候補（RunSession.EventDecision と Observation.AddEventOption）。
        選択肢ごとに、選択肢の記録と、マウスを載せると出るカード・レリック・ポーションの記録を足す。
        そのあとに、戦闘の外で使えるポーションを使う候補が並ぶ。"""
        ci = []
        hover_tok: dict[int, int] = {}      # payload の options の位置 → その選択肢の説明の記録
        for o in f["options"]:
            feats = {0: 0, 1: int(o["proceed"])}
            # 2–7：選択肢の説明文の数値、8–11 と 16–19：イベント全体の数値（どちらも定義の順に前から）
            for k, x in enumerate(o["values"][:6]):
                feats[2 + k] = x
            # 12–15：イベントごとの値 (ポーションの未来の種類と稀少度、コンベアで取った回数、交換で受け取るレリック)
            for col, x in o["special"].items():
                feats[col] = self.v.id(x) if isinstance(x, str) else x
            for j, x in enumerate(f["event_values"][:8]):
                feats[8 + j if j < 4 else 12 + j] = x
            tok = emit([TK_OPTION, self.v.id(o["key"]), Z_OFFER, -1, self.v.id(o["relic"])], feats)
            b, hover = -1, o["hover"]
            # 前の選択肢と同じものや、デッキのカードそのものは、新しい記録を作らずに既にある記録を指す (Observation.Ref)
            if hover and hover.get("same_as_option") in hover_tok:
                b = hover_tok[hover["same_as_option"]]
            elif hover and "deck_index" in hover:
                b = deck_tok[hover["deck_index"]]
            elif hover and "card" in hover:
                b = add_card(hover["card"], Z_OFFER)
            elif hover and "relic" in hover:
                b = add_relic(hover["relic"], Z_OFFER)
            elif hover and "potion" in hover:
                b = emit([TK_POTION, self.v.id(hover["potion"]), Z_OFFER, -1, 0], {0: -1, 1: int(self.t["potions"][hover["potion"]])})
            if b >= 0:
                hover_tok[o["index"]] = b
            ci.append([AK_EVENT_OPTION, tok, b, 0, 0])
        for slot in f["usable_potion_slots"]:
            ci.append([AK_USE_POTION, potion_tok[slot], -1, 0, 0])
        return ci

    def shop_choices(self, f: dict, emit, add_card, add_relic, potion_tok: dict, cf: dict) -> list[list[int]]:
        """ショップの判断の記録と候補 (RunSession.ShopDecision、Observation.EncodeBody の d.Shown と d.Locked、AddChoices)。
        品ぞろえの順に、買える商品が候補になる。そのあとに、店を出る候補、ポーションを使う候補、ポーションを捨てる候補が並ぶ。"""
        shop, gold = f["shop"], f["gold"]
        open_slots = f["has_open_potion_slots"]
        # ポーションの枠が満杯のとき、棚のポーションは候補にならないが、値段付きで見えている (d.Shown)
        if not open_slots:
            for e in shop:
                if e["kind"] == "potion" and e["stocked"] and e["potion"]:
                    emit([TK_POTION, self.v.id(e["potion"]), Z_OFFER, -1, 0], {0: -1, 1: int(self.t["potions"][e["potion"]]), 2: e["cost"]})
        # 買えない商品 (d.Locked)：全体の記録に付けた能力の記録。0 値段、1 足りないゴールド、2 種類、17 は 1
        category = {"card": 1, "relic": 2, "potion": 3, "card_removal": 4}
        for e in shop:
            if e["stocked"] and not e["enough_gold"]:
                emit([TK_POWER, self.v.id(shop_item_key(e)), Z_OFFER, 0, 0],
                     {0: e["cost"], 1: max(0, e["cost"] - gold), 2: category.get(e["kind"], 4), 17: 1})
        buys = [e for e in shop if is_shop_candidate(e, open_slots)]
        # 会員カードを売っていて、まだ持っていないとき、ほかの商品の候補に会員カードを買ったあとの値段を付ける
        has_member = any(r["id"] == MEMBERSHIP_CARD for r in f["relics"])
        member_offer = not has_member and any(e["kind"] == "relic" and e["relic"] and e["relic"]["id"] == MEMBERSHIP_CARD for e in buys)
        ci = []
        for e in buys:
            if e["kind"] == "card":
                a = add_card(e["card"], Z_OFFER)
            elif e["kind"] == "relic":
                a = add_relic(e["relic"], Z_OFFER)
            elif e["kind"] == "potion":
                a = emit([TK_POTION, self.v.id(e["potion"]), Z_OFFER, -1, 0], {0: -1, 1: int(self.t["potions"][e["potion"]])})
            else:
                a = emit([TK_OPTION, self.v.id(SHOP_REMOVAL), Z_OFFER, -1, 0], {})
            is_card = e["kind"] == "relic" and e["relic"]["id"] == MEMBERSHIP_CARD
            price = math.floor(e["cost"] * 0.5) if member_offer and not is_card else e["cost"]
            cf[len(ci)] = {0: e["cost"], 4: price, 5: int(is_card), 6: int(member_offer)}
            ci.append([AK_BUY, a, -1, 0, 0])
        ci.append([AK_LEAVE, -1, -1, 0, 0])
        for slot in f["usable_potion_slots"]:
            ci.append([AK_USE_POTION, potion_tok[slot], -1, 0, 0])
        # 枠が満杯で、買えるポーションがあるときだけ、捨てて枠を空ける候補がある
        if not open_slots and f["can_remove_potions"] and any(e["kind"] == "potion" and e["stocked"] and e["enough_gold"] for e in shop):
            for p in f["potions"]:
                ci.append([AK_DISCARD_POTION, potion_tok[p["slot"]], -1, 0, 0])
        return ci

    def select_choices(self, sel: dict, emit, add_card, deck_tok: list[int]) -> list[list[int]]:
        """カードを選ぶ画面の判断の記録と候補 (RunSession.CardSelectDecision、Observation.AddSelectPrompt)。1 枚目を選ぶ時点だけを扱う。
        画面の説明の記録のあとに、カードごとの候補、確定する候補、閉じる候補が並ぶ。"""
        options = sel["options"]
        max_n = min(sel["max"], len(options))
        # 画面の説明の記録：0–5 決まった説明文 (鍛える・削除するなど)、6 カードやレリック自身の説明文、7 最少枚数、8 最多枚数、
        # 9 選んだ枚数、10 閉じられるか、11 選択肢の数、12–15 どこから選ぶか (手札・戦闘の山・デッキ・そのほか)
        feats = {7: min(sel["min"], max_n), 8: max_n, 9: 0, 10: int(sel["cancelable"]), 11: len(options)}
        src = 0
        table, key = sel["prompt_table"], sel["prompt_key"] or ""
        if table == "card_selection" and key in GENERIC_SELECT_PROMPTS:
            feats[GENERIC_SELECT_PROMPTS.index(key)] = 1
        elif key.endswith(".selectionScreenPrompt") and table in PROMPT_OWNER_CATEGORY:
            owner = PROMPT_OWNER_CATEGORY[table] + "." + key[:-len(".selectionScreenPrompt")]
            if self.v.id(owner) != 1:
                feats[6] = 1
                src = self.v.id(owner)
        if src == 0:
            src = self.v.id(sel["source"])
        method = sel["method"]
        if method.startswith("FromHand"):
            feats[12] = 1
        elif method == "FromCombatPile":
            feats[13] = 1
        elif method.startswith("FromDeck"):
            feats[14] = 1
        elif method:
            feats[15] = 1
        emit([TK_SELECT_PROMPT, src, Z_NONE, -1, self.v.id(sel["enchantment"])], feats)
        # 鍛える画面は、鍛えられるカードがあれば閉じられず、1 枚は選ぶ (RunSession.CardSelectDecision)
        min_n = min(sel["min"], max_n)
        upgrade = method == "FromDeckForUpgrade" and max_n > 0
        if upgrade:
            min_n = max(min_n, 1)
        cancel = sel["cancelable"] and not upgrade
        ci = []
        for o in options:
            # 鍛えたあとのカードの記録を先に足し、候補の 2 つ目の対象にする
            b = add_card(o["upgraded"], Z_UPGRADE_PREVIEW) if o["upgraded"] else -1
            a = deck_tok[o["deck_index"]] if o["deck_index"] is not None else add_card(o["card"], Z_OFFER)
            ci.append([AK_SELECT_CARD, a, b, 0, 0])
        if min_n <= 0:
            ci.append([AK_CONFIRM_SELECTION, -1, -1, 0, 0])
        if cancel:
            ci.append([AK_LEAVE, -1, -1, 0, 0])
        return ci

    def enchant_effect(self, card: dict, fmt: int) -> dict | None:
        """エンチャントの効果の表（build_enchant_table.py）の、このカードと強化の回数の分。表に無い組み合わせは None。"""
        by_card = self.t.get("enchant_effects", {}).get(card["enchantment"]["id"], {})
        upgrade = card["upgrade"]
        if card.get("tinker"):
            # マッドサイエンスは型で効果が変わるので表に無い。同じ型の基本カード (強化していないもの) の効果を使う
            by_fmt, upgrade = by_card.get(TINKER_REFERENCE_CARDS.get(card["tinker"]["type"], "")), 0
        else:
            by_fmt = by_card.get(card["id"])
        if not by_fmt:
            return None
        ups = by_fmt["28" if fmt == 28 else "19"]
        return ups[min(upgrade, len(ups) - 1)]

    def visited(self, f: dict) -> dict:
        """この幕で入った普通戦・精英戦の遭遇（入った順）。ゲームの階ごとの記録の部屋から取る。"""
        act = self.t["acts"][f["act"]]
        pool_normal, pool_elite = set(act["weak"]) | set(act["regular"]), set(act["elite"])
        normal, elite = [], []
        for r in f["rooms_this_act"] or []:
            # イベントの中の戦闘（部屋の種類は普通戦）は、幕の出現リストから引かれないので数えない
            if r["room_type"] == ROOM_MONSTER and r["model_id"] in pool_normal:
                normal.append(r["model_id"])
            elif r["room_type"] == ROOM_ELITE and r["model_id"] in pool_elite:
                elite.append(r["model_id"])
        return {"normal": normal, "elite": elite}

    def last_encounters(self, f: dict) -> tuple[int, int]:
        """この幕で最後に入った普通戦・精英戦の遭遇（RunInfo.cs の ActHistory）。こちらはイベントの中の戦闘も数える。"""
        last = {ROOM_MONSTER: 0, ROOM_ELITE: 0}
        for r in f["rooms_this_act"] or []:
            if r["model_id"] and r["room_type"] in last:
                last[r["room_type"]] = self.v.id(r["model_id"])
        return last[ROOM_MONSTER], last[ROOM_ELITE]

    def encounter_pool(self, f: dict, visited: dict, emit) -> None:
        """この幕の出現リストの記録（RunInfo.cs の EncounterPool）。"""
        act = self.t["acts"][f["act"]]
        tags = self.t["encounter_tags"]
        n_weak = act["n_weak"]
        normal, elite = visited["normal"], visited["elite"]

        def bag(pool: list[str], drawn: list[str]) -> list[str]:
            b: list[str] = []
            for e in drawn:
                if not b:
                    b.extend(pool)
                if e in b:
                    b.remove(e)
            if not b:
                b.extend(pool)
            return b

        def shares(a: str, b: str | None) -> bool:
            return b is not None and bool(set(tags.get(a, [])) & set(tags.get(b, [])))

        def emit3(pool: list[str], slot: int, drawn: list[str], b: list[str] | None, last: str | None) -> None:
            nxt = [e for e in b if e != last and not shares(e, last)] if b is not None else None
            for e in pool:
                feats = {slot: 1, 3: drawn.count(e)}
                if b is not None:
                    feats[4] = int(e in b)
                    feats[5] = 1.0 / len(nxt) if nxt and e in nxt else 0
                emit([TK_ENCOUNTER_POOL, self.v.id(e), Z_NONE, -1, 0], feats)

        last_n = normal[-1] if normal else None
        in_weak = len(normal) < n_weak
        emit3(act["weak"], 0, normal, bag(act["weak"], normal[:n_weak]) if in_weak else None, last_n)
        emit3(act["regular"], 1, normal, None if in_weak else bag(act["regular"], normal[n_weak:]), last_n)
        emit3(act["elite"], 2, elite, bag(act["elite"], elite), elite[-1] if elite else None)


# ゲームの RoomType の値
ROOM_MONSTER, ROOM_ELITE, ROOM_BOSS = 1, 2, 3


def removal_price(f: dict) -> int:
    """商店でカードを削除する次の価格（MerchantCardRemovalEntry.CalcCost）。アセンションの Inflation で基本の価格と値上がり幅が変わる。"""
    inflation = f["ascension"] >= ASCENSION_INFLATION
    price = (100 if inflation else 75) + (50 if inflation else 25) * f["card_removals_used"]
    # 商店の価格を変えるレリック（Hook.ModifyMerchantPrice）。ゲームは掛けた後で整数に切り捨てる
    for r in f["relics"]:
        if r["id"] in MERCHANT_PRICE_FACTOR:
            price *= MERCHANT_PRICE_FACTOR[r["id"]]
    return int(price)


# TheCourier は 20% 引き、MembershipCard は半額（各レリックの Discount）
MERCHANT_PRICE_FACTOR = {"RELIC.THE_COURIER": Fraction(4, 5), "RELIC.MEMBERSHIP_CARD": Fraction(1, 2)}


ASCENSION_INFLATION = 6      # AscensionLevel.Inflation
