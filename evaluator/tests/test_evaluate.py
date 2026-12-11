"""Evaluator.evaluate と HTTP の入り口の試験。models/ に ONNX のモデルが要る (README.md「モデルの作り方」)。"""
import copy
import gzip
import http.client
import json
import math
import threading
import unittest
from pathlib import Path

from sts2eval.evaluate import (INVALID_PAYLOAD, OK, UNKNOWN_CARD, UNKNOWN_RELIC, UNSUPPORTED_CHARACTER, UNSUPPORTED_VERSION,
                               Evaluator)
from sts2eval.server import DualStackServer, make_handler

HERE = Path(__file__).parent
ROOT = HERE.parent
VERSION = "v0.114.0"

# 実際のゲーム (v0.114.0、フール、アセンション 10、2 階) で mod が送った card_reward_offered。
# 提示されたカードは SORROWFUL_STRIKE・CHO_BARBS・ALL_IS_WELL で、プレイヤーは CHO_BARBS を取った。
GAME_EVENT = json.loads((HERE / "fixtures" / "game_event_fool_f2.json").read_text(encoding="utf-8"))


# エンジンで集めた、ディフェクトのイベントの選択肢の局面 (fixtures/DEFECT.events.frames.jsonl.gz)。
# 先頭はネオーで、選択肢は LOST_COFFER・NEOWS_TALISMAN・LEAFY_POULTICE。戦闘の外で使えるポーションを 2 つ持っている。
# 8 行目は審判 (TRIAL) の 2 ページ目で、選択肢は GUILTY・INNOCENT
EVENT_ROWS = [json.loads(line)["mod"] for line in gzip.open(HERE / "fixtures" / "DEFECT.events.frames.jsonl.gz", "rt")]
ANCIENT_PAYLOAD = EVENT_ROWS[0]
TRIAL_PAYLOAD = EVENT_ROWS[7]


def event(payload: dict, id_: int = 1, floor: int = 2) -> dict:
    return {"id": id_, "player_id": GAME_EVENT["player_id"], "floor": floor, "payload": payload}


# エンジンで集めた、フールのショップの局面 (fixtures/FOOL.shops.frames.jsonl.gz)。
# ディフェクトのモデルは学習のあとで増えたカードを知らず、ショップの多くが unknown_card になるので、フールを使う
SHOP_ROWS = [json.loads(line)["mod"] for line in gzip.open(HERE / "fixtures" / "FOOL.shops.frames.jsonl.gz", "rt")]


def options_event(payload: dict, id_: int = 1, event_type: str = "event_options_offered") -> dict:
    return {**event(payload, id_, floor=1), "event_type": event_type}


class EvaluateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evaluator = Evaluator(ROOT / "data", ROOT / "models")

    def test_game_event(self):
        [r] = self.evaluator.evaluate(VERSION, [event(GAME_EVENT["payload"])])
        self.assertEqual(r["status"], OK)
        self.assertEqual(r["model"], "fool_ema_v24181")
        self.assertEqual(len(r["card_probs"]), 3)
        self.assertEqual(list(r["alternative_probs"]), ["Skip"])
        self.assertAlmostEqual(sum(r["card_probs"]) + sum(r["alternative_probs"].values()), 1.0, places=6)
        self.assertEqual(max(range(3), key=lambda i: r["card_probs"][i]), 1)  # CHO_BARBS
        self.assertTrue(math.isfinite(r["value"]))

    def test_unsupported_version(self):
        [r] = self.evaluator.evaluate("v0.0.0", [event(GAME_EVENT["payload"])])
        self.assertEqual(r, {"id": 1, "status": UNSUPPORTED_VERSION})

    def test_version_based_on_earlier_version(self):
        # v0.115.0 は v0.114.0 の表を流用する。ディフェクトは v0.115.0 で変わっていないので、v0.114.0 と同じ評価になる
        [r] = self.evaluator.evaluate("v0.115.0", [options_event(ANCIENT_PAYLOAD)])
        [base] = self.evaluator.evaluate(VERSION, [options_event(ANCIENT_PAYLOAD)])
        self.assertEqual(r["status"], OK)
        self.assertEqual(r, base)

    def test_character_changed_in_version(self):
        # フールのカードは v0.115.0 で変わったので、v0.114.0 の表では評価しない
        [r] = self.evaluator.evaluate("v0.115.0", [event(GAME_EVENT["payload"])])
        self.assertEqual(r, {"id": 1, "status": UNSUPPORTED_VERSION})

    def test_unsupported_character(self):
        payload = copy.deepcopy(GAME_EVENT["payload"])
        payload["character_id"] = "UNKNOWN_CHARACTER"
        [r] = self.evaluator.evaluate(VERSION, [event(payload)])
        self.assertEqual(r, {"id": 1, "status": UNSUPPORTED_CHARACTER})

    def test_card_added_after_training(self):
        # OPTIMISM は v0.114.0 で増えたカードで、フールのモデルの語彙 (2,557) より後の ID を持つ
        payload = copy.deepcopy(GAME_EVENT["payload"])
        payload["offered"][0]["card_id"] = "OPTIMISM"
        [r] = self.evaluator.evaluate(VERSION, [event(payload)])
        self.assertEqual(r, {"id": 1, "status": UNKNOWN_CARD, "model": "fool_ema_v24181"})

    def test_card_not_in_vocabulary(self):
        payload = copy.deepcopy(GAME_EVENT["payload"])
        payload["offered"][0]["card_id"] = "NO_SUCH_CARD"
        [r] = self.evaluator.evaluate(VERSION, [event(payload)])
        self.assertEqual(r["status"], UNKNOWN_CARD)

    def test_card_reward_opened_earlier_on_same_floor(self):
        # 同じ報酬画面にカード報酬が 2 つあり、1 つ目を開いて閉じてから 2 つ目を開いた場面
        gold, card_reward = GAME_EVENT["payload"]["rewards"]
        cards_a = GAME_EVENT["payload"]["offered"]
        cards_b = GAME_EVENT["payload"]["deck"][-4:-1]

        def opening(offered: list, a_is_this: bool) -> dict:
            p = copy.deepcopy(GAME_EVENT["payload"])
            p["offered"] = offered
            p["rewards"] = [gold, {**card_reward, "is_this": a_is_this, "cards": cards_a},
                            {**card_reward, "is_this": not a_is_this, "cards": cards_b}]
            return p

        first, second = opening(cards_a, True), opening(cards_b, False)
        alone = self.evaluator.evaluate(VERSION, [event(second, 2)])[0]
        after_first = self.evaluator.evaluate(VERSION, [event(first, 1), event(second, 2)])[1]
        other_floor = self.evaluator.evaluate(VERSION, [event(first, 1, floor=1), event(second, 2)])[1]
        # 先に開いたカード報酬は入力から外れるので、同じ階で先に開いたときだけ評価が変わる
        self.assertNotEqual(alone["value"], after_first["value"])
        self.assertEqual(alone["value"], other_floor["value"])

    def test_ancient_options(self):
        [r] = self.evaluator.evaluate(VERSION, [options_event(ANCIENT_PAYLOAD)])
        self.assertEqual((r["status"], r["model"]), (OK, "student_e_v165018"))
        # ポーションを使う候補の確率は除き、選択肢の確率だけで和が 1 になる
        self.assertEqual(len(r["option_probs"]), 3)
        self.assertAlmostEqual(sum(r["option_probs"]), 1.0, places=6)
        self.assertTrue(math.isfinite(r["value"]))
        self.assertNotIn("card_probs", r)

    def test_ancient_locked_option(self):
        # 選べない選択肢は AI の候補に入らないので、その位置の確率は None になり、残りの選択肢で和が 1 になる
        payload = copy.deepcopy(ANCIENT_PAYLOAD)
        payload["options"][1]["is_locked"] = True
        [r] = self.evaluator.evaluate(VERSION, [options_event(payload)])
        self.assertIsNone(r["option_probs"][1])
        self.assertAlmostEqual(r["option_probs"][0] + r["option_probs"][2], 1.0, places=6)

    def test_ancient_relic_added_after_training(self):
        # BYRDINE は、ディフェクトのモデルの語彙 (2,286) より後の ID を持つ
        payload = copy.deepcopy(ANCIENT_PAYLOAD)
        payload["options"][0]["relic_id"] = "BYRDINE"
        [r] = self.evaluator.evaluate(VERSION, [options_event(payload)])
        self.assertEqual(r, {"id": 1, "status": UNKNOWN_RELIC, "model": "student_e_v165018"})

    def test_event_options_of_old_mod(self):
        # エンシェントだけを送っていた mod の ancient_options_offered も、同じ形の payload として評価する
        [old] = self.evaluator.evaluate(VERSION, [options_event(ANCIENT_PAYLOAD, event_type="ancient_options_offered")])
        [new] = self.evaluator.evaluate(VERSION, [options_event(ANCIENT_PAYLOAD)])
        self.assertEqual(old, new)

    def test_event_option_excluded_by_engine(self):
        # 審判の DOUBLE_DOWN はランの放棄の確認を出すだけなので、AI の候補に入れず、その位置の確率は None になる
        payload = copy.deepcopy(TRIAL_PAYLOAD)
        payload["options"][1]["text_key"] = "TRIAL.pages.REJECT.options.DOUBLE_DOWN"
        [r] = self.evaluator.evaluate(VERSION, [options_event(payload)])
        self.assertEqual(r["option_probs"][1], None)
        self.assertAlmostEqual(r["option_probs"][0], 1.0, places=6)

    def test_shop(self):
        # 枠が満杯で棚のポーションが買えず、買えない商品もある局面を選ぶ
        payload = next(r for r in SHOP_ROWS if not r["has_open_potion_slots"] and any(e["is_stocked"] and not e["enough_gold"] for e in r["entries"]))
        [r] = self.evaluator.evaluate(VERSION, [{**event(payload), "event_type": "shop_offered"}])
        self.assertEqual(r["status"], OK)
        self.assertEqual(len(r["entry_probs"]), len(payload["entries"]))
        for e, x in zip(payload["entries"], r["entry_probs"]):
            buyable = e["is_stocked"] and e["enough_gold"] and e["kind"] != "potion"
            self.assertEqual(x is not None, buyable, e)
        # ポーションを使う・捨てる候補の確率は除き、買える商品と店を出ることだけで和が 1 になる
        self.assertAlmostEqual(sum(x for x in r["entry_probs"] if x is not None) + r["leave_prob"], 1.0, places=6)

    def test_shop_with_only_leaving(self):
        # 買えるものが無く、使えるポーションも無いとき、候補は店を出ることだけになる。
        # 書き出したモデルは候補が 1 つの観測を計算できないので、モデルを通さずに確率 1 を返し、局面の値は返さない
        payload = copy.deepcopy(SHOP_ROWS[0])
        payload["gold"] = 0
        for e in payload["entries"]:
            e["enough_gold"] = False
        for x in payload["potions"]:
            x["usable"] = False
        [r] = self.evaluator.evaluate(VERSION, [{**event(payload), "event_type": "shop_offered"}])
        self.assertEqual((r["status"], r["leave_prob"], r["value"]), (OK, 1.0, None))
        self.assertTrue(all(x is None for x in r["entry_probs"]))

    def test_shop_card_added_after_training(self):
        payload = copy.deepcopy(SHOP_ROWS[0])
        next(e for e in payload["entries"] if e["kind"] == "card")["card"]["card_id"] = "NO_SUCH_CARD"
        [r] = self.evaluator.evaluate(VERSION, [{**event(payload), "event_type": "shop_offered"}])
        self.assertEqual(r["status"], UNKNOWN_CARD)

    def test_characters_interleaved(self):
        # マルチプレイでは全員分の event が交互に届く。評価はキャラクターごとにまとめて行うが、結果は届いた順に返す
        fool_a, fool_b = event(GAME_EVENT["payload"], 1), event(GAME_EVENT["payload"], 3, floor=3)
        defect = options_event(ANCIENT_PAYLOAD, 2)
        results = self.evaluator.evaluate(VERSION, [fool_a, defect, fool_b])
        self.assertEqual([r["id"] for r in results], [1, 2, 3])
        self.assertEqual([r["model"] for r in results], ["fool_ema_v24181", "student_e_v165018", "fool_ema_v24181"])
        self.assertEqual(results[0], self.evaluator.evaluate(VERSION, [fool_a])[0])

    def test_card_select(self):
        # 店でのカードの削除のように閉じられる画面では、閉じる候補の確率が skip_prob になる
        rows = [json.loads(line)["mod"] for line in gzip.open(HERE / "fixtures" / "FOOL.selects.frames.jsonl.gz", "rt")]
        payload = next(r for r in rows if r["cancelable"] and r["method"] != "FromDeckForUpgrade")
        [r] = self.evaluator.evaluate(VERSION, [{**event(payload), "event_type": "card_select_offered"}])
        self.assertEqual(r["status"], OK)
        self.assertEqual(len(r["card_probs"]), len(payload["options"]))
        self.assertAlmostEqual(sum(r["card_probs"]) + r["skip_prob"], 1.0, places=6)
        # 鍛える画面は閉じられないので、skip_prob は無い
        upgrade = next(r for r in rows if r["method"] == "FromDeckForUpgrade")
        [u] = self.evaluator.evaluate(VERSION, [{**event(upgrade), "event_type": "card_select_offered"}])
        self.assertEqual(u["skip_prob"], None)
        self.assertAlmostEqual(sum(u["card_probs"]), 1.0, places=6)

    def test_unknown_event_type(self):
        [r] = self.evaluator.evaluate(VERSION, [{**event(GAME_EVENT["payload"]), "event_type": "rest_site_offered"}])
        self.assertEqual(r, {"id": 1, "status": INVALID_PAYLOAD})


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = DualStackServer(("::1", 0), make_handler(Evaluator(ROOT / "data", ROOT / "models")))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def request(self, method: str, path: str, body: bytes | None = None) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("::1", self.server.server_address[1])
        conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, resp.read()

    def test_healthz(self):
        self.assertEqual(self.request("GET", "/healthz"), (200, b"ok"))

    def test_evaluate(self):
        body = json.dumps({"game_version": VERSION, "events": [event(GAME_EVENT["payload"], 7)]}).encode()
        status, data = self.request("POST", "/evaluate", body)
        self.assertEqual(status, 200)
        [r] = json.loads(data)["results"]
        self.assertEqual((r["id"], r["status"]), (7, OK))

    def test_session_without_game_version(self):
        body = json.dumps({"game_version": None, "events": [event(GAME_EVENT["payload"], 7)]}).encode()
        status, data = self.request("POST", "/evaluate", body)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["results"], [{"id": 7, "status": UNSUPPORTED_VERSION}])

    def test_broken_json(self):
        self.assertEqual(self.request("POST", "/evaluate", b"{")[0], 400)

    def test_missing_events(self):
        self.assertEqual(self.request("POST", "/evaluate", json.dumps({"game_version": VERSION}).encode())[0], 400)

    def test_payload_of_another_mod_version(self):
        # 形の合わない event だけが invalid_payload になり、同じランのほかの event は評価する
        events = [event({"character_id": "FOOL"}, 1), event(GAME_EVENT["payload"], 2)]
        status, data = self.request("POST", "/evaluate", json.dumps({"game_version": VERSION, "events": events}).encode())
        self.assertEqual(status, 200)
        self.assertEqual([(r["id"], r["status"]) for r in json.loads(data)["results"]], [(1, INVALID_PAYLOAD), (2, OK)])

    def test_event_without_id(self):
        body = json.dumps({"game_version": VERSION, "events": [{"payload": GAME_EVENT["payload"]}]}).encode()
        self.assertEqual(self.request("POST", "/evaluate", body)[0], 422)


if __name__ == "__main__":
    unittest.main()
